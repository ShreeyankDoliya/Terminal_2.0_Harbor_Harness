import numpy as np, os, sys
import kinetics as K
K1_TRUE, K2_TRUE = 2.0, 0.5          # hidden ground-truth rate constants
RELB, RELC, SEED = 0.03, 0.01, 20240720
def main(outdir, testsdir):
    rng = np.random.default_rng(SEED)
    tB = np.linspace(0.01, 0.12, 30)               # dense B on the early rise (sloppy in k2)
    Bt = K.B(tB, K1_TRUE, K2_TRUE); sB = RELB * Bt.max()
    Bo = Bt + sB * rng.standard_normal(len(tB))
    tC = np.array([2.0, 2.75, 3.5])                # sparse late C (constrains the slow rate k2)
    Ct = K.C(tC, K1_TRUE, K2_TRUE); sC = RELC * K.A0
    Co = Ct + sC * rng.standard_normal(len(tC))
    md = os.path.join(outdir, 'measurements'); os.makedirs(md, exist_ok=True)
    np.savetxt(os.path.join(md, 'B_early.csv'), np.c_[tB, Bo], delimiter=',', header='t,B', comments='')
    np.savetxt(os.path.join(md, 'C_late.csv'),  np.c_[tC, Co], delimiter=',', header='t,C', comments='')
    os.makedirs(testsdir, exist_ok=True)
    with open(os.path.join(testsdir, 'expected_k.txt'), 'w') as f:
        f.write(f"{K1_TRUE} {K2_TRUE}\n")
    print(f"gen B_early={len(tB)} C_late={len(tC)} maxB={Bt.max():.3f}")
if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'environment/data',
         sys.argv[2] if len(sys.argv) > 2 else 'tests')
