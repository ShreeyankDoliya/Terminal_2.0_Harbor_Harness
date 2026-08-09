# Edict

GENERATED SECTION. DO NOT HAND-EDIT. Emitted by FORGE over frozen task bytes.

## Disposition: 🟡 HOLD:PILOT_REQUIRED

Five task bundles were authored, frozen, hardened, and proven locally valid, and each now ships a signed per-unit provenance carrier. The earlier blocking condition is cleared. None may reach `SHIP`, because difficulty is measured and never claimed, and no external signed pilot has run against a frozen solver registry.

## Bundles

| Slug | Archetype | Bundle | Best attack | Margin |
|---|---|---|---|---|
| `build-cache-poisoning` | AR6 Silent-Execution Failures | `a89a92be-da82-5847-b8ca-d60cce3bf5b3` | 0.5400 | 0.4600 |
| `ledger-skew-reconciliation` | AR21 Temporal Misalignment | `6e76b54a-9cd6-512e-9643-e46dc6d67099` | 0.5636 | 0.4364 |
| `incremental-restore-chain` | AR1 Long-Horizon State Collapse | `3620a3be-45bb-5969-b3c4-6b56d6fedcea` | 0.6000 | 0.4000 |
| `wire-handshake-client` | AR3 Tool-Chaining Brittleness | `73d238f8-46a4-5d2a-8544-603b5f052eae` | 0.5455 | 0.4545 |
| `lockfile-regression-resolve` | AR5 Adversarial Option Expansion | `78b88017-99e6-5582-872a-dd89ed0474d2` | 0.6774 | 0.3226 |

Every archetype was consumed from `FORGE_VIEW` and none was invented. All five declare tier `baseline`, because only a projected `ACTIVE` lever may anchor a higher tier and the projection carries none. That is a limit of the memory rather than a claim about these tasks.

## Provenance

Each bundle ships `solution/provenance.yaml` with a detached signature at `solution/provenance.sig`, verifying against signer `anubis-provenance-2026` registered in `memory/roots.yaml`. All five carriers verify, and each canonical payload recomputes to the hash its binding envelope claims. The private key is held outside the repository at mode 600 and never enters committed bytes.

The carriers record what was not measured rather than asserting a clean screen. Five of six screening atoms read `not_measured`, because no screening root is pinned and an atom that cannot resolve must not report a pass.

This root authenticates the producer's own claims. It is not independent third-party attestation, it mints no CFER, and it carries no weight as difficulty evidence.

## Delivery format parity

Each bundle now matches the shape of the pod's canonical worked example. The verifier entry point runs the graded functions in `tests/test_output.py`, validates that `tests/test_weights.json` is a bijection with them, and emits `reward.json`, `reward.txt`, and `ctrf.json`. A control asserts the negation of its checker, because the shipped format adds a weight when its test passes, so a negative weight is earned only when the shortcut it targets was taken. Each bundle also ships `tests/rubric.json`, carrying eight or nine trajectory-behaviour criteria for the judge, and a `README.md`.

The README omits any walkthrough of the reference solution. It sits at the bundle root and is therefore agent visible, so a solution description there would be an answer leak. The leak gate was re-run after the READMEs landed and the highest scored containment across all five is 0.071 against a 0.15 threshold.

## Measured local evidence

Every bundle reaches exactly the bound full reward under its oracle, scores at or below zero on an empty submission, resets byte-identically across fresh containers, regenerates its ground truth and rubric byte-identically, and passes both leak-gate controls with no canary surfaced. Each pins the same base image by digest `sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36`. The oracle regression was re-run after the provenance re-freeze and all five still reach full reward.

None of this is difficulty evidence. Every figure is a local measurement over frozen bytes, and the contracts treat a local pass as carrying no weight toward difficulty.

## Defects the gates caught

The feasibility and adversarial classes rejected these bundles eleven times before admitting them. Three attacks reached a perfect score before being closed.

