"""Hierarchical token-bucket rate limiter.

Three nested buckets per the SLA in /app/sla.json:
    global (1)  <- tenant (5)  <- customer (20)

admit() reserves one token from the global bucket, then the tenant bucket, then the customer
bucket, in that order. If any later level rejects, the earlier reservations are refunded so
they remain available to subsequent requests. Refill is continuous-rate against a monotonic
clock; each bucket has its own lock so contention is local to a single bucket.
"""

import json
import threading
import time

with open("/app/sla.json", "r") as _f:
    _SLA = json.load(_f)


class _Bucket:
    __slots__ = ("tokens", "rate", "burst", "last_ns", "lock")

    def __init__(self, rate, burst):
        self.tokens = float(burst)
        self.rate = float(rate)
        self.burst = float(burst)
        self.last_ns = time.monotonic_ns()
        self.lock = threading.Lock()


_global_bucket = _Bucket(_SLA["global"]["rate"], _SLA["global"]["burst"])
_tenant_buckets = {}
_customer_buckets = {}
_buckets_dict_lock = threading.Lock()


def _get_or_create(buckets_dict, key, rate, burst):
    bucket = buckets_dict.get(key)
    if bucket is None:
        with _buckets_dict_lock:
            bucket = buckets_dict.get(key)
            if bucket is None:
                bucket = _Bucket(rate, burst)
                buckets_dict[key] = bucket
    return bucket


def _try_reserve(bucket, now_ns):
    """Refill the bucket up to now_ns and deduct one token if available.
    Returns True if a token was reserved, False otherwise."""
    with bucket.lock:
        elapsed = now_ns - bucket.last_ns
        if elapsed > 0:
            bucket.tokens = min(bucket.burst, bucket.tokens + elapsed * bucket.rate / 1e9)
            bucket.last_ns = now_ns
        if bucket.tokens < 1.0:
            return False
        bucket.tokens -= 1.0
        return True


def _release(bucket):
    """Refund one token to the bucket (used to revert a reservation when a child rejects)."""
    with bucket.lock:
        bucket.tokens = min(bucket.burst, bucket.tokens + 1.0)


def admit(request_id, tenant_id, customer_id, arrival_ns):
    """Parent-pre-reservation admission across global, tenant, customer buckets."""
    now_ns = time.monotonic_ns()
    tb = _get_or_create(_tenant_buckets, tenant_id,
                        _SLA["tenant"]["rate"], _SLA["tenant"]["burst"])
    cb = _get_or_create(_customer_buckets, customer_id,
                        _SLA["customer"]["rate"], _SLA["customer"]["burst"])

    if not _try_reserve(_global_bucket, now_ns):
        return False
    if not _try_reserve(tb, now_ns):
        _release(_global_bucket)
        return False
    if not _try_reserve(cb, now_ns):
        _release(tb)
        _release(_global_bucket)
        return False
    return True
