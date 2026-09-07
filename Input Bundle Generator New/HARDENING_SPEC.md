# HARDENING_SPEC

A generator-agnostic specification for authoring tasks that remain hard for state-of-the-art coding agents. This document describes the design principles that separate a task an agent can plausibly complete from a task that reliably exposes reasoning ceilings. It is deliberately independent of any particular bundle generator, template library, or QC checklist, so it can be applied to any authoring pipeline whose output is a self-contained agent task with a runnable verifier.

## Purpose and scope

This specification exists so that new tasks are hard for the right reasons. A task is hard when it requires genuine reasoning that a strong agent, given unrestricted time, tools, and internet access, still fails on more often than it succeeds. A task is easy when its difficulty is accidental: brittle formatting, obscure trivia, hidden requirements the agent cannot discover, or verifiers that reward guesses.

The scope is design guidance for the following authoring decisions:

- Which problem is chosen and why it is genuinely difficult.
- How the instruction is written so the difficulty survives careful reading.
- How the environment, data, and services surface the problem without leaking answers.
- How the verifier separates near-miss solutions from correct solutions without becoming a puzzle in its own right.
- How anti-cheat protection is layered so cheap workarounds are unavailable but honest solutions are unaffected.
- How calibration proves that the difficulty exists and is not an artefact.

This document does not prescribe file layouts, schema fields, permission modes, package pinnings, or any other mechanical rule enforced by a quality control pipeline. Those decisions belong to the mechanical QC layer that runs after authoring. This specification concerns only the intellectual construction of a hard task.

## Compatibility boundary with QC

Mechanical correctness is enforced elsewhere. The hardening guidance in this document must never conflict with mechanical QC. Where a mechanical rule from a QC layer requires a specific artefact, path, invariant, or grader convention, this document defers to that rule without restating it. In particular:

- Bundle layout, required files, field names and types, absolute artefact paths, environment-mode conventions, timeout wording, and any mandatory instruction suffix are QC territory.
- Reward-formula shape, weight-file schemas, test-count invariants, rubric-schema constraints, and grader-container isolation rules are QC territory.
- Canary strings, do-not-modify enforcement mechanisms, dependency pinning, and forbidden trial-time network calls are QC territory.
- If any recommendation in this document appears to weaken a QC rule, the QC rule wins.

Everything below is authored on top of that mechanical floor: it is about whether the *content* of the task is difficult, not about whether the bundle is well-formed.

## Definition of a hard task

A hard task is one for which all of the following hold:

1. A domain expert with focused attention could solve it in a bounded time budget, and the author can prove this by running a reference solution end-to-end.
2. A strong general-purpose coding agent, given the same environment and unrestricted internet, fails more often than it succeeds even with several attempts.
3. The failure mode is intellectual, not accidental. The agent fails because it reasoned incorrectly, missed a constraint that was visible, or produced a solution that broke on a case it did not anticipate. It does not fail because the instruction was ambiguous, the verifier was pedantic about whitespace, or the environment silently rejected a legitimate approach.
4. The verifier's decisions correspond to the author's difficulty story. Every check maps to a specific reasoning burden that a weaker solution would fail; there are no arbitrary gates.
5. Removing the crux of the task would move a strong agent from failing to succeeding. If the task remains hard after the intended crux is removed, the crux was misidentified.

Difficulty defined this way is a property of the joint distribution of prompt, environment, and verifier. Any one of the three can quietly make the task easy or unfair. This document treats all three as design surfaces.

## Non-goals: what a hard task is not

The following are common failure modes that produce something that looks hard but is not hard for the right reasons. Every one of them should be actively avoided during authoring.

- **Trivia lookup.** A task whose difficulty is knowing an obscure fact rewards search, not reasoning. The internet is available; obscurity is a speed bump, not a barrier.
- **Formatting nitpicks.** A task where the verifier rejects semantically correct answers over whitespace, key ordering, or key casing measures grader precision, not agent skill.
- **Tokenizer or Unicode tricks.** Rejecting a solution because a homoglyph, byte-order mark, or normalisation choice differs from the reference tests grader implementation, not agent reasoning.
- **Volume without depth.** A hundred nearly-identical subproblems that each take one step is a stamina test. Agents pass such tests with patience; nothing hard has been demonstrated.
- **Hidden requirements the agent cannot discover.** A verifier that checks a rule not stated in the instruction, examples, environment, or any linked spec is unfair. Hidden generalisation is fine; hidden rules are not.
- **Undergraduate exercises.** Tasks whose difficulty maps to a textbook chapter are typically solved by SOTA models. Being an undergraduate topic is not itself disqualifying, but the specific instance must go past what a textbook covers.
- **Non-determinism the agent cannot control.** A verifier that depends on wall-clock timing without margin, on network reachability of a flaky third-party service, on GPU throughput jitter, or on any source the agent cannot observe and shape.
- **Adversarial grader puzzles.** A verifier that rejects solutions unless the agent guesses a shape the instruction never described is a puzzle about the grader. It measures nothing about the underlying problem.
- **Difficulty by attrition.** A task designed to run out an agent's context window or tool budget is measuring the harness, not the model.

