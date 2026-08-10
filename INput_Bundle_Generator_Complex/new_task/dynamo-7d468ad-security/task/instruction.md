You have captured power-consumption measurements from a device performing AES-128 encryptions, all under one fixed 16-byte key.

`/app/data/traces.npy` is a NumPy float64 array of shape (2000, 64): 2000 encryptions, each recorded as 64 successive power samples.

`/app/data/plaintexts.npy` is a NumPy uint8 array of shape (2000, 16): the 16 plaintext bytes supplied for each encryption, in the same row order as the traces.

Recover the fixed key used across all 2000 encryptions.

Write the recovered key to `/app/flag.txt` as exactly 32 lowercase hexadecimal characters — the 16 key bytes in order, each as two hex digits — followed by a single trailing newline, and nothing else.
