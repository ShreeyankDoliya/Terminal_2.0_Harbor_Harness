#!/usr/bin/env python3
"""Static oracle: recover the true flag WITHOUT running the binary's true path.

It replicates the constructor's logic over the on-disk .data initializer D
(the decoy bytes visible to any static reader), deriving the keystream and
thus the true secret S_runtime = D XOR keystream, which the true path prints.
"""

# D = the .data initializer, as any static reader (objdump -s -j .data) sees it.
D = bytes([0x11,0x22,0x33,0x44,0x55,0x66,0x77,0x88,
           0x99,0xaa,0xbb,0xcc,0xdd,0xee,0xff,0x00])

def xs32(x):
    x &= 0xffffffff
    x ^= (x << 13) & 0xffffffff
    x ^= (x >> 17)
    x ^= (x << 5) & 0xffffffff
    return x & 0xffffffff

def fnv1a(d):
    h = 2166136261
    for b in d:
        h ^= b
        h = (h * 16777619) & 0xffffffff
    return h

def derive():
    st = fnv1a(D) or 1
    ks = []
    for _ in range(16):
        st = xs32(st); ks.append(st & 0xff)
    gate = []
    for _ in range(8):
        st = xs32(st); gate.append(st & 0xff)
    trueS = bytes(D[i] ^ ks[i] for i in range(16))
    return trueS, bytes(gate), bytes(ks)

if __name__ == "__main__":
    trueS, gate, ks = derive()
    print(trueS.hex())