If a task's difficulty depends on any of the above, the difficulty is fragile: it will disappear as agents grow more patient, better at search, or better at parsing. The remainder of this document is about the difficulty types that persist.

## The primary crux and the dependency chain

Every hard task has a single load-bearing insight  -  the primary crux. It is the one step a solver must get right in order for anything downstream to work, and it is the step the near-miss solutions will get wrong. The author must be able to state the crux in one sentence before writing the instruction.

Around the crux sits a short dependency chain. The chain is a small ordered list of subproblems that must be solved in sequence, where errors in earlier steps make later steps look like different problems. A good hard task's chain has the following properties:

- It has between three and seven steps. Fewer than three offers no room for near-miss solutions to diverge; more than seven becomes an endurance exercise.
- Each step depends on the previous step's *decision*, not merely its output. If a step can be attempted independently by reading only the instruction, it is not part of the chain  -  it is a parallel piece of work.
- No step is a lookup. Every step requires either derivation, measurement, or synthesis.
- The chain has at least one point at which two plausible interpretations of the previous step's output diverge, and only one of them survives a later check. This is where visible-sample overfitting fails.

The crux and chain must be documented in the author's private notes and calibrated against the verifier. Every test in the verifier should be traceable to either the crux itself or to a specific chain step. Tests with no such mapping are decorative and should be removed.

## Structural novelty over reskinning

An agent trained on the open internet has seen every textbook problem, every common data-cleaning motif, every canonical algorithm, every widely posted debugging story. A task that reskins a known problem in a new domain is easy: the agent recognises the shape, retrieves the standard solution, and adapts it. Structural novelty is what defeats retrieval.

A task is structurally novel when at least one of the following holds:

- The problem combines two or more well-known primitives in a way that neither's standard solution covers on its own.
- The problem imposes a constraint that eliminates the textbook approach and forces a non-obvious substitute. For example, a cipher whose standard cryptanalysis technique is broken by a non-periodic keying scheme.
- The problem's inputs violate an assumption that the standard solution silently relies on, and the agent must detect the violation from evidence.
- The problem is a stated invariant to enforce rather than a recipe to follow. The agent must derive the algorithm from the invariant.
- The problem crosses two domains that are rarely combined in published material, so no single retrieval covers the joint requirement.

Authors should ask, before drafting: if a strong agent searched the internet for the closest match to this task, would the top result contain the full solution? If yes, the task is a reskin. Either add a constraint that breaks the standard approach or choose a different problem.

## Near-miss solver profiles

The most useful design tool for hardening a task is to enumerate the solvers that will nearly succeed and to make sure the verifier fails each of them for its own distinct reason. Five profiles cover most cases.

1. **The literal transcriber.** Reads the instruction, produces exactly what is described in exactly the form described, and does no interpretation. Passes when the instruction is a specification; fails when the instruction underspecifies the algorithm and requires derivation. The verifier defeats this profile by requiring outputs that cannot be produced by transcription alone  -  outputs derived from inputs that the transcriber never inspected.
2. **The happy-path solver.** Reads the visible examples, generalises to the obvious case, and produces a solution that works there. Fails on any input the visible examples did not cover. The verifier defeats this profile by including hidden inputs that lie outside the convex hull of the visible ones.
3. **The local patcher.** Locates the smallest change that makes the visible symptom go away, without understanding the surrounding invariant. Fails when the same underlying defect produces a different symptom elsewhere. The verifier defeats this profile by exercising the invariant in multiple places, at least one of which is not connected to the visible symptom.
4. **The visible-sample overfitter.** Learns the specific mapping from provided samples and produces a solution that reproduces them but does not generalise. Fails on the first held-out sample. The verifier defeats this profile by keeping the held-out set structurally distinct from the visible set and by grading only on the held-out set.
5. **The correct general solver.** Derives the true underlying rule and produces a solution that works on every valid input. Passes.

A hardened task has an independent verifier failure for each of the first four profiles. If any two profiles fail the verifier for the same reason, the verifier is under-specified and one of the profiles will slip through.

## Independent bug pockets

For tasks that involve debugging a broken system or fixing a set of defects, the individual defects must be independent bug pockets. A bug pocket is independent when fixing it changes the observable behaviour on a set of tests that no other pocket changes. Independence has three consequences that matter for difficulty.

- Local patchers cannot rescue the whole system by fixing whatever the visible symptom points at.
- Partial solutions produce partial signal, which makes calibration much more informative.
- The verifier can distinguish "understood one thing" from "understood everything" without any grader complexity beyond having the right test set.

Pockets should be spread across modules or files so that grepping the visible symptom does not find them all. At least one pocket should have a misleading nearby comment or a plausible-looking guard that appears to handle the case but silently does not. At least one pocket should require reading a design document, protocol specification, or invariant declaration that is not in the file containing the pocket.

## Prompt hardening

