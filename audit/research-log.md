# CRUCIBLE research log

Append-only. Each invocation adds a dated block and never overwrites a prior one. Phase R runs before Phase 0 on every invocation.

## 2026-08-11 - Phase R, invocation 1

### Shared corpus check

The contract resolves `research/` at the parent project root as a sibling of `trinity/`. No such directory exists at the parent root. Twenty-two papers plus a `HARDNESS.md` index are held at `trinity/research/`, inside the submodule the contract says holds only the three contracts and shared documentation. Recorded as coverage gap `C-RESEARCH-CORPUS-NOT-AT-PARENT-ROOT`, capping at HOLD. The corpus was read in place rather than restaged, because ENGRAM is the sole writer of the shared corpus and CRUCIBLE writes no byte into it.

Load-bearing papers already held, mapped to the contract clause each grounds: `2604.15302-diagnosing-llm-judge-reliability-conformal-prediction-sets-and-transitivity-violations`, `2606.13685-the-coin-flip-judge-reliability-and-bias-in-llm-as` and `2606.19544-reliability-without-validity` ground verifier principle 5a; `2605.14271-auditing-agent-harness-safety` grounds the gate concept itself; `2606.08960-hardening-agent-benchmarks-with-adversarial-hacker-fixer-loops` grounds the FORGE Phase 3 adversarial lane this audit reconciles against; `2606.07805-beyond-goodharts-law` and `2410.13343-do-llms-overcome-shortcut-learning` ground the reward and shortcut classes; `2601.11868-terminal-bench` is the benchmark under audit.

### External sweep

Searched across dataset leakage and contamination screening, reward hacking and verifier bypass, LLM-as-judge reliability, statistical rigor for evaluations, and supply-chain provenance and audit tooling. Saturation was not reached on any axis in this invocation. Recall was still growing when the sweep stopped, so this block is a partial pass and the sweep is owed again on the next invocation. Recording this honestly rather than claiming exhaustive coverage, because the contract requires widening until recall stops growing.

### Findings that bear on required instruments

Contamination and freeze-date methodology. Cross-Context Verification (arXiv 2603.21454) proposes session-isolated analysis, where a memorised solution reproduces across independent sessions at temperature zero while genuine reasoning varies. TRACER (arXiv 2605.24079) does semantic-aware fine-grained contamination detection for code models, citing clone-detection lineage for near-miss detection through normalization. SWE-PRBench (arXiv 2603.26130) states the clearest freeze-date protocol found: a six-month collection window ending at the freeze date with a thirty-day minimum age. No paper was found applying near-duplicate screening to Terminal-Bench with a stated freeze date, which is directly relevant because this project commits Terminal-Bench-shaped bundles and its own freeze-date table root is null.

Reward hacking and verifier bypass. Hardening Agent Benchmarks with Adversarial Hacker-Fixer Loops catalogs known bypasses including git-history exploits on SWE-bench, CUDA bypasses on KernelBench and monkey-patching on RE-Bench, and it distinguishes reward hacking from harness-level cheating. Auditing Reward Hackability in Code RL (arXiv 2606.16062) reports forty-five process-isolation exploits across eight major agent benchmarks and roughly fourteen percentage points of inflation across one hundred thirty-four model submissions. RewardHackingAgents (arXiv 2603.11337) is the closest match to this project's threat model: where the judge is executable code inside the agent's editable workspace, evaluation integrity becomes part of the problem, and evaluator locking eliminates tamper attempts at bounded overhead. BenchJack (arXiv 2605.12673) offers an eight-class taxonomy of evaluation flaws. Notably, Terminal-Bench 2.0 is reported to run a single-shot adversarial exploit agent during task auditing with manual human review, which is the closest published analogue to the FORGE Phase 3 lane recorded in this project's EDICT.

Escalation fuel. The sweep found no established line of work on cryptographic tamper-evident provenance of rollouts. Signed trajectories and attested execution are substituted in the literature by per-episode workspace isolation, patch tracking and log-replay classification. This project's contract requires a trajectory Merkle root agreeing exactly with an operator-signed root, which is stronger than published practice and correspondingly has no off-the-shelf implementation to adopt. Recorded as escalation fuel for the next required-instrument set; discovery alone raises no disposition.

Judge reliability. Judging Judges (arXiv 2406.07791) is the canonical position-bias reference, introducing repetition stability, position consistency and preference fairness over one hundred fifty thousand evaluation instances. The large 2026 follow-up over twenty-one judges and roughly five hundred forty-one thousand judgments reports test-retest reliability above 0.95 coexisting with position bias above 0.10 in two production-deployed judges, and judge rankings shifting up to fourteen positions across benchmarks. This bears directly on the audited pipeline: `scripts/judge_trajectory.py` issues one judge call per trial with no repetition, no position randomization, no conformal set and no perturbation suite, which is precisely the discipline verifier principle 5a makes mandatory before a judge verdict may be admitted.

Statistical rigor. For a single benchmark with one hundred binary trials the ninety-five percent Wilson interval half-width runs seven to nine and a half percentage points across the success-rate band where most agent configurations sit, so differences below roughly eight to ten points are inside normal uncertainty. The audited pipeline reports `pass_summary.json` as a point estimate from a single run per task with no interval, no replication and no significance test, and computes `combined_score` as an unweighted mean of a deterministic percentage and a single-sample judge percentage. Bayesian alternatives to pass@k (arXiv 2510.04265) and intraclass correlation for run-to-run agent variance (arXiv 2512.06710) are the relevant remedies.

Supply chain and audit tooling. The in-toto attestation framework defines the envelope used by Sigstore and SLSA, with DSSE as the wire format carrying a statement of type, subject and predicate. This matches the DSSE verifier already implemented at `memory/verifier.py`, so the external-signature path this project needs is a standard shape rather than a bespoke one. The commonly cited 2026 open-source scanner stack is Semgrep for SAST, Trivy for dependency, container, infrastructure and secrets, Grype for additional CVE coverage, Syft for SBOM and Gitleaks for secrets. Guidance is explicit that SLSA verifies build integrity and not code security, so provenance attestation never substitutes for the scanner set.

### Sources

- https://arxiv.org/html/2603.21454v1
- https://arxiv.org/pdf/2605.24079
- https://arxiv.org/html/2603.26130v1
- https://arxiv.org/pdf/2606.08960
- https://arxiv.org/html/2606.16062v1
- https://arxiv.org/html/2603.11337
- https://arxiv.org/html/2605.12673v1
- https://arxiv.org/abs/2605.20744
- https://arxiv.org/abs/2605.02964
- https://arxiv.org/pdf/2604.15149
- https://arxiv.org/abs/2406.07791
- https://arxiv.org/pdf/2606.19544
- https://arxiv.org/html/2604.15302v1
- https://arxiv.org/pdf/2509.18658
- https://arxiv.org/pdf/2510.04265
- https://arxiv.org/pdf/2512.06710
- https://arxiv.org/pdf/2602.22953
- https://arxiv.org/pdf/2605.19779
- https://arxiv.org/pdf/2505.15055
- https://slsa.dev/blog/2023/05/in-toto-and-slsa

### Staged papers

None. No paper was downloaded into `audit/research/` on this invocation. Every paper read was already held in the corpus at `trinity/research/`, and the externally discovered papers above are recorded as citations for the next invocation to stage as side-by-side PDF and markdown pairs under one id-slug stem. Recorded as an open item rather than a completed staging step.
