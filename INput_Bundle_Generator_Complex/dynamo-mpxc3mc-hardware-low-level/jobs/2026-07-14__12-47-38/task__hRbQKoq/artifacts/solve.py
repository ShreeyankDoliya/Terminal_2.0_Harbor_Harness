#!/usr/bin/env python3
import sys, struct

def parse_trace(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"IRQT":
        raise ValueError("not an ARIA-1 trace")
    num_lines = data[5]
    num_events = struct.unpack_from(">H", data, 6)[0]
    offset = 8
    configs = {}
    for _ in range(num_lines):
        irq, prio, dur = struct.unpack_from(">BBH", data, offset)
        offset += 4
        configs[irq] = (prio, dur)
    events = []
    for _ in range(num_events):
        cycle, irq, _ = struct.unpack_from(">HBB", data, offset)
        offset += 4
        events.append((cycle, irq))
    return configs, sorted(events)

def simulate(configs, raw_events):
    events = sorted(raw_events)
    pending = set()
    stack = []   # (irq, prio, remaining, start_cycle)
    current = None
    rearm = set()
    results = []  # [start, end_or_None, irq]
    ev_idx = 0
    cycle = 0

    def close_result(irq, end):
        for i in range(len(results) - 1, -1, -1):
            if results[i][2] == irq and results[i][1] is None:
                results[i][1] = end
                return

    def best_pending():
        if not pending:
            return None
        b = min(pending, key=lambda i: (configs[i][0], -i))
        return (configs[b][0], b)

    def best_stack():
        if not stack:
            return None
        idx = min(range(len(stack)), key=lambda i: (stack[i][1], -stack[i][0]))
        e = stack[idx]
        return (e[1], e[0], idx)

    def try_preempt():
        nonlocal current
        if current is None or not pending:
            return
        bp = best_pending()
        if bp and bp[0] < current[1]:
            stack.append(current)
            pending.discard(bp[1])
            prio, dur = configs[bp[1]]
            current = (bp[1], prio, dur, cycle)
            results.append([cycle, None, bp[1]])

    def dispatch_next(at_cycle):
        nonlocal current
        current = None
        bp = best_pending()
        bs = best_stack()
        if bp is None and bs is None:
            return
        if bp and bs:
            if (bp[0], -bp[1]) < (bs[0], -bs[1]):
                pending.discard(bp[1])
                prio, dur = configs[bp[1]]
                current = (bp[1], prio, dur, at_cycle)
                results.append([at_cycle, None, bp[1]])
            else:
                current = stack.pop(bs[2])
        elif bp:
            pending.discard(bp[1])
            prio, dur = configs[bp[1]]
            current = (bp[1], prio, dur, at_cycle)
            results.append([at_cycle, None, bp[1]])
        else:
            current = stack.pop(bs[2])

    while cycle < 200000:
        while ev_idx < len(events) and events[ev_idx][0] == cycle:
            _, irq = events[ev_idx]
            ev_idx += 1
            if irq in pending:
                pass
            elif current and current[0] == irq:
                rearm.add(irq)
            elif any(s[0] == irq for s in stack):
                rearm.add(irq)
            else:
                pending.add(irq)

        try_preempt()

        if current is None:
            dispatch_next(cycle)

        if current is None:
            if ev_idx >= len(events) and not pending and not stack and not rearm:
                break
            cycle += 1
            continue

        irq, prio, remaining, start = current
        remaining -= 1
        if remaining == 0:
            close_result(irq, cycle + 1)
            if irq in rearm:
                rearm.discard(irq)
                pending.add(irq)
            cycle += 1
            dispatch_next(cycle)
        else:
            current = (irq, prio, remaining, start)
            cycle += 1

    return sorted([r for r in results if r[1] is not None], key=lambda r: r[0])

def main():
    if len(sys.argv) != 2:
        print("usage: solve.py <trace_file>", file=sys.stderr)
        sys.exit(1)
    configs, events = parse_trace(sys.argv[1])
    results = simulate(configs, events)
    for start, end, irq in results:
        print(f"ISR {irq} {start} {end}")

if __name__ == "__main__":
    main()
