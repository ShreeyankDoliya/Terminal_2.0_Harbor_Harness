---
description: Run CRUCIBLE, the project auditor, from ../trinity/CRUCIBLE.md over the harness lane.
---

This checkout is the `harness/` lane root of the parent project one directory above, the directory whose direct child is the `trinity/` submodule. Read `../trinity/CRUCIBLE.md` and run the audit flow, every phase it owns in order, stopping only at a named human gate, a terminal disposition, or a blocking gap. Under the contract's invocation item 9 this run is the parent's run narrowed to the `harness` lane: resolve every bare path against `..`, write every instrument, ledger, receipt, run namespace, and report into `../.audit/` and `../VERDICT.md`, and never create a `trinity/`, `.audit/`, or `VERDICT.md` here. This door defers to the contract, adds nothing to it, and restates none of it. `../trinity/tools/gate.py install` writes it outside this checkout's index; it is never committed or pushed.

Run the parent gate at both moments, before any phase work and again before the root report:

    just --justfile ../trinity/tools/justfile parent-gate instrument=CRUCIBLE moment=preflight scope=harness
    just --justfile ../trinity/tools/justfile parent-gate instrument=CRUCIBLE moment=report scope=harness
