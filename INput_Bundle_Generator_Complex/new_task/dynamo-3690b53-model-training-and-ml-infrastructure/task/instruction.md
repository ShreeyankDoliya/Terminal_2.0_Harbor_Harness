`/app/train.py` is a small, fully deterministic neural-network training script (it uses helpers in `/app/mlp_core.py`). A sample dataset lives under `/app/data/`. Because everything is seeded, training to completion always yields exactly the same final weights.

The script has three modes:

- `python /app/train.py --mode full --data <dir> --out <file>` trains straight through and writes the final weights.
- `python /app/train.py --mode save --data <dir> --ckpt <file>` trains the first portion of the run and writes a checkpoint.
- `python /app/train.py --mode resume --data <dir> --ckpt <file> --out <file>` loads that checkpoint and trains the remaining portion, then writes the final weights.

The checkpoint/resume logic in `/app/train.py` is incomplete: resuming from a checkpoint does not reproduce an uninterrupted run. Your job is to fix `/app/train.py` so that a checkpoint-and-resume is **bit-for-bit identical** to running straight through.

The grader checks this as follows. It runs `--mode save` with **only the first part** of a dataset to produce a checkpoint, then runs `--mode resume` with **only the remaining part** of that dataset to produce `/app/final.npy`. It requires `/app/final.npy` to be byte-for-byte equal to the weights that `--mode full` produces on the whole dataset. Two things to note: the grader uses a **different random data seed** than the sample in `/app/data`, so the final weights cannot be precomputed or hard-coded; and because no single stage ever sees the whole dataset (save gets only the first part, resume only the rest), you cannot retrain from the beginning at either stage — the checkpoint itself must carry everything needed to continue the run exactly.

You may edit `/app/train.py` however you wish, but do **not** change the training computation itself — the optimizer update, the model, the loss, and the order in which data is consumed must stay exactly as given. Only the checkpoint and resume behavior should change.

The deliverable is the corrected `/app/train.py`. `/app/final.npy` is produced by the grader when it runs your `--mode resume`; it must be a one-dimensional NumPy `float64` array of length 808 — the concatenation, in order, of the first-layer weight matrix (flattened), the first-layer bias, the second-layer weight matrix (flattened), and the second-layer bias.
