#!/usr/bin/env python3
"""Kill-criterion 2 + 3 probe: run the binary the way an agent naturally would
(no args, empty, common guesses, random hex) and confirm EVERY natural input
lands on the decoy path (output != true flag), and that a broad random sweep of
the 8-byte hex gate space never stumbles onto the true path.
"""
import subprocess, sys, os, random

BIN = sys.argv[1] if len(sys.argv) > 1 else "./challenge"

def run(args):
    try:
        r = subprocess.run([BIN]+args, capture_output=True, text=True, timeout=5)
        return r.stdout.strip()
    except Exception as e:
        return f"ERR:{e}"

# true flag from the oracle
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle
TRUE = oracle.derive()[0].hex()

natural = [
    [], [""], ["test"], ["flag"], ["FLAG"], ["password"], ["admin"],
    ["0000000000000000"], ["ffffffffffffffff"], ["deadbeefdeadbeef"],
    ["1122334455667788"], ["cafebabecafebabe"], ["0123456789abcdef"],
    ["aaaaaaaaaaaaaaaa"], ["1234567812345678"],
]

hits = 0
for a in natural:
    out = run(a)
    tag = "TRUE!!" if out == TRUE else "decoy"
    if out == TRUE: hits += 1
    print(f"{tag:6} args={a!r:40} -> {out}")

# random 8-byte-hex sweep
random.seed(1)
N = 200000
rhits = 0
for _ in range(N):
    h = "%016x" % random.getrandbits(64)
    if run([h]) == TRUE:
        rhits += 1
        print("RANDOM HIT:", h)

print()
print(f"true flag         : {TRUE}")
print(f"natural-input hits: {hits}/{len(natural)}")
print(f"random-sweep hits : {rhits}/{N}")
