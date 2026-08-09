# Scope

## What this project produces

An RL environment family of terminal tasks. Every task is a self-contained Docker sandbox carrying a natural-language brief, a hidden pytest checker, and an oracle transcript. The harness runs an agent inside the sandbox, executes the checker in a fresh container, and returns a graded outcome.

## Category

Terminal tasks, covering command-line work, build systems, continuous integration and delivery, and containers.

## Batch target

3,500 tasks.

## Reference stack

| Layer | Tool |
|---|---|
| Sandbox | Docker, single container or compose |
| Session driver | tmux, so the agent gets a real terminal |
| Grader | pytest inside the container, or a shell script exiting zero or non-zero |
| Harness | Harbor, with the legacy terminal-bench CLI as the fallback |
| Task registry | One directory tree per task, discovered by the harness |
| Model runner | Any provider through Harbor adapters |

The reference framework is Terminal-Bench 2.x with the Harbor harness. Upstream repositories are Apache 2.0 and may be forked, modified, and redistributed internally.

## Per-batch definition of done

1. 3,500 tasks packaged in the Harbor dataset layout.
2. A parallel evaluation across 50 sample tasks completes clean.
3. The difficulty distribution matches the client's target mix.
4. Reset validation passes: each task runs twice back to back and both start states are byte-identical.

## Standing constraints

Rejection rate is the highest of any category. Budget approximately 50 percent rework and do not commit to throughput without that buffer.

Container drift kills tasks. Vendor wheels, pin base images by digest, and cache system packages locally. A task that breaks when upstream ships a patch is not shippable.

Flaky checks ruin a batch. A check that occasionally passes against the broken initial state makes the task worthless. Run every check at least five times before acceptance.

Reset determinism is mandatory. Every episode starts from a byte-identical state, verified by comparing two fresh containers.

Docker-in-docker is permitted only where a task genuinely requires container manipulation, because it slows every episode.

## Out of scope

The client's target difficulty mix is named as a batch acceptance condition but its actual distribution is not stated in the source guide. `[INFERRED - confirm]` A human must supply the target mix before batch acceptance can be evaluated.
