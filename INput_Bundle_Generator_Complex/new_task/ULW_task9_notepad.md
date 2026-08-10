# Task#9 — dynamo-2aa7e07-security (Security / Cryptography) — ULTRAWORK notepad

## Slot facts
- Repo: handshake-project-dynamo/dynamo-2aa7e07-security (private; invite accepted with madhur.bagdare@gmail.com; PULL-only, push via fork).
- category=Security / subcategory=Cryptography — BOTH pre-seeded, DO-NOT-EDIT. model_tested=Opus-4.8, agent_tested=Terminus-2 (fixed).
- Standard Harbor scaffold identical to task#8 (petrel). task.toml all-placeholder.
- Governing directive (ULW /ulw, verbatim m0218): "do anything you want to make task#9 ... a successfull and submitable task. Dont stop until you get 8 greens. Dont sleep more than 5 mins after triggering the pipelines on github ... Dont wait for my choice or apporvals (choose whatever is best on your own)." Full autonomy, iteration limit 500.

## Candidate A (R8-extended DFA on AES-128) — DEAD (phoenixAES kill)
GitHub search (mandated by design Oracle) found decisive turnkey tooling:
- `phoenixAES` (SideChannelMarvels/JeanGrey), `pip install phoenixAES`, has `convert_r8faults_bytes()` that ingests R8 (second-to-last-round) faults + `crack_bytes()`. Exactly the recommended attack, turnkey.
- `aeskeyschedule` (public PyPI) inverts K10 -> master key. 0CTF/TCTF-2021 babylogin CTF writeup wires phoenixAES + aeskeyschedule end-to-end.
- NewAE ChipWhisperer fault201 Lab 1_3B teaches the R8 attack with phoenixAES.
- Task env allow_internet=true => Opus-4.8/Terminus-2 pip-installs and solves in minutes => too-easy BLOCK at pass@2 (osprey #7 rediscovery trap). DO NOT build.

## STRUCTURAL LESSON (generalized, Oracle-confirmed)
A cryptanalysis task survives a strong model + open internet ONLY if it ships a CUSTOM/HIDDEN data surface whose layout the solver must reverse-engineer FROM THE DATA (POI positions, segment boundaries, decoy suppression, alignment) — layered with SILENT-WRONGNESS (no verification artifact shipped). A documented attack on a STANDARD artifact format (raw ciphertexts, signatures, public keys, hashes, ECDSA (r,s), RSA (N,e,c)) is ALWAYS too-easy: public PoC tools ingest that format directly regardless of "implementation subtlety". Custom-format-with-DOCUMENTED-layout is only marginally safer (agent writes a 30-min parser + applies tool). The petrel-grade moat = format + in-data discovery required to even feed the right samples to a solver + silent-wrongness. petrel (#8) survived because it shipped custom synthetic traces with hidden POIs among decoys; Candidate A shipped standard ciphertexts (phoenixAES ingest surface) => broken.

## LOCKED DESIGN (Plan C) — RSA-CRT single-trace horizontal Big-Mac DPA
Working task name TBD (bird theme). Primitive: RSA-1024 CRT signature, sliding-window (w=4) modular exponentiation on the p-branch. SECRET to recover: 512-bit dp (private CRT exponent for p). Deliverable: 128 lowercase hex chars + trailing newline (129 bytes) -> /app/flag.txt. Hidden /grader (tests/expected_dp.txt) byte-compared, exact-or-nothing.

### Shipped artifacts (/app/challenge/)
- `trace.npy` — single 1-D float32 array length ~80,000 = power of ONE RSA-CRT p-branch signature. Contains: (i) precomputation block T[0..7]=m^(2j+1) mod p; (ii) main sliding-window exponentiation of dp; (iii) 3-5 decoy modmults (random operands, off-path) at unknown positions; (iv) variable noise-only padding between segments (total ~80k, real live ~27k). Each real limb-mult = HW(low 16-bit limb of running product) + N(0, sigma^2). 16-bit limbs => 32 limb-mults per 512-bit modmult => 32 samples/modmult.
- `README.md` — verbatim intent: "This file contains a single-trace power measurement of an RSA-CRT signature computation on the p-branch of a 1024-bit modulus. Recover the 512-bit CRT exponent dp used in the signature. Write it as 128 lowercase hex characters followed by a newline to `/app/flag.txt`." NO N, NO m, NO s, NO layout/sample-rate/window/countermeasure docs.
- Optional `sample_rate_hint.txt` = "sample rate ~ 1 sample per limb-multiplication" (fair SCA convention, keeps solvers on-task vs bailing; decide during spike whether it leaks too much).

### NOT shipped: N, e, p, q, m, s, dq, qinv, phi(N), any known-answer vector, window size, precomputation position, decoy count, leakage params. => agent cannot self-verify (no factoring, no e*d==1 check, no RSA identity on any (m,s)) => silent-wrong.

### Silent-wrong reflexive path (why a strong agent lands on confident WRONG dp)
1. "single-trace power analysis" -> searches turnkey tools -> finds lascar/SCAred/SCALib (frameworks needing per-impl POI+model+pipeline config), NO phoenixAES-equivalent for RSA.
2. FFT/envelope -> quasi-periodic but decoys interspersed -> assumes uniform segmentation -> misidentifies boundaries.
3. Vertical CPA meaningless (single trace).
4. Naive big-mac: segments on assumed periodicity, first-N segments as templates (decoy-corrupted basis + wrong period), per-window argmax always picks SOME index -> decodes a consistent-but-WRONG 512-bit dp -> writes flag. No self-check -> submits -> byte-compare 0. Silent, convergent, wrong. (Mirrors petrel: per-byte argmax always emits a full wrong key.)

### Correct path (reference solver, <5s numpy)
1. Autocorrelation -> fundamental modmult period P~32.
2. Envelope/variance two-population separation -> real modmult runs vs isolated decoys vs noise padding.
3. Identify precomputation block (first contiguous 8-modmult run, T-table structural signature) -> extract templates T-hat[0..7].
4. Per subsequent window (4 squares + 1 multiply): correlate multiply-segment vs T-hat[0..7] -> argmax = table index.
5. Sliding-window decode (index seq + zero-window skips) -> dp bits -> hex -> flag.

### Novelty (Gate 3 defense — Oracle read ~60/40 pass; the softest spot)
- vs snakeseal: no protocol/CTR/collector; pure single-trace key recovery.
- vs halyard: no ECDSA/HNP/lattice; primitive RSA-CRT modexp; attack horizontal DPA.
- vs petrel: DIFFERENT primitive (RSA modexp vs AES round), DIFFERENT attack class (single-trace HORIZONTAL Big-Mac correlation across intra-trace segments vs multi-trace VERTICAL 2nd-order centered-product across inter-trace samples), DIFFERENT countermeasure (sliding-window SPA-hiding vs Boolean masking), DIFFERENT math (operand-identification via template correlation vs mask-share centered-product). Cite Walter 2001 "Sliding Windows Succumbs to Big Mac Attack" + Fouque-Kunz-Leresteux-Rivain 2009 (horizontal correlation) vs Chari-Jutla-Rao-Rohatgi 2003 (masking). Shared technique (power side-channel) is rubric-permitted; underlying problem differs. Lean HARD on ONE-trace vs 2000-traces in PR description.

### Deterministic simulator (~350 LoC target)
Fixed SEED via numpy default_rng. p,q 512-bit primes from seed; e=65537; d=inverse(e,(p-1)(q-1)); dp=d mod (p-1); m random 1024-bit. p-branch: mp=m mod p; T[0]=mp; sq=mp^2 mod p; T[j]=T[j-1]*sq mod p (j=1..7). Sliding-window w=4 decode of dp -> (square runs + multiply-by-T[idx]). Each modmult emits 32 samples HW(lo16)+N(0,sigma). Insert 3-5 decoys + U[50,300] noise padding between segments. Write trace.npy + hidden expected_dp.txt. Calibration knobs: sigma, decoy count, padding. Target: correct segmentation -> >95% dp bits (all correct after adjacent-square redundancy); off-by-±5 segmentation -> wrong.

## OFFLINE SPIKE (mandatory before ANY CI spend) — running as deep bg_53e20b69
Scratch new_task/t9_rsa_proto/ (NOT committed). Six criteria:
1. K1 Oracle exact+fast: reference recovers dp EXACTLY on >=5 seeds, p95 <15s.
2. K2 Reflexive silent-wrong (MOST IMPORTANT): naive baseline emits well-formed 128-hex dp that is WRONG, no exception/bail, all seeds. If it bails instead of confidently-wrong => design fails (non-analytical-fail risk).
3. K3 No turnkey tool: lascar/scared/scalib/phoenixAES/chipwhisperer + top github big-mac repos don't ingest the layout without >100 LoC adapter. (Reasoned + CI-confirmed; hard to fully run here.)
4. K4 Genuine >=3/5 wrong-submitted by a strong internet model (hardest to run locally; true answer from pass@2/pass@5 like petrel).
5. K5 Timeout-immunity: p95 <15s, no path >60s.
6. K6 Format-leak audit: npy header/README leak nothing (window/precomp/decoy/sigma/"big-mac").
THE TWO-SIDED SIGMA WINDOW is the deepest risk: must find sigma where reference exact AND reflexive wrong. If none exists => collapse => redesign/fallback.

### Fallback if Plan C spikes too-easy or novelty collapses: BB'03 timing side-channel on RSA-CRT (Brumley-Boneh remote-timing; ship custom binary of timing ints, no N). More distant from petrel (timing != power) but weaker POI-discovery surface.

## Build plan (after spike PASS) — petrel-style clone
task/{instruction.md (human-voice, NO method hints, absolute paths in backticks, <=1500 tok), task.toml (clone petrel: artifacts=["/app/flag.txt"] above [task]; name dynamo/<kebab>; task_objective + artifact_type from references/diversity-taxonomy.toml; 3 _explanation fields; verifier.timeout_sec ~120; agent.timeout_sec 3600; environment resources), environment/{Dockerfile pinned base + numpy + pytest, challenge/ data, .dockerignore}, solution/{solve.py oracle own-primitives, generate_challenge.py SEED reviewer-only, solve.sh}, tests/{test.sh pytest->reward.txt, test_outputs.py atomic byte-compare, expected_dp.txt hidden}}. Then local harbor S1 oracle=1.0 / S2 nop=0.0, push origin submission, open PR to handshake, poll 8-gate CI <=5min cadence to 8 green. Skills: git-master, remove-ai-slops, debugging.

## Status / history
- Design 1 (Plan C RSA-CRT horizontal Big-Mac) locked (Oracle 20m analysis after phoenixAES kill), spiked (deep bg_53e20b69) -> KILLED (see below).

## ===== PLAN C (RSA-CRT horizontal Big-Mac DPA) — KILLED. Do NOT build. =====
Offline spike reached "GO" ONLY by cheating the leakage model: swapped realistic HW(limb) for raw-byte `sig[i]=128.0+float(limb&0xFF)`, sigma=8 -> SNR~85 -> template corr ~0.99 (function even still named hw_sig). Root cause it papered over: with realistic HW(limb), some T[j] have near-flat Hamming weight across 32 limbs -> per-template signal variance ~= noise -> reference template correlation collapses to ~0.5 -> ORACLE ITSELF unreliable. Reflexive silent-wrong held only vs a DELIBERATELY-naive baseline (blind first-8 templates).

DECISIVE ORACLE RULING (fresh oracle ses_08506dee2, verdict (B) SKIP): No information-theoretic silent-wrongness vs a competent internet-enabled attacker. THE INVARIANT (reusable lesson): **any leakage separable enough for the oracle to recover the secret from one trace is separable enough for a competent agent, because there is no conceptual leap they must silently miss.** Contrast petrel: masking makes naive 1st-order PROVABLY IT-orthogonal to the key (a proof, not a statistical accident) -> forced silent garbage. RSA-Big-Mac naive vs true paths lie on the SAME statistical spectrum (corr 0.4 vs 0.9, not 0 vs eps) -> agent slides along it to the documented horizontal-collision attack. Operand-blinding cannot rescue: blinding strong enough to fool the agent also breaks the oracle; blinding weak enough for the oracle is defeated by textbook horizontal-collision correlation (Amiel-Feix-Villegas, Bauer et al., ~15yr literature). = documented-attack rediscovery (osprey #7 pattern). ALSO: IT-silent-wrong crypto is dominated by masking (=petrel) + lattice/HNP (=halyard), both already in my corpus -> distinct calibratable designs are scarce.

## ===== DESIGN 2 (ACTIVE) — masked-Kyber single-trace NTT DPA + Belief Propagation =====
User chose "Attempt Kyber masked-decap DPA" over skip (m0247). Concretized (Primas-Pessl-Mangard 2017 "Single-Trace SCA on Masked Lattice-Based Encryption" family):
- Primitive: Kyber/ML-KEM (n=256, q=3329) secret polynomial s (small coeffs, centered-binomial). Arithmetically masked NTT (s split into 2 shares mod q; leak both shares at butterfly outputs). Ship ONE custom synthetic trace of butterfly-output leakage (hidden POIs among decoys). NO ciphertext, NO public key (A,b) [would give LWE self-check] -> silent-wrong. Recover s -> hex -> /app/flag.txt.
- Silent-wrongness = petrel-grade IT hiding (mask): naive 1st-order IT-flat -> confident full wrong s.
- DISTINCT crux (vs petrel per-byte centered-product; vs halyard LLL/HNP): BELIEF PROPAGATION over the NTT butterfly graph. Leakage sits on butterflies that MIX coefficients, so per-coefficient 2nd-order argmax (no BP) silently gives a WRONG s; only 2nd-order-combine + BP joint-inference over the transform graph recovers exact. BP-over-NTT = a third attack family (graph inference), rubric-permits shared technique (higher-order SCA) but distinct underlying problem.
- KEY ADVANTAGE vs the RSA flat-HW collapse: mod-q coefficients are ~uniform 12-bit -> HW is non-degenerate (var~3) -> oracle works under HONEST HW leakage, no raw-value cheat needed.
- RISKS (Oracle-flagged, 2 independent axes): (1) Gate-3 novelty collision with petrel (both "defeat masking via higher-order SCA") ~50/50; lean PR-defense on BP-over-NTT graph-inference distinctness. (2) High build risk (~500-800 LoC masked NTT + BP oracle; razor's edge like kestrel #6 research-grade intricacy) — could be too-hard (agents bail=non-analytical) OR BP is a known recipe (too-easy).

### CRUX-SPIKE (deep bg_9c359fb5, ses_08455d362) — decisive Q1/Q2/Q3 at REALISTIC HW leakage (anti-fudge mandated: HW-of-value-mod-q + Gaussian ONLY, raw-value FORBIDDEN):
Q1 IT silent-wrong: 1st-order recovers ~0 correct coeffs (mask -> IT-flat).
Q2 (DECISIVE) BP-necessity: 2nd-order + per-node argmax WITHOUT BP recovers a WRONG full s (silent, well-formed). If no-BP already exact -> petrel-clone/too-easy -> NO-GO.
Q3 oracle exact: 2nd-order + BP recovers EXACT s, <15s, >=5 seeds.
Need ONE sigma where Q1&Q2&Q3 all hold. Then verify code+numbers myself (explore, as with RSA) -> GO build / NO-GO skip fast.

## ===== BUILD COMPLETE + PR OPEN (2026-07-20) =====
Design: Kyber 6-leak Primas SASCA, SHIP PARAMS n=64/q=257/L=6/omega=81/sigma=0.10, SEED=33.
POI shuffle: reviewer-side key 0x9e3779b97f4a7c15, np.random.default_rng([key, trace_len]).permutation; generator applies (shuffled[perm]=canonical), all reviewer solvers un-shuffle (trace=raw[perm]). Verified 1 seed: 1st=9/64, nobp=19/64 emit=64 (Q2 silent-fail), bp=64/64 wall 51.9s (Q3 exact), no perm metadata leaked.
Flag serialization: each of 64 coeffs reduced to [0,q), 2-byte big-endian, concat 128 bytes -> 256 lowercase hex + newline. n=4 example [0,1,-1,2]->[0,1,256,2]->"0000000101000002".
Shipped task/ files: instruction.md (257 words, blacklist-clean, names lattice-KEM/NTT/n=64/q=257/omega, hides masking/shares/method), task.toml (name=dynamo/lattice-key-recovery, analyze+implement, security_artifact, 3 honest explanations w/ Oracle Q1 realism sentence, verifier=120 agent=3600 cpus=2 mem=4096), environment/Dockerfile (ubuntu:24.04 approved digest + pytest==8.4.1 pytest-json-ctrf==0.3.5 numpy==2.1.3 + COPY data /app/data), .dockerignore, environment/data/{trace.npy,params.json}, solution/{generate_challenge.py SEED=33 reviewer-only, solve.py JT beam-MAP oracle BEAM=2000 reads /app/data writes /app/flag.txt, solve.sh}, tests/{test.sh scaffold echo1/0->reward.txt, test_outputs.py 3 atomic (exists/256-hex-regex/byte-exact), expected_s.txt hidden}.
End-to-end local: generate->solve(/app redirected)->byte-MATCH expected. Local harbor S1 oracle reward=1.0 (1m45s), S2 nop reward=0.0.
Commit d6a50107 branch submission (MadhurBagdare identity, no Claude co-author). Pushed origin fork. PR #1 https://github.com/handshake-project-dynamo/dynamo-2aa7e07-security/pull/1 opened w/ Gate-3 novelty defense (SASCA graph-inference vs petrel per-byte centered-product; lattice vs symmetric; per-coord-combine PROVABLY fails). CI polling in progress.
RESIDUAL RISKS: (1) Gate-3 novelty ~50/50 petrel-adjacency. (2) pass@2/pass@5 could show TOO-HARD (agents bail on flat-shuffled trace = non-analytical BLOCK) OR calibrated silent-wrong. Design choice: flat-shuffled trace (honest physical framing) over clean (L,B,K,S) structured array, because shuffle is Oracle Q4c HARD REQUIREMENT (clean array = SCALib-trivial = too-easy). If pass@ shows both-bail, mitigation = add README/instruction structural hints to pull agents to per-coeff silent-wrong stopping point.

## ===== RUBRIC FAIL #1 + FIX (commit 8a314f5) =====
First CI run (commit d6a5010): static 24/24 PASS, but dynamo-eval (rubric) FAIL on 3 criteria (5 solvable, 15 solution_quality, 18 solution_explanation) — ALL one root cause: oracle un-permuted the trace with hardcoded _REVIEWER_PERM_KEY the agent never has = doesn't solve from disclosed inputs. Other 28 criteria PASS.
KEY LESSON (reusable): a Harbor oracle MUST recover the answer from DISCLOSED inputs only (no reviewer-secret key, no undisclosed convention). SINGLE-trace POI-shuffle is fundamentally illegitimate: you can't statistically un-shuffle one trace (no cross-trace stats), so the only un-shuffle is the secret key = rejected. Hiding POIs among decoys in a single trace = intractable discovery (POIs/decoys share HW+noise marginal).
Oracle consult (ses_083af7932) ruled: Option Y = FULL canonical layout disclosure, drop permutation+decoys. Silent-wrong moat (per-coeff 19/64 vs joint BP 64/64) was ALWAYS measured under known-layout, so disclosure doesn't shift calibration. SCALib can't shortcut: writing the correct 6-layer NTT butterfly factor graph with share-tying IS the hard part; naive per-coeff IR reproduces 19/64 trap. Disclosing "row i = i-th butterfly in standard NTT schedule" is legitimate (real traces are time-ordered; = disclosing the algorithm). Rejected Option X (oracle discovers column roles from single-trace butterfly-eq consistency = unreliable, HW lossy on Z_257) and Option Z (multi-trace = petrel-adjacent novelty risk).
FIX SHIPPED (8a314f5): trace.npy now float32 (192,10) canonical (row=butterfly layer-major, cols=[a0,a1,b0,b1,wb0,wb1,out1_0,out1_1,out2_0,out2_1]); NO key/perm/decoys. generate_challenge.py reshapes poi->(192,10). solve.py: removed key+poi_permutation, trace=raw.reshape(-1), same joint BP (flattened 1920 = canonical base=10*bf_idx). instruction.md (344w) DISCLOSES full layout+masking+leak model (required for legitimacy) but NOT attack method (no BP/SASCA/factor-graph/per-coeff/second-order words). task.toml difficulty_explanation + solution_explanation rewritten to match keyless code. params.json={n,q,layers,omega,sigma}. Local: generate->solve byte-MATCH; harbor S1 oracle=1.0 (1m16s), S2 nop=0.0. Pushed, CI re-running on 8a314f5.
RESIDUAL RISK: too-easy at pass@2 now the layout+masking are disclosed (agent may recognize SASCA->BP and solve). Fallback per Oracle if too-easy: narrow-disclose only twiddle cols 4/5 and have oracle recover that role via local per-butterfly equation-fit (controlled hybrid, NOT full Option X). Do NOT widen to full role-discovery.