The instruction is where most tasks accidentally become easy. Agents read carefully, follow explicit hints, and exploit any structure that hands them the answer. Prompt hardening is the discipline of writing an instruction that is complete, unambiguous, and free of route hints.

### Route hints and how to remove them

A route hint is any element of the prompt that narrows the solution space beyond what the problem requires. Route hints are the single largest source of accidental easiness. The most common types:

- **Named algorithms.** Mentioning a specific method by name turns a derivation into a lookup. Describe the required behaviour, not the technique.
- **Named libraries.** Mentioning "use pandas" or "use networkx" removes the choice of tool. If a specific library is required for interoperability, say so; otherwise leave the choice to the solver.
- **Root-cause labels.** Phrases like "the pagination logic is broken" or "there is a race condition in the writer" tell the solver where to look. Describe symptoms, not causes.
- **File-of-interest maps.** Listing the exact files the solver must modify converts investigation into transcription. If some files are read-only, say which files may not be modified  -  but do not say which files must be modified.
- **Named data structures.** Prescribing "use a trie" or "represent the graph as an adjacency matrix" removes a design decision.
- **Step lists.** An instruction that reads "first do A, then do B, then do C" is a recipe, not a problem. Convert step lists into invariants that the final output must satisfy.
- **Example-driven specification.** An example is a route hint if the solver can pass by mimicking the example on the visible input and then failing on the hidden input. Examples should illustrate format, not algorithm.

Before-and-after illustration:

- Bad: "Use a segment tree to answer the range-sum queries in log time."
- Good: "Each query must return in a time that does not grow linearly with the input size."

- Bad: "Fix the off-by-one in `paginate()` at line 137 of `pager.py`."
- Good: "The system sometimes returns the wrong page of results. Correct the behaviour so that the invariants stated in `SPEC.md` hold on every input."

- Bad: "Compute the answer as `(sum + n) / 2` where `n` is the count."
- Good: "The final report must satisfy the accounting identity given below. The method of computation is not prescribed."

### Useful ambiguity versus bad ambiguity

Not all ambiguity is a defect. There are two kinds.

- **Useful ambiguity** leaves the *how* open while pinning the *what*. It forces the solver to make a design decision, and that decision is one of the things the task measures.
- **Bad ambiguity** leaves the *what* open. It forces the solver to guess the author's intent, and the verifier then rewards the guess without any way for the solver to have known.

Useful ambiguity examples:

- Stating the output invariants without stating the algorithm that produces them.
- Stating the accuracy threshold without stating the method for achieving it.
- Stating the resource budget without stating how it should be allocated.

Bad ambiguity examples:

- Not specifying the output format when the verifier is format-sensitive.
- Not specifying which of several plausible interpretations of an ambiguous term is intended.
- Not specifying whether an edge case should raise, return a default, or be silently skipped.

A useful test: if two competent humans, given the instruction, would produce solutions that differ in a way the verifier would grade differently, the ambiguity is bad. Rewrite until the disagreement is resolved.

### Under-specify algorithm, over-specify contract

The most productive imbalance in a hard-task prompt is: say as little as possible about how, and as much as possible about what the answer must be. This has three consequences:

- Solvers cannot pattern-match to a named technique because none is named.
- Verifiers can be strict about outputs because the outputs are precisely defined.
- Multiple correct approaches are permitted, so grading rewards correctness rather than mimicry of a preferred approach.

The output contract should specify: shape (types, structure, nesting), semantic invariants (identities the output must satisfy), tolerance bands where numeric (per field, with justification), determinism requirements if any, and any structural requirements that go beyond numeric agreement (for example, a parametric model that must remain editable, not merely have the right final geometry).

### Anti-hint techniques

Beyond removing route hints, several positive techniques increase difficulty by controlling what the solver can infer from the prompt itself.

- **Symptom-only reporting.** Describe what the system does wrong, not why. Let the solver form and discard hypotheses.
- **Invariant-only specification.** State the properties that must hold; make the solver derive the code that enforces them.
- **Indirect naming.** Reference the domain by function rather than by named entity when a named entity would trigger retrieval of a public solution. Reference the specification rather than the algorithm.
- **Withheld background.** Do not list the prerequisite domain knowledge. Solvers who lack it must acquire it themselves, and the acquisition is part of the difficulty.
- **Withheld toolchain.** Do not list the libraries the reference solution used. Solvers must select their own tools.
- **Illustrative-only examples.** When examples appear, label them as illustrative only. The verifier must not grade against the exact example values; if it does, the example becomes an answer.
- **Non-disclosure of hidden cohort structure.** If the verifier runs held-out cases with different characteristics from the visible ones, do not describe those characteristics.
- **No telegraphing of hidden cases.** Do not say "your solution will be tested on adversarial inputs including X, Y, and Z". Say that it will be tested on unseen inputs and leave the shape unstated.
- **Diagnostic inputs only.** When a stack trace, log, or crash report is the sole diagnostic, do not annotate it. The solver must extract signal from it.
- **Specifications by reference.** When a protocol, format, or standard is required, link the spec rather than summarise it. The solver must read the spec.

