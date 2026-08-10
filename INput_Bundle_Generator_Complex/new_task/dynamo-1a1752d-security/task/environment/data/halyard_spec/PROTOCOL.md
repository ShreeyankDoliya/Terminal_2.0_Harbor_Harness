# Halyard signal relay — `halyard-sig-v2` wire specification

The Halyard relay maintains an append-only **ledger** of signed operational bulletins.
Each bulletin ("record") is individually signed with ECDSA over **secp256k1**. This
document specifies the record format, the message-hash rule, and the epoch keyring so
that any party can independently parse and verify the ledger against the published keys.

A reference implementation of everything below ships alongside this file as
`halyard_ref.py` (pure protocol — no private material).

## Files

- `halyard_ledger.txt` — the ledger: one base64-encoded record per line.
- `halyard_pubkeys.txt` — the keyring (see *Epochs & keyring*).
- `halyard_ref.py` — reference parser / verifier / signer.

## Record wire format

Each ledger line is `base64(standard)` of the following big-endian binary layout:

| field     | size (bytes) | meaning                                        |
|-----------|--------------|------------------------------------------------|
| `magic`   | 4            | ASCII `HALY`                                    |
| `version` | 1            | `0x02` for halyard-sig-v2                        |
| `epoch`   | 2            | epoch number the record was signed under        |
| `seq`     | 4            | monotonic record sequence number                |
| `plen`    | 2            | payload length in bytes                          |
| `payload` | `plen`       | ASCII bulletin text                              |
| `sig`     | 64           | the ECDSA signature, encoded **`s ‖ r`**         |

The signature block is the 32-byte big-endian scalar **`s` first, then** the 32-byte
big-endian scalar **`r`** (this is not the usual `r ‖ s` order — mind the layout).

The `r` scalar is stored XOR-masked with `SHA256(b"halyard-r-mask" || epoch_be16)`, so recover the true `r` by XORing that same 32-byte mask back before verifying or otherwise using it.

## Message hash

A record's signed digest is

```
z = SHA256( DOMAIN || epoch_be16 || seq_be32 || payload )  mod n
DOMAIN = b"halyard-sig-v2\x00"      # 15 bytes
```

where `n` is the secp256k1 group order and `epoch_be16` / `seq_be32` are the record's
`epoch` and `seq` fields as unsigned big-endian integers. Signatures are standard ECDSA:
`s = k^{-1}(z + r·d) mod n`, `r = (k·G).x mod n`.

## Epochs & keyring

The relay rotates a **signing subkey per epoch** derived from a single long-lived **root
attestation key** `d_root`. For epoch `e` the subkey is

```
t_e     = SHA256( b"halyard-epoch-v2" || epoch_be16 )  mod n      # the "epoch tweak"
d_e     = ( d_root + t_e )  mod n
Q_e     = d_e · G   =   Q_root + t_e · G
```

`halyard_pubkeys.txt` publishes, one per line (`#` lines are comments):

```
root   <Qx_hex64> <Qy_hex64>
epoch0 <Qx_hex64> <Qy_hex64> <t0_hex64>
epoch1 <Qx_hex64> <Qy_hex64> <t1_hex64>
...
```

i.e. the root attestation public key `Q_root`, and for every epoch its public subkey
`Q_e` together with the epoch tweak `t_e`. The root **private** key is never published.

## Verifying a record

1. base64-decode the line and split the fields per *Record wire format* (remember `s ‖ r`).
2. compute `z` per *Message hash*.
3. look up `Q_e` for the record's `epoch` in the keyring.
4. check the ECDSA relation for `(r, s, z, Q_e)`.

`halyard_ref.verify(epoch, seq, payload, r, s, Q_e)` performs exactly these steps.
