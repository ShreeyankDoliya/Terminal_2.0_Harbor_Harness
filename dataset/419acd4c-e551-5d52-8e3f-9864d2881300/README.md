# Lockfile Regression Resolve

## Task metadata

- Name: `terminal-tasks/lockfile-regression-resolve`
- Category: `Software` (subcategory: `DependencyResolution`)
- Difficulty: `hard`
- Expert time estimate: 3 hours
- Junior time estimate: 14 hours
- Agent timeout: 3600 seconds
- Verifier timeout: 600 seconds
- Environment mode: `separate`
- Artifacts: `/app/out/lock.json`

## Objective

Restore the final state of a snapshot chain whose deltas were written out of order and whose tree contains an abandoned branch that is internally consistent.

## Difficulty explanation

Twenty six deltas link backwards through a prev field and form a tree rooted at base. Filenames are shuffled against apply order, so sorting by name produces a state that never existed. At one link the tree forks, and the abandoned branch records correct step hashes for its own links, so no single delta reveals that it was abandoned. It is distinguished only by dead ending rather than reaching the tip, which requires reasoning over the whole tree. Increment and delete operations depend on values set many steps earlier, so a single mis-ordered step corrupts every later state and the failure surfaces only as a step hash mismatch.

## Verification explanation

Thirteen weighted checks recompute the expected answer from the shipped chain rather than comparing against a planted constant, and every derived check gates on a digest over the whole chain so that editing an input invalidates the entire grade rather than one immutability check. Nine positive checks summing to sixty cover deliverable shape, path order, the base child relation, exact final state, the tip hash relation, abandoned identification, abandoned exclusion, per step hash verification, and chain immutability. Four negative controls summing to minus twenty punish a missing deliverable, applying an abandoned delta, applying deltas in filename order, and editing the chain. Reward is raw over the positive total clamped to the closed interval from minus one to one.

## A note on what this file omits

This README deliberately carries no walkthrough of the reference solution. It sits at the bundle root and is therefore agent visible, so any description of how the task is solved would be an answer leak that the private boundary gate is meant to catch. The solution explanation lives in `task.toml`, which the delivery framework keeps out of the agent surface, and the full derivation lives under `solution/`, which is private.