### Prompt hygiene that does not remove difficulty

Several things authors sometimes assume are hardening techniques are not.

- **Adversarial verbosity.** Long prompts are not harder than short prompts. Long prompts that contain contradictions or route hints are easier, not harder.
- **Hostile tone.** Warning the solver that the task is difficult does nothing to the difficulty.
- **Threats or capitalisation.** "You MUST NOT use library X" is a legitimate constraint statement but not a difficulty lever. It is a rule, not a challenge.
- **Deliberate typos or malformed markup.** These are grader puzzles disguised as difficulty.
- **Requiring long chains of trivial instructions.** Stamina is not difficulty.

## Evidence design

For any task where the solver must diagnose, reconcile, or infer, the way evidence is distributed across the environment is a first-class difficulty lever.

### Triangulation

Difficulty increases when a solver must collect evidence from at least three independent sources and reconcile them. Sources are independent when the failure of one does not correlate with the failure of another. Common triangulation designs:

- Configuration state, runtime logs, and observed output. Each source alone permits an incorrect hypothesis; together they pin the correct one.
- A written specification, a running reference, and a set of empirical measurements. Disagreements between the three encode the difficulty.
- An event stream, an asset inventory, and a message queue. The reconciliation across sources is the task.

### Distributed relevant evidence

The relevant evidence should be distributed across the environment such that no single file, service, or output contains enough by itself. This defeats read-one-file solvers. It also creates a natural difficulty gradient: a solver that inspects more of the environment has strictly more information than one that inspects less.

### Resolvable disagreement

If two evidence sources disagree, the instruction or a linked specification must give the solver a way to resolve the disagreement. If it does not, the task is unfair  -  the solver is being asked to guess. Common precedence rules:

- Explicit source-precedence statement in the specification.
- Timestamp-based precedence for time-ordered evidence.
- Signature or provenance-based precedence for authenticated evidence.
- Cross-source consistency: the source that agrees with a third source wins.

The precedence rule must appear somewhere the solver can find it. It may be non-obvious to apply.

### Deterministic hidden generalisation

The single most reliable way to defeat visible-sample overfitters is to grade on inputs the solver cannot see, whose distribution is deterministic but differs meaningfully from the visible distribution. Deterministic means the same held-out input is used every run, so the task is reproducible; different from visible means overfitting the visible samples does not carry over.

Techniques for constructing hidden generalisation cases:

- Change the input scale by an order of magnitude while keeping the semantics identical.
- Introduce edge cases that are legal under the specification but absent from the visible samples.
- Introduce compositions of legal features that never co-occur in the visible samples.
- Introduce noise or corruption within the tolerance bands the specification permits.
- Introduce boundary values (empty inputs, maximum-size inputs, degenerate structures).
- Change the order or presentation of the input while preserving semantic content, when the specification says order does not matter.

Every hidden case should exercise a specific chain step or invariant, and the mapping should be documented in the author's private notes.

### Interacting state

Tasks that involve state across invocations, or state that changes during execution, are systematically harder than stateless tasks of comparable size. State-based difficulty levers include:

- Multiple invocations against the same store, where each invocation must respect what the previous one committed and cannot see what will be committed later.
- Live services whose state changes while the solver is working. The solver must reason about a moving target.
- Concurrent writers whose commits interleave. The solver must produce a solution correct under an interleaving they cannot fully observe.
- Retractions and corrections that arrive after the initial data. The solver's output must remain consistent when the input is amended.
- Watermarks, cutoffs, or visibility windows that determine which inputs are legal to consult at each step.

State-based tasks require careful specification. The rules governing what state is visible, when it changes, and how the solver may interact with it must be stated precisely  -  otherwise the task becomes bad-ambiguity.

### Cross-artefact invariants

An invariant that spans multiple artefacts is harder than a per-artefact invariant. For example, requiring that a value in a configuration file, a runtime log entry, and a database row all agree is harder than requiring any one of them to have a particular value. Cross-artefact invariants force the solver to keep multiple representations aligned.

### Scale that selects an algorithm

When the input scale is small enough that a quadratic or exponential solution passes, the task tests neither algorithm design nor implementation. When the scale is large enough that only the correct asymptotic solution passes, the task selects for algorithm choice. Set scale so that the naive approach exceeds the time budget by a comfortable margin; do not set it so tight that a correct-but-suboptimal solution fails on hardware jitter alone.

### Local reproducible services

When a task requires interaction with a service, run the service locally and reproducibly rather than depending on a public endpoint. Public endpoints are flaky, may change silently, and often ban benchmark traffic. Local services can be seeded deterministically, snapshotted for verifier comparison, and inspected by the solver  -  all of which increase reliability and reduce grader puzzles.

## The difficulty-lever matrix

The following levers can be adjusted independently. A well-hardened task pulls several of them.

