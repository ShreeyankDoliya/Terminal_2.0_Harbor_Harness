import numpy as np, os, sys, json
from scipy.optimize import least_squares
import kinetics as K
def load(md):
    b = np.loadtxt(os.path.join(md, 'B_early.csv'), delimiter=',', skiprows=1)
    c = np.atleast_2d(np.loadtxt(os.path.join(md, 'C_late.csv'), delimiter=',', skiprows=1))
    return b[:, 0], b[:, 1], c[:, 0], c[:, 1]
def main(md, outp):
    tB, Bo, tC, Co = load(md)
    sB = 0.03 * Bo.max(); sC = 0.01 * K.A0
    def res(th):
        k1, k2 = np.exp(th)
        return np.concatenate([(K.B(tB, k1, k2) - Bo) / sB, (K.C(tC, k1, k2) - Co) / sC])
    r = least_squares(res, np.log([1.0, 0.8]), method='lm', max_nfev=10000)
    k1, k2 = np.exp(r.x)
    json.dump({"k1": float(k1), "k2": float(k2)}, open(outp, 'w'))
    print(f"recovered k1={k1:.4f} k2={k2:.4f}")
if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '/app/measurements',
         sys.argv[2] if len(sys.argv) > 2 else '/app/output.json')
