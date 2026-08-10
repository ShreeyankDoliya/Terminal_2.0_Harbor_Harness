
## ===== DECISION POINT (task#9, after single-trace SASCA pass@2 too-easy) =====
STATE: PR #1 (dynamo-2aa7e07-security) commit 8a314f5 open, needs-revision, pass2 FAILED 2/2 solved (too-easy).
Oracle ruled single-trace Kyber SASCA SKIP (uncalibratable: disclosed layout = full factor graph = Mechanism-B; NTT textbook-cued to SASCA).
4 sub-designs walled on this slot: RE(skip), RSA-DPA(skip), 2-leak Kyber(no-go), 6-leak single-trace SASCA(pass2 too-easy).

USER MANDATE (ULW, asleep): "do whatever you want to make this task success ... dont stop or wait for my opinion or choice. Decide best on your own and make this task a success." + "Dont stop until you get 8 greens."

MY PLAN: fired fresh Oracle design consult (bg_487c40d8) to either (a) name+design ONE genuinely fresh Cryptography crux that is provably IT-orthogonal + novel vs my 4 submitted (snakeseal/halyard/petrel/kestrel) + NOT textbook-cued + keyless-oracle + timeout-immune, gate it OFFLINE before any CI spend; or (b) confirm the slot is conclusively dead -> SKIP.
IT-orthogonal families known: masking-SCA (=petrel, used), biased-randomness/lattice (=halyard, used). Fresh crux must escape both without novelty collision.
NEXT: on Oracle return -> if BUILD, offline-spike-gate (oracle exact+fast, naive provably-flat/silent-wrong, AND simulate competent-correct-attack to confirm it does NOT trivially solve) THEN ship; if SKIP, write memory lesson (single-trace-SASCA-mandatory-disclosure uncalibratable) + report.
Reusable scaffolding retained: new_task/t9_kyber_proto/ (generator + JT beam-MAP BP oracle).
