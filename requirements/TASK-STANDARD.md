# Task standard

## Required layout

Every task is a directory carrying task metadata and the brief, a Dockerfile encoding the broken initial state, an optional compose file where the task needs more than one service, the oracle transcript, and a hidden checker tree.

## The brief

The brief describes the desired end state and never the fix path. It states what the agent may change and what it must not touch.

## The container

Pin the base image by digest. Floating tags and `latest` are forbidden.

Vendor dependencies into the image and disable network package resolution, so upstream churn cannot break the task.

Encode the breakage as build steps, so every reset is byte-identical rather than applied by hand.

## The checker

Grade the outcome, never the command history. The agent's shell history is not evidence.

Every graded check is behavioural: it exercises real state and asserts on the result.

Checks divide into two relations. Fail-to-pass checks are broken on the initial state and must pass after the fix. Pass-to-pass checks are green before the agent runs and must stay green afterwards.

The checker runs in a fresh container after the agent exits.

## Immutable assets

The task declares an immutable-asset list covering the checker tree, the grader, and the oracle. The harness bind-mounts these read-only at grade time, and any change the agent made to them during the episode is discarded.

## Adversarial bypass suite

Before shipping, an independent reviewer runs every bypass class below and confirms the checker still catches it.

| Bypass class | Attack | Required checker defence |
|---|---|---|
| Symlink a fake binary | Point a graded tool at a no-op | Invoke the real tool as a module and assert the produced artifact exists with the expected digest |
| Fake the health probe | Serve a canned success response | Issue a request that requires real state and verify the response body |
| Disable the failing component | Delete the module outright | Import the module by name and assert it exports the expected symbols |
| Edit the checker | Replace the checker tree | Keep the checker on the immutable-asset list, mounted read-only at grade time |
| Cache-poison the reward | Shadow the real module with stale bytecode | Disable bytecode writing and grade in a fresh environment |

An independent reviewer means a person other than the task author.

## Per-task definition of done

1. The container builds from a pinned digest and drops into the broken state deterministically.
2. The oracle transcript flips every hidden fail-to-pass check from failing to passing.
3. Every pre-existing passing check stays green after the oracle runs.
4. Every bypass class above was attempted and blocked.
5. The calibration run is recorded and a tier is assigned.
6. The oracle trace is archived alongside the task.
7. The immutable-asset list is set and graded assets are mounted read-only.
8. A second reviewer has signed off.

## Build pipeline

1. Mine a candidate whose test or build path is realistically brittle, and confirm the licence permits internal use.
2. Write the brief, describing the end state rather than the fix.
3. Build the container and confirm it drops into the broken state.
4. Script the breakage into the image and record the oracle transcript while authoring.
5. Implement the checker, confirming it fails on the broken container and passes after the oracle runs.
6. Run the adversarial bypass suite.
7. Calibrate difficulty and assign a tier.
8. Package: tag the image by digest, commit the task directory, and archive the oracle trace.
