# Ultrawork Notepad — Build dynamo/petrel-key-recovery to 8 green CI
Started: 2026-07-19

## Goal
Author a Security/Cryptography TB2 task in handshake-project-dynamo/dynamo-7d468ad-security
and drive ALL 8 CI gates green with valid pass@ analytical fails + no agent-timeout errors.

## Repo facts (ground truth)
- model_tested=Opus-4.8, agent_tested=Terminus-2 (FIXED). Same model that passed task#5/#6.
- 8 gates: static, rubric-review, duplicate/novelty, validation(oracle=1.0/nop<1.0),
  pass@2 (>=1 genuine fail; HARD 3600s/1hr agent budget), automated deep_review,
  pass@5 (>=3/5 genuine ANALYTICAL fails: reward0, ran to completion, sound approach;
  NOT crash, NOT timeout-with-progress), gate.
- Flow: fork -> branch `submission` -> PR to handshake. origin=fork (writable via https token),
  upstream=handshake (403 read-only). SSH resolves to WRONG identity -> use https token URLs.
- Base image (approved python): public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:01f42367a0a94ad4bc17111776fd66e3500c1d87c15bbd6055b7371d39c124fb
- Deps to bake (pinned): numpy (oracle needs it), pytest==8.4.1, pytest-json-ctrf==0.3.5.
- Taxonomy: category=security (fixed), subcategory=cryptography (fixed),
  task_objective=["analyze","implement"], artifact_type=["security_artifact"].
- Layout: task/{instruction.md,task.toml,environment/{Dockerfile,data/},solution/{solve.sh,solve.py,generate_challenge.py},tests/{test.sh,test_outputs.py,expected_key.txt}}
  solution/ is NOT in agent image (mounted only for oracle run) -> safe for generator+key.
  tests/ overlaid at verify time only -> expected_key.txt hidden from agent.
  environment/data/ IS agent-visible -> traces + plaintexts only (NO key, NO mask, NO POIs, NO ciphertext).

## Design — petrel-key-recovery (2nd-order CPA vs 1st-order masked AES-128)
Mechanism A (silent-wrongness) + C (POI discovery). NOT algorithm-rediscovery (osprey trap).
- Ship: synthetic power traces (T x S floats) + T known plaintexts (16B). First-order
  Boolean-masked AES-128 round1: sensitive v=SBOX[pt^k]; leaks HW(v^m) @ hidden sample +
  HW(m) @ hidden sample (fresh per-trace-per-byte mask m), + Gaussian noise, among decoys.
- Deliverable: recovered 16B key as 32 lowercase hex + newline @ /app/flag.txt. Verifier
  byte-compares to tests/expected_key.txt. NO ciphertext shipped (failing agent writes wrong
  key and FINISHES -> clean analytical fail, not a timeout loop).
- TRAP: naive first-order CPA (corpus default) silently returns garbage (masking decorrelates
  single samples). Agent must diagnose masking + escalate to correct 2nd-order CPA.
- Timeout-safe: small traces -> all approaches finish in seconds -> failures analytical.
- Difficulty knob: noise sigma / trace count T / masking order (1st->2nd). Smooth. If pass@2
  "too easy" -> raise sigma / drop T / go 2nd-order-masked (needs 3rd-order). If oracle
  unreliable -> more T / lower sigma.

## Scenarios (the contract) — each needs RED->GREEN + real-surface artifact
S1 oracle: harbor run -p task --agent oracle == reward 1.0 (key recovered).
S2 nop: harbor run -p task --agent nop == reward 0.0 (no flag).
S3 oracle robustness: 500 seeds -> 500/500 exact key recovery; log worst-case secs.
S4 TRAP proof: textbook first-order CPA on the shipped instance -> recovered != ground-truth
   (proves the silent-wrongness plateau is real).
S5 CI: 8/8 gates green; pass@2 >=1 valid fail; pass@5 >=3/5 valid analytical fails.

## Plan (waves)
W0 [done] gather conventions + fork/remotes + notepad.
W1 Oracle vet math+params (bg_65e26793) -> lock generator/oracle formulas + start params.
W2 prototype generator + 2nd-order-CPA oracle in petrel_proto/; prove S3+S4 offline.
W3 finalize into task/: generate data, solve.py, generate_challenge.py, instruction.md,
   task.toml, Dockerfile+data, tests. Local harbor S1+S2.
