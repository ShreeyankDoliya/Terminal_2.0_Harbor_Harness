## ARIA-1 Interrupt Controller Trace Analyser

An ARIA-1 interrupt controller produces binary trace files that record interrupt line assertions and their timing. Write `/app/solve.py` that reconstructs the exact ISR execution timeline from such a trace.

### Tool

`/usr/local/bin/irqdump <trace>` decodes a binary trace to human-readable form.

Two sample traces are provided: `/app/traces/sample.trace` and `/app/traces/tiebreak.trace`. Run irqdump on them to inspect the decoded wire format.

### Scheduler rules

The ARIA-1 arbitrates ISRs by the following rules:

- Lower priority number means higher priority.
- A pending assert preempts the currently running ISR only if the pending IRQ has a strictly lower priority number. Same-priority pends do not preempt.
- When two eligible IRQs share a priority, the one with the higher `irq_num` wins the tiebreak. This is the opposite of the ARM NVIC / x86 APIC convention where the lower vector normally wins.
- Duplicate asserts of an IRQ that is already pending coalesce into a single pending entry.
- Asserting the currently-running ISR, or an ISR sitting on the preempted stack, re-arms it so it will be dispatched again once its current invocation completes.
- On ISR return, dispatch whichever eligible IRQ wins the arbitration defined by the rules above (higher priority first, higher `irq_num` on ties), whether that IRQ is in the pending set or on top of the preempted stack.

### Usage

    python3 /app/solve.py <trace_file>

### Output

Print to stdout one line per ISR execution:

    ISR <irq_num> <start_cycle> <end_cycle>

`start_cycle` is the cycle the ISR began executing. `end_cycle` is the first cycle after it completes. Order lines by `start_cycle` ascending.

Expected output for the sample trace:

    ISR 7 0 11
    ISR 1 3 9
    ISR 3 20 30

Expected output for the tiebreak trace:

    ISR 3 0 5
    ISR 1 5 10

### Binary trace format

    Header (8 bytes):
      magic        4 bytes   = b"IRQT"
      version      1 byte    = 1
      num_lines    1 byte    number of configured IRQ lines
      num_events   2 bytes   big-endian uint16

    Config block (4 x num_lines bytes):
      irq_num      1 byte
      priority     1 byte
      duration     2 bytes   big-endian uint16  (cycles this ISR runs when invoked)

    Event block (4 x num_events bytes, chronological order):
      cycle        2 bytes   big-endian uint16
      irq_num      1 byte
      reserved     1 byte    = 0

Do not modify any file other than `/app/solve.py`.
