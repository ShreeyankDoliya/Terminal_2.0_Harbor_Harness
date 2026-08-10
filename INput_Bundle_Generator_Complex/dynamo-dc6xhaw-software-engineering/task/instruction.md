A multi-tenant API needs an admission controller that holds a published latency-and-fairness SLA when traffic bursts. Build it.

The SLA parameters live at `/app/sla.json` as three nested token buckets (global, per-tenant, per-customer), each with a refill rate and a burst capacity, plus a p99 admit-latency target.

There are five tenants (`t01` through `t05`) and four customers per tenant. Customer ids follow the pattern `<tenant>_c<index>`, for example `t01_c01` through `t01_c04` inside tenant `t01`, twenty customers in total.

Create `/app/limiter.py`. The module must expose:

    def admit(request_id: str, tenant_id: str, customer_id: str, arrival_ns: int) -> bool

A verifier holds a private 60 second burst trace and replays it through your module with sixteen concurrent workers, each scheduling its request at the request's `arrival_ns` timestamp. The verifier records the boolean decision and the elapsed duration of every `admit()` call. You do not see the trace, only the SLA. Each request carries a `tenant_id` and `customer_id` drawn from the structure above; `arrival_ns` is a monotonic offset from the start of the replay window.

Your implementation passes when all three numeric gates hold:

1. The total number of accepted requests across the trace is within 1 percent of the closed-form expected total.
2. Each tenant's accept count is within 1 percent of its expected per-tenant count.
3. The 99th percentile of `admit()` call durations is under 10 milliseconds.

The 1 percent tolerance is for legitimate jitter under concurrent admission, not for rounding shortcuts.

You have 3000 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.