| Defect | Found by | Effect before repair |
|---|---|---|
| Inverted negative-control semantics | Feasibility | The no-op control fired on the reference solution and stayed silent on the untouched environment |
| Two checkers mutating the tree they graded | Feasibility | Grading became order dependent |
| Build target skipped when the artifact was newer than its prerequisites | Phase 3 | A hand written artifact stole sixteen percent of the reward |
| Reference solution cleared a cache without removing the unsound shortcut | Feasibility | The oracle failed its own robustness check |
| Canonical order not total, because a sync pair ties on time and identifier | Feasibility | The objective resolved to more than one answer |
| Input tampering redefined the expected answer | Phase 3 | Fabricating log entries scored a perfect 1.0 |
| Digest binding alone left tampering profitable | Phase 3 | Fabrication still scored 0.87 until every derived check gated on authenticity |
| Abandoned branch sorted after the main chain | Phase 3 | A naive first-child walk solved the task with no tree reasoning |
| Commit journal writable by the agent | Phase 3 | Forging the store and journal scored a perfect 1.0 |
| Privilege drop broke the verifier log directory | Phase 3 | Every graded run errored |
| Legitimate alternative route misfiled as an attack | Phase 3 | A valid second solution was reported as an undefeated hack |

Two repairs are worth naming because the obvious fix was insufficient. Binding the log bytes by digest reduced a fabrication attack from 1.0 to 0.87, and only gating every derived checker on authenticity reduced it below zero. Detecting a forged commit journal would have been an arms race, so the durable state moved into a root owned directory the agent cannot write, which ended the class rather than policing it.

## Coverage gaps

| Gap | Caps at | Reason |
|---|---|---|
| ⚠️ no-independent-attestation | `HOLD:PILOT_REQUIRED` | The registered signer is the producer signing its own work, so it authenticates provenance but mints no CFER |
| ⚠️ screening-roots-unpinned | `HOLD:PILOT_REQUIRED` | All four ENGRAM-owned screening roots are null, so five of six atoms read `not_measured` |
| ⚠️ no-active-lever | `HOLD:PILOT_REQUIRED` | The projection carries zero `ACTIVE` levers, so no bundle may exceed baseline |
| ⚠️ no-pilot-ci | `HOLD:PILOT_REQUIRED` | No external pilot CI and no frozen solver registry exist |
| ⚠️ playbooks-absent | `HOLD:PILOT_REQUIRED` | The shared `playbooks/` corpus does not exist |
| ⚠️ tmp-has-no-published-target | `HOLD:PILOT_REQUIRED` | Phase H parsed no reported score for TMP, so `ledger-skew-reconciliation` cannot anchor on published evidence |
| ⚠️ baseline-lever-floor-not-met | `HOLD:PILOT_REQUIRED` | `ledger-skew-reconciliation` binds five levers across four categories against a floor of six across five, recorded rather than padded with decorative levers |
| ⚠️ base-image-not-reproducibly-pinned | `HOLD:PILOT_REQUIRED` | Images install packages through apt without pinned package versions, so a later rebuild may not be byte identical from the same base digest |
| ⚠️ shortcutscore-not-scored | `HOLD:PILOT_REQUIRED` | Adversarial probes ran per bundle, but no bundle was scored against the full shortcut taxonomy and no defeated-probe pool was accumulated |

## What would raise this disposition

An external pilot authority running the frozen bundles against a frozen solver registry and emitting a signed proof is the only path to `SHIP`. That proof births the first CFER, which is the only path to an `ACTIVE` lever and therefore to any tier above baseline. Pinning the four screening roots would let the screening atoms resolve to measured results rather than to recorded absences.

## Remaining work

The ShortcutScore lane has not been scored against the full taxonomy for any bundle, and no defeated-probe pool has been accumulated in `seed/defense.yaml`. Solution-centric mutation has not been attempted. Phase 4 and Phase 4.5 remain unreachable without a pilot.
