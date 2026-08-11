---
description: Run the CRUCIBLE project audit gate from the parent project root.
---

Run CRUCIBLE, the project auditor of the ENGRAM, FORGE, CRUCIBLE trinity.

The contract is `trinity/CRUCIBLE.md`. Read it and follow it. This door defers to that contract and never restates it, so where this file and the contract appear to disagree, the contract governs.

Operate from the parent project root that holds the `trinity/` submodule. Resolve every bare path there and never against the submodule. The harness lives in `audit/` and the executive report is `VERDICT.md` at the root.

`crucible verify` is the only command whose success means the gate passed.

The scope sign-off at Phase 0.5 is a human gate. Write `audit/scope.yaml`, print the approval instruction, and stop. Never self-approve and never fabricate an approval digest.
