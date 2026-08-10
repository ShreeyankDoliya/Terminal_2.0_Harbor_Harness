A signing service called Halyard publishes an append-only ledger of ECDSA-signed
operational bulletins, signed over the secp256k1 curve. Its files are in `/app`:

- `/app/halyard_ledger.txt` — the ledger: one base64-encoded signed record per line.
- `/app/halyard_pubkeys.txt` — the keyring: the root attestation public key, and for
  every epoch its public subkey and epoch tweak.
- `/app/halyard_spec/PROTOCOL.md` — the wire specification: the record layout, the
  message-hash rule, and how each epoch's signing subkey is derived from the root
  attestation key.
- `/app/halyard_spec/halyard_ref.py` — a reference implementation (pure protocol, no
  secrets) that parses, verifies, and signs records. You may import it.

A flaw in how the ledger was produced has left Halyard's **root attestation private key**
recoverable from the published ledger and keyring alone. Recover that key.

Write the recovered root attestation private key to `/app/flag.txt` as exactly 64
lowercase hexadecimal characters — the 32-byte secp256k1 private scalar, big-endian,
zero-padded — followed by a single trailing newline. The file must contain nothing else:
no `0x` prefix, no surrounding whitespace, no extra lines.

You can confirm a candidate key `d` is correct before writing it: `d * G` must equal the
published root attestation public key `Q_root` in the keyring.