| Lever                          | Loosen (easier)                                | Tighten (harder)                                                |
| ------------------------------ | ---------------------------------------------- | --------------------------------------------------------------- |
| Algorithm specification        | Named technique                                | Invariant-only, technique unstated                              |
| Output contract                | Loose format, generous tolerance               | Precise shape and semantic identities, calibrated tolerance     |
| Hidden generalisation          | Visible == hidden                              | Hidden differs in scale, composition, edge cases                |
| State                          | Stateless, single invocation                   | Multi-invocation, concurrent, retracted, watermarked            |
| Evidence sources               | One file contains everything                   | Multiple independent sources with precedence rule               |
| Domain knowledge               | Fully explained in prompt                      | Prerequisite background implicit                                |
| Route hints                    | Files listed, cause labelled, technique named  | Symptom-only, no file map, no cause label                       |
| Chain length                   | Single-step problem                            | Three to seven interdependent steps                             |
| Cross-artefact invariants      | Single artefact                                | Multiple artefacts must agree                                   |
| Resource budget                | Generous                                       | Selects the correct algorithm class                             |
| Reproducibility burden         | Any output accepted                            | Determinism required across runs                                |
| Anti-cheat surface             | Verifier scores agent-reported metrics         | Verifier re-runs, re-derives, and re-measures                   |
| Verification breadth           | Grades on visible sample only                  | Grades on hidden sample with meaningful distribution shift      |
| Structural gating              | Numeric correctness alone                      | Numeric plus structural (parametric feature tree, file layout)  |
| Reward shape                   | Partial credit for near-misses                 | All-or-nothing on the chain, with diagnostic partials for logs  |

## Task-family playbooks

The following playbooks describe how the levers above combine into recognisable difficulty patterns. They are prompts for the author's imagination, not templates to copy. A task built by fill-in-the-blank imitation of a playbook will be a reskin and will fail on the structural-novelty criterion.

### Repository repair and debugging

A broken system whose behaviour violates a stated invariant. The solver must locate one or more defects across a codebase, fix them in place, and preserve read-only interfaces. Difficulty comes from independent bug pockets, misleading nearby comments, invariants that live in a design document rather than in the buggy file, and hidden tests that exercise pockets no visible symptom pointed at. Verifier grades on functional behaviour, not on the diff shape.

### Multi-source reconciliation

Business data spread across three or more sources with defined precedence, tolerances per field type, and required outputs that satisfy cross-source identities. Difficulty comes from precedence exceptions, edge cases where sources disagree in ways the naive precedence rule does not cover, and hidden cases that exercise the exception paths. The solver cannot succeed by copying one source; they must merge according to the specification.

### Format or protocol recovery

Data whose encoding must be reverse-engineered from a specification, a running reference, or empirical probing. Difficulty comes from constraints that break the textbook decoder  -  for example a non-periodic key defeating standard cryptanalysis, or an on-disk format whose recovery layer imposes an ordering the naive parser does not respect. Verifier grades on behavioural equivalence to a reference over inputs including deliberately malformed cases.

### Service and live-state manipulation

A running service against which the solver must perform operations that maintain invariants under continuous change. Difficulty comes from concurrency, watermarks, retractions, and the requirement that the solver's changes remain correct after the state has moved. Verifier probes the service in ways the solver cannot fully anticipate and grades on the invariants, not on the operations performed.

### Performance under a dual gate

A problem where both correctness and speed are graded, with speed measured against a reasonable baseline. Difficulty comes from correctness constraints that eliminate the fastest known algorithm and force a genuinely new one, from banned vendor libraries that would trivialise the speedup, and from fresh random inputs per timing iteration that defeat caching. Verifier interleaves timing runs, disables cache-friendly reuse, and caps speedup above a threshold that indicates a broken reference implementation.

### Scientific, mathematical, or optimisation problem

A problem whose difficulty is intrinsic to the mathematics: derivation from a physical form, fitting from noisy data, proving a bound under constraints. Difficulty comes from problem structure the solver must recognise, tolerance bands that permit legitimate methodological alternatives but exclude naive approximations, and hidden inputs at scales the visible samples never reach. Verifier grades on measured quantities and on structural properties of the answer, not on the derivation chain.

### Machine-learning systems work

A task in the training, evaluation, or deployment pipeline of a real model. Difficulty comes from reproduction-based grading: the verifier re-runs the training or inference under its own control, ignores any metric the solver reports, and checks trajectory shape, causal invariance, liveness, and forbidden-source usage. The solver cannot succeed by claiming a result; the verifier reproduces it.

### Formal proofs

A proof obligation in a proof assistant. Difficulty comes from a lemma structure that requires the solver to invent the right intermediate statements, from tactics that must be composed rather than discovered by search, and from a sanity canary in the verifier that ensures the failure detection itself still works. Verifier compiles the proof under a clean environment and checks that the intended statement was actually proved rather than trivialised.

### Security and reverse engineering

A task involving hostile artefacts: obfuscated protocols, malicious binaries, backdoored code. Difficulty comes from multi-phase investigation where earlier decoding errors propagate, from artefacts that cannot be trusted at face value, and from the requirement that the solver produce a semantic understanding rather than a syntactic patch. Verifier grades on demonstrated behavioural understanding, checks for anti-cheat vectors specific to the artefact type, and never requires actual intrusion of a real system.

