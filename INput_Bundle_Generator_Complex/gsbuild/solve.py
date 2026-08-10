import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gslib import choose_params, sudan_interpolate, yroots, agreement
appdir=sys.argv[1] if len(sys.argv)>1 else "data"
params=json.load(open(os.path.join(appdir,"params.json")))
dump=json.load(open(os.path.join(appdir,"dump.json")))
K=params["message_symbols"]; KEYSYMS=params["key_symbols"]
points=[(pt["x"],pt["y"]) for pt in dump["points"]]
n=len(points)
D,L=choose_params(n,K)
Q=sudan_interpolate(points,K,D,L)
cands=yroots(Q,K)
best=max(cands,key=lambda f: agreement(f,points))
coeffs=(best+[0]*K)[:KEYSYMS]
key_bytes=b"".join(int(c).to_bytes(2,"big") for c in coeffs)
flag=key_bytes.hex()
outdir=os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(appdir,"flag.txt"),"w") as fh: fh.write(flag+"\n")
print(f"[solve] D={D} L={L} candidates={len(cands)} best_agree={agreement(best,points)} n={n}")
print(f"[solve] flag={flag}")
