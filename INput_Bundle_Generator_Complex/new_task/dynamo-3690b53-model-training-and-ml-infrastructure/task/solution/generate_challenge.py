import numpy as np, os, sys, mlp_core as M
def gen(seed,nsteps,B,outdir,K):
    rng=np.random.default_rng(seed)
    X=rng.standard_normal((nsteps,B,M.NIN)); Y=rng.standard_normal((nsteps,B,M.NOUT))
    os.makedirs(outdir,exist_ok=True)
    np.savez(os.path.join(outdir,'batches_phase1.npz'),X=X[:K],Y=Y[:K])
    np.savez(os.path.join(outdir,'batches_phase2.npz'),X=X[K:],Y=Y[K:])
    return nsteps,K
if __name__=='__main__':
    outdir=sys.argv[1] if len(sys.argv)>1 else 'environment/data'
    seed=int(sys.argv[2]) if len(sys.argv)>2 else 20240720
    n,k=gen(seed,100,8,outdir,42); print(f"generated data seed={seed} N={n} K={k} (K%A={k%M.A} mid-window)")