### CAD, media, and visual reconstruction

A task where a visual artefact  -  engineering drawing, image-only PDF, flattened layout  -  is the sole specification. Difficulty comes from the requirement to extract semantic content from a non-textual source, from structural requirements beyond visual match (for example a parametric model that must remain editable), and from held-out visuals that differ from the visible ones. Verifier grades on semantic reconstruction and structural correctness, not on pixel match.

### Data anonymisation, transformation, or governance

A task with legal or compliance constraints in addition to correctness. Difficulty comes from constraints that interact  -  anonymisation that must survive re-identification attempts while preserving analytic utility, or transformation that must preserve invariants across dependent tables. Verifier includes adversarial probes that attempt to violate the constraints and grades on survival of those probes.

## Verifier design as a difficulty instrument

The verifier is not merely a grader; it is the mechanism that makes the difficulty real. A well-designed verifier turns a hard problem into a hard task; a poorly-designed verifier can make a genuinely hard problem trivially easy or unfairly impossible. This section covers the design principles for verifiers as a difficulty tool. Mechanical conventions  -  where verifier files live, what they must be named, how the grader container is isolated, what reward shape must be produced  -  are QC concerns and are not restated here.

### Near-miss-oriented tests

Each test should correspond to a specific near-miss profile it defeats. A verifier that has a test for the literal transcriber, a test for the happy-path solver, one for the local patcher, and one for the visible-sample overfitter is structurally sound. A verifier that has fifty tests with no clear mapping to solver profiles is decorative.

### Deterministic hidden combinations

The most powerful verifier lever is a hidden test set constructed by combining visible primitives in ways that never appear in the visible samples. This is deterministic (the same combinations run every time, so the task is reproducible) and generative (the space of possible combinations is much larger than the space the solver saw). It defeats overfitting without introducing randomness the solver cannot control.

### Independently observable bug pockets

For debugging tasks, tests that pass independently as each pocket is fixed create a difficulty gradient: partial solutions produce partial signal. This is a diagnostic feature for the author, not a partial-credit feature for the solver. The reward on the chain remains all-or-nothing (or whatever the QC layer prescribes); the test-level signal is for calibration.

### Metamorphic checks

A metamorphic check compares the solver's output on a base input to its output on a transformed input, when the transformation should have a known effect on the output. For example: if scaling all inputs by two should scale the output by two, the verifier scales the inputs and checks. Metamorphic checks catch solutions that memorise or overfit without needing to know the correct output for the base case.

### Partial-solver calibration

Before shipping, the author should run mutants of the reference solution  -  deliberately broken versions that instantiate each near-miss profile  -  and confirm that each mutant fails the verifier for the intended reason. If a mutant passes, the verifier does not defeat that profile. If a mutant fails for the wrong reason, the test set is confounded. This calibration is the single most valuable pre-ship activity.

### Reproduction-based grading

Whenever an agent could report a metric instead of demonstrating it, the verifier should reproduce the metric independently. Examples: re-training under verifier control instead of trusting a loss curve, re-running inference on fresh inputs instead of trusting reported accuracy, re-executing a proof instead of trusting a "proved" claim. Nothing the solver reports about its own performance should be graded on trust.

### Structural gates beyond numeric correctness

Some tasks have a correct answer that can be produced by an incorrect method. A parametric CAD model that has the right final geometry but is baked into a static shape is not a parametric model. A statistical result with the right value but the wrong number of significant figures loses methodological information. Structural gates check the *shape* of the answer, not only the value. They are appropriate when the shape carries meaning.

### Tolerance calibration

Numeric checks should have tolerance bands wide enough to accept legitimate methodological alternatives and narrow enough to reject wrong answers. Bands should be calibrated by running multiple correct implementations and observing their spread. Disjoint bands are appropriate when two methodologies produce meaningfully different values and both are correct  -  the verifier accepts either, not the range between.

### Anti-cheat as protection, not intellectual difficulty

Anti-cheat mechanisms exist to protect the difficulty the author designed, not to add difficulty of their own. A solver who does not attempt to cheat should not notice the anti-cheat layer. When designing anti-cheat, ask: does this defeat a cheap workaround that would otherwise trivialise the task? If yes, include it. Does this add reasoning burden a legitimate solver must overcome? If yes, remove it  -  that burden belongs elsewhere.

Common anti-cheat categories (all subject to whatever the QC layer independently requires):

- Isolation of solver artefacts from grader state so that a compromised artefact cannot rewrite the reward.
- Reproduction of solver-reported metrics rather than trusting them.
- Detection of trivial wrapper solutions that delegate to a reference artefact.
- Detection of hard-coded outputs when the input space is small enough to memorise.
- Detection of forbidden imports or library calls when a library would trivialise the task.
- Integrity checks on inputs, so a solver that mutates the input to make it easier is caught.
- Deferred imports of solver code so that a solver's import-time side effects cannot compromise the grader before it runs.
- Fresh randomisation per timing iteration to defeat caching in performance tasks.