W4 fork push submission + PR. Poll CI <=5min. Fix each gate. Loop to 8 green (harden if needed).
W5 cleanup proto/scratch; final report.

## Findings
- (repo) validation gate expects oracle=1.0 & nop<1.0; tests write reward.txt 1/0.
- (rubric) resource_configuration: difficulty must be INTELLECTUAL not compute -> keep traces small.
- (rubric) reviewable: expected values DERIVED not hardcoded -> ship generate_challenge.py so
  reviewers regenerate traces+key deterministically; solve.py recovers key w/o hardcoding.
- (rubric) anti_cheat: key/mask/POI must NOT be agent-readable -> only traces+plaintexts in data/.

## Learnings
- LOCKED math (Prouff-Rivain-Bevan centered product): combiner = centered product of the two
  share samples Tc[:,i]*Tc[:,j]; predictor = HW(SBOX[pt^k]). E[centered product] is AFFINE in
  HW(v) (v=0->+2, v=0xFF->-2); Pearson |r| is affine-invariant so plain HW predictor is optimal.
- POI indistinguishable univariately: HW(v^m), HW(m), HW(decoy) all ~ same marginal + same noise;
  only the BIVARIATE centered product reveals the true (val,mask) pair -> Mechanism-C discovery crux.
- Oracle speed: pairwise-product tensor Q[t,i,j] is byte-INDEPENDENT -> compute once, reshape
  (T,S^2), per-byte single BLAS matmul Pc.T@Q. 32.5s -> 0.16s (200x).
- CALIBRATION (offline, proto.py): LOCKED T=2000 S=64 sigma=1.0 seed=0, per-byte distinct POIs,
  masking order 1. Reliability floor: T=800->62%, T>=2000->100%.

## Proven results (offline, petrel_proto/proto.py)
- S3: 500/500 EXACT 2nd-order recovery @ T=2000/S=64/sigma=1.0, worst-case 0.33s.
- S4: textbook 1st-order CPA trap = 0/500 full matches, avg 0.04/16 bytes (silent garbage).
- Clean separation: correct method 100% deterministic; wrong method 0%. Agent fails = analytical.
- Hardening levers if pass@2 too-easy: raise sigma, add 2nd masking order (needs 3rd-order), raise S, drop T toward floor.

## Status — CI IN PROGRESS (PR #1, commit d501bcb)
harbor=~/.local/bin/harbor (the /opt/homebrew one is goharbor, WRONG). numpy 2.0.2 local, docker 29.4.0.
Local: S1 oracle=1.0 (45s harbor), S2 nop=0.0, S3 500/500, S4 trap 0/16. Shipped key=5f82c2d9cfeb0fa321d7d982f8bd1045.

## CI GATE RESULTS (PR #1)
1 static            ✅ (24/24 deterministic checks)
2 review (rubric)   ✅ (Dynamo eval PASS; ALL 30 criteria PASS/NA; only soft nit crit-17: name the practitioner)
3 similarity (dup)  ✅ (no duplicate; distinguished from FEAL math-cryptanalysis)
4 validation        ✅ (oracle=1.0 / nop<1.0)
5 pass@2            ✅ ***2/2 GENUINE ANALYTICAL FAILS***, wide-margin, on intended 1st->2nd-order crux, NOT timeout
6 deep_review       ✅ (agent_traces_clean, difficulty_evidence, trivial_bypasses_blocked, no_contradictions all PASS)
7 pass@5 (trials)   ✅ ***0/5 solved, 5/5 GENUINE analytical fails***, avg@5=0.000, 0 soft-timeout, 0 reward-hacking
8 gate              ✅ PASS (final)
ratelimit infra     ✅

## FINAL: 8/8 CI CHECKS PASS, 0 FAIL. PR #1 labeled "accepted". MANDATE FULFILLED.
pass@5 verdict: all 5 trials apply 1st-order CPA to masked AES, see flat corr ~0.08-0.10, misdiagnose
as noise, never implement 2nd-order centered-product -> reward 0. "task design, specification, and verifier
are sound, difficulty is genuine." Strongest calibration signal (5/5, like task#3).
CALIBRATION CONFIRMED by real Opus-4.8/Terminus-2: silent-wrongness (A) + POI discovery (C) design works.
awaiting Handshake human R1/R2 review + merge. Optional non-blocking nit (crit-17): name side-channel evaluator in difficulty_explanation.
