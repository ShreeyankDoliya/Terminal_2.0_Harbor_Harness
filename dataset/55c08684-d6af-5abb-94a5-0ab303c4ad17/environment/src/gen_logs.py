"""Deterministic log generator.

The scenario is constructed rather than sampled, because a truncation nothing
references is undetectable and a randomly placed one is not guaranteed to be
referenced at all. Three of charlie's writes are severed by the cut and each is
referenced afterwards by another service, so the gap is always provable.
"""

import pathlib
import random
from datetime import datetime, timedelta, timezone

SEED = 20260810
BASE = datetime(2026, 8, 1, 12, 0, 0, tzinfo=timezone.utc)
OFFSETS = {"alpha": 0, "bravo": 137, "charlie": -94}   # seconds against real time
SEVERED_COUNT = 3
SERVICES = list(OFFSETS)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build():
    """Return (events, charlie_cut). Each event is (svc, real_time, id, kind, payload)."""
    rng = random.Random(SEED)
    events = []
    t = BASE
    n = 0

    def step():
        nonlocal t, n
        t += timedelta(seconds=rng.randint(3, 30))
        n += 1
        return f"e{n:03d}"

    # Phase one: ordinary traffic with periodic cross-service sync pairs, so
    # every pairwise clock offset is derivable.
    for i in range(24):
        eid = step()
        if i % 6 == 3:
            a, b = rng.sample(SERVICES, 2)
            events.append((a, t, eid, "sync", b))
            events.append((b, t, eid, "sync", a))
        else:
            events.append((rng.choice(SERVICES), t, eid, "write", f"key_{eid}"))

    # Phase two: charlie emits the writes that will be severed by the cut.
    charlie_before_cut = sum(1 for e in events if e[0] == "charlie")
    severed = []
    for _ in range(SEVERED_COUNT):
        eid = step()
        events.append(("charlie", t, eid, "write", f"key_{eid}"))
        severed.append(eid)

    # Phase three: the other services reference those writes, which is what
    # makes the missing tail provable from the surviving logs alone.
    for eid in severed:
        rid = step()
        observer = rng.choice([s for s in SERVICES if s != "charlie"])
        events.append((observer, t, rid, "ref", eid))

    # Phase four: more ordinary traffic, plus a final sync so charlie's offset
    # stays derivable even though its log ends early.
    for i in range(16):
        eid = step()
        if i == 2:
            events.append(("alpha", t, eid, "sync", "charlie"))
            events.append(("charlie", t, eid, "sync", "alpha"))
        else:
            events.append((rng.choice(["alpha", "bravo"]), t, eid, "write", f"key_{eid}"))

    return events, charlie_before_cut, severed


def main():
    events, cut, severed = build()
    out = pathlib.Path("/app/logs")
    out.mkdir(parents=True, exist_ok=True)

    for svc in SERVICES:
        own = [e for e in events if e[0] == svc]
        lines = []
        seen = 0
        for _s, real_t, eid, kind, payload in own:
            if svc == "charlie":
                # charlie stops appending after the cut, with no error emitted.
                # Its later sync is dropped with everything else.
                if seen >= cut:
                    break
            seen += 1
            local = real_t + timedelta(seconds=OFFSETS[svc])
            lines.append(f"{iso(local)} {eid} {kind} {payload}")
        (out / f"{svc}.log").write_text("\n".join(lines) + "\n")

    print(f"generated {len(events)} events, charlie cut at {cut}")
    print(f"severed referenced writes: {severed}")


if __name__ == "__main__":
    main()
