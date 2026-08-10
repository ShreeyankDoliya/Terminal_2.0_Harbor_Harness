import random, json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gslib import P, peval
SEED=0x4F5350524559  # "OSPREY"
N=480; K=40; E=278; KEYSYMS=16
outdir=sys.argv[1] if len(sys.argv)>1 else "data"
rng=random.Random(SEED)
xs=list(range(1,N+1))
key_syms=[rng.randrange(65536) for _ in range(KEYSYMS)]      # 16-bit each -> 256-bit key
pad_syms=[rng.randrange(P) for _ in range(K-KEYSYMS)]        # provisioning pad
msg=key_syms+pad_syms                                        # degree K-1 poly
cw=[peval(msg,x) for x in xs]
epos=set(rng.sample(range(N),E)); ys=cw[:]
for i in sorted(epos):
    b=rng.randrange(P)
    while b==cw[i]: b=rng.randrange(P)
    ys[i]=b
os.makedirs(outdir,exist_ok=True)
params={"field_prime":P,"message_symbols":K,"key_symbols":KEYSYMS,"symbol_bits":16,
        "codeword_length":N,
        "note":"Codeword symbol i is f(x_i) for the secret degree-(message_symbols-1) polynomial f over GF(field_prime); the key is the first key_symbols coefficients, each a 16-bit big-endian value, concatenated as the 256-bit master key."}
with open(os.path.join(outdir,"params.json"),"w") as fh: json.dump(params,fh,indent=2)
with open(os.path.join(outdir,"dump.json"),"w") as fh:
    json.dump({"points":[{"x":x,"y":y} for x,y in zip(xs,ys)]},fh)
key_bytes=b"".join(s.to_bytes(2,"big") for s in key_syms)
flag=key_bytes.hex()
with open(os.path.join(os.path.dirname(outdir) or ".","expected_flag.txt"),"w") as fh: fh.write(flag+"\n")
print(f"[gen] N={N} K={K} E={E} unique_radius={(N-K)//2} t={N-E}")
print(f"[gen] flag={flag}")
