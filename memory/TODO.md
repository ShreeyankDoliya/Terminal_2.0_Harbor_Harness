# ENGRAM backlog

GENERATED SECTION. DO NOT HAND-EDIT. Source of truth is `memory/capabilities.yaml` and the recorded coverage gaps.

## Declared capabilities not yet implemented

| Capability | Missing definition | Where to build it | Fail-closed consequence |
|---|---|---|---|
| none | every optional capability sits at default | n/a | default posture governs |

## Bucket-D instruments not yet liveness-proven

| Instrument | Bytes present | Where to build it | Fail-closed consequence |
|---|---|---|---|
| none | all six prove both halves under frozen fixtures | n/a | lane is live |

## Coverage gaps

| Gap | Detail | Caps at |
|---|---|---|
| requirements-not-adopted | requirements/ is a scribe draft. A human has not adopted it. | STALE |
| touchstones-not-adopted | touchstones/ verdicts are proposed, not researcher-assigned. | STALE |
| no-external-trust-root | memory/roots.yaml has no signer. No CFER can be born. | STALE |
| no-signed-proofs | memory/proofs/ is empty. Ledger will carry zero CFERs. | STALE |
| no-dataset-submodule | dataset/ does not exist. Task bundles live in Tasks_INPUT/ outside the trinity layout. | STALE |
| screening-roots-absent | All four ENGRAM-owned screening roots are unpinned. | STALE |
| solver-registry-absent | No frozen solver registry, so no pilot can be run or cited. | STALE |
| doc-spine-absent | parent-integrity reports 44 violations: ten spine files, five shared directories, four root reports, and the front-door tree are missing. | STALE |
| trinity-not-submodule | trinity/ is an untracked plain clone with no .gitmodules entry. | STALE |
| working-tree-dirty | 307 uncommitted entries. The provenance gate requires a clean recorded tree for CURRENT. | STALE |