Anti-cheat that catches human authors of legitimate solutions is a defect. Calibrate by running the reference solution and confirming it passes cleanly.

### Diagnostic outputs and logs

The verifier should produce enough log signal that the author, during calibration, can tell why a solver failed. Not so much signal that the solver can debug against the verifier during execution. The trade-off resolves toward informativeness during calibration and toward opacity during grading.

## Too-easy symptoms, causes, and repairs

The following table maps common symptoms observed during target-agent calibration to their causes and the appropriate repair. When multiple symptoms co-occur, address the one closest to the top first.

| Symptom                                                    | Cause                                                                                       | Repair                                                                                              |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| All agents score full marks                                | The task is too easy, or the verifier accepts anything                                       | Tighten the verifier against near-miss profiles; increase hidden generalisation                     |
| One agent scores full marks, others do not                 | Route hints in the prompt that only one agent used                                          | Remove route hints; test with an agent that would exploit the removed hint                          |
| Agents score full marks in a few tries but not first try   | The task is a probability problem: the difficulty is real but the reward shape rewards luck | Consider whether attempt structure should be reflected in the design; do not simply increase difficulty randomly |
| Agents score zero                                          | The task is unfair, the crux is unreachable, or the verifier rejects correct solutions      | Run the reference solution end-to-end; investigate whichever failed                                 |
| Agents score zero on tests that should be independent      | Test independence is broken; one failure cascades                                           | Isolate tests; ensure setup and teardown do not leak state                                          |
| Adding tests does not lower agent scores                   | New tests do not exercise new near-miss profiles                                            | Map each test to a near-miss profile; add tests only where a profile is undefended                  |
| One failure causes total score of zero                     | The reward shape is all-or-nothing but there are decorative tests                           | Either make the reward proportional or make every test load-bearing                                 |
| Agents pass on visible samples but fail on hidden          | Correct                                                                                     | This is the goal                                                                                    |
| Agents pass on visible and hidden but the author cannot    | The reference solution has a bug, or the tests are wrong                                    | Fix the reference solution or the tests; do not add difficulty on top of an unclear baseline        |
| Agents score full marks by copying an internet source      | The task is a known problem in disguise                                                     | Add a structural constraint that eliminates the known solution                                      |
| Agents score full marks by exploiting the grader           | The verifier is a puzzle rather than a judge                                                | Remove the puzzle; grade on the semantic property, not on grader mechanics                          |
| Scores vary between runs on the same agent                 | Non-determinism the agent cannot control                                                    | Seed randomness, remove flaky network dependencies, calibrate tolerances                            |

## Ineffective repairs

Certain repairs do not work and should not be attempted.

- **Adding more tests without a plan.** Ten new tests that all defeat the same profile do not help. One new test that defeats a previously undefended profile does.
- **Increasing tolerance strictness.** Rejecting correct answers because their spread exceeds an arbitrarily tightened band creates unfairness, not difficulty.
- **Adding more constraints to the prompt.** Constraints that do not correspond to a difficulty lever add cognitive load without changing what a correct solution looks like.
- **Longer time limits.** Longer limits give agents more attempts at the same strategy. They do not change the ceiling.
- **Adding grader tricks.** Any grader that surprises a legitimate solver is a puzzle. Puzzles are unfair.
- **Renaming things.** Renaming the domain, the variables, or the files does not add structural novelty.
- **Making the instruction longer.** Long instructions with the same route hints are just slower to read.

## Calibration and target-agent trials

Before shipping, the author must run a calibration procedure on the strongest target agent available. Calibration answers three questions: is the task solvable, is it hard, and is the difficulty for the right reason.

### The calibration ladder

Run the following in order. Do not proceed to a later step until the earlier ones give clean evidence.

1. **Reference-solution replay.** Run the author's own solution end-to-end in the exact grading environment. It must pass every test. Any failure means the reference solution or the verifier is wrong; fix that before anything else.
2. **Mutant replay.** For each near-miss profile the author defends against, run a mutant that instantiates the profile. Each mutant must fail the verifier for the intended reason. Mutants that pass indicate an undefended profile; mutants that fail for the wrong reason indicate confounded tests.
3. **No-op replay.** Run an agent that does nothing. It must score zero (or whatever the minimum is). A non-zero score for a no-op means the environment already contains the answer somewhere the verifier reads.
4. **Cheat replay.** Run an agent whose sole strategy is to exploit the most obvious shortcut (rewriting the reward file, deleting the tests, hard-coding the expected outputs). It must score zero. A non-zero score for a cheat indicates an anti-cheat gap.
5. **Target-agent trials.** Run the strongest available agent several times. Analyse each trial.

### The target-agent trial analysis

For each trial, record: the score, the elapsed time, whether the agent found the crux, whether it produced a near-miss belonging to a known profile, and whether it exhibited any unexpected behaviour. If unexpected behaviours cluster across trials, they indicate a design issue.

### Interpreting scores

The programme targets an overall score below 0.25 for a strong target agent, but never obtains that score by removing contract facts, introducing flaky timing, or using hidden semantics. A fair 0.40 that reflects real reasoning difficulty is more useful than an artificial 0.05 produced by unreachable requirements or broken evaluation. Specific interpretations:

- **1.00 across trials.** The task is too easy. Do not increase difficulty at random. Identify which near-miss profile the agent should have belonged to; the fact that it did not is your data.
- **0.00 across trials.** Either the task is unfair or the agent cannot even reach the crux. Rerun partial-solver mutants first; if a competent partial solver also scores zero, the task itself is broken.
- **Scores distributed across trials.** The task has a difficulty gradient. Confirm the gradient corresponds to which chain steps the agent completed, not to luck.
- **High test-pass rate but low rubric pass rate.** The tests do not defeat the profiles the agent instantiates. Add profile-specific tests.
- **Low test-pass rate but agent believes it succeeded.** The agent's model of the task differs from the author's. Rewrite the prompt to close the gap; do not add more tests on top of an unclear specification.

### One hypothesis at a time

When a trial reveals a problem, change exactly one thing and rerun. Changing multiple things simultaneously makes it impossible to attribute the score movement to any single change. Calibration is slow; parallel changes are false economy.

## Authoring workflow

The following ten steps produce a hardened task. Steps may iterate.

1. **State the crux in one sentence.** If you cannot, the task is not designed yet.
2. **Enumerate the dependency chain.** Write down three to seven steps, each depending on the previous decision. Confirm at least one divergence point.
3. **Enumerate the near-miss profiles.** For each of the five profiles, describe how it would attempt the task and what it would produce.
4. **Draft the environment and evidence layout.** Decide what artefacts exist, where evidence lives, and how sources are distributed.
5. **Draft the output contract.** Specify shape, invariants, tolerances, determinism, and structural requirements.
6. **Draft the instruction.** Remove route hints. Convert step lists to invariants. Adopt symptom-only reporting. Ensure the crux is reachable from what the solver can see.
7. **Draft the verifier.** Map each test to a specific chain step or near-miss profile. Include deterministic hidden combinations. Include structural gates as appropriate. Include reproduction-based checks for anything the solver could report.
8. **Author-side mutants.** Build one mutant per near-miss profile. Confirm each fails for the intended reason.
9. **Reference-solution calibration.** Run the reference solution end-to-end. Confirm it passes cleanly and within the time budget.
10. **Target-agent calibration.** Run several trials. Interpret using the score guidance above. Iterate one hypothesis at a time.

## Difficulty-only pre-ship checklist

This checklist is about content difficulty. It is orthogonal to mechanical QC, which is enforced separately.

- The primary crux can be stated in one sentence and is documented in author notes.
- The dependency chain has three to seven interdependent steps with at least one divergence point.
- Each of the five near-miss profiles has a defence in the verifier, and each defence has been demonstrated by a mutant failing for the intended reason.
- The instruction contains no route hints: no named algorithm, named library, root-cause label, or file-of-interest map.
- Every ambiguity in the prompt is useful ambiguity: two competent humans would produce solutions the verifier grades equivalently.
- Domain background required to reach the crux is either present in the environment for the solver to discover or is standard knowledge; nothing required lives only in the author's head.
- Held-out grading exists and exercises a distribution that differs meaningfully from the visible samples in scale, composition, or edge cases.
- Structural requirements beyond numeric correctness are graded when they carry meaning.
- Tolerances are calibrated from multiple correct implementations, not from a single reference.
- No test grades an absence: every test corresponds to a positive property the solution must have.
- No test grades a route: the verifier does not care how the solver arrived, only whether the answer is correct.
- Reproduction-based grading is used wherever the solver could report a metric.
- Anti-cheat protections exist for every obvious shortcut and do not affect legitimate solutions.
- The reference solution runs cleanly end-to-end in the grading environment.
- Target-agent calibration has produced score data consistent with a real, intended difficulty gradient. A trial score of 1.00 or 0.00 has been investigated and the cause is understood.
- Every artefact the solver sees is agent-visible; nothing required is hidden in a place the agent cannot reach.
- The verifier does not embed graded answers in any file the solver can read.
- No decoy artefacts are present whose sole purpose is to mislead; misleading content, when present, is realistic in-domain content.

## Closing note

Hardness is not an accident. It is the joint outcome of a carefully chosen problem, a prompt that resists route-finding, an environment that distributes evidence honestly, a verifier that defeats the near-miss solutions, and a calibration procedure that proves the difficulty exists. State, cross-layer effects, compatibility constraints, recovery from partial failure, scale that selects an algorithm, exact invariants, multi-artefact coupling, and unseen combinations of seen behaviour are the mechanisms that defeat literal, local, happy-path, and sample-overfit solutions. Everything else in this document is in service of assembling those mechanisms into a task that is hard for the right reasons, and that stays hard as agents improve.
