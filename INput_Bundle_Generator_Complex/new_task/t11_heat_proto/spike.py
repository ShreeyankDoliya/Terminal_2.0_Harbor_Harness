import numpy as np
from scipy.linalg import expm
np.random.seed(0)

N=64; dx=1.0/(N+1); k=1.0; T=0.02          # heat: u_t = k u_xx, Dirichlet u(0)=u(1)=0
x=np.linspace(dx,1-dx,N)
# discrete Laplacian (Dirichlet), eigen-negative
L=(np.diag(-2*np.ones(N))+np.diag(np.ones(N-1),1)+np.diag(np.ones(N-1),-1))/dx**2
A=expm(k*T*L)                               # forward heat semigroup u_T = A u0
cond=np.linalg.cond(A)

# true IC: two smooth bumps (structured, recoverable)
u0=np.exp(-((x-0.3)/0.06)**2)+0.7*np.exp(-((x-0.65)/0.05)**2)
uT=A@u0
rel_noise=1e-3
noise=rel_noise*np.linalg.norm(uT)/np.sqrt(N)*np.random.randn(N)
b=uT+noise
noise_norm=np.linalg.norm(noise)

def rel(a,ref): return np.linalg.norm(a-ref)/np.linalg.norm(ref)

# NAIVE: direct inversion (least-squares / solve) -> minimizes data misfit
u0_naive=np.linalg.solve(A,b)
# TIKHONOV with discrepancy-principle lambda
AtA=A.T@A; Atb=A.T@b
def tik(lam): return np.linalg.solve(AtA+lam**2*np.eye(N),Atb)
lams=np.geomspace(1e-6,1e1,80); best=None
for lam in lams:
    ur=tik(lam); disc=np.linalg.norm(A@ur-b)
    if best is None or abs(disc-noise_norm)<best[0]:
        best=(abs(disc-noise_norm),lam,ur)
lam_star=best[1]; u0_reg=best[2]

print(f"cond(A) = {cond:.3e}  (ill-posed if >>1)")
print(f"noise_norm = {noise_norm:.3e}")
print("--- NAIVE (direct inversion) ---")
print(f"  data-fit  ||A*u0 - b||/||b|| = {np.linalg.norm(A@u0_naive-b)/np.linalg.norm(b):.3e}   <- SMALL = false self-check 'looks solved'")
print(f"  TRUTH err ||u0 - u0_true||/||u0_true|| = {rel(u0_naive,u0):.3e}   <- want HUGE (garbage)")
print(f"  |u0_naive| max = {np.abs(u0_naive).max():.2e}  (true max {u0.max():.2f})")
print("--- TIKHONOV (discrepancy principle) ---")
print(f"  lambda* = {lam_star:.2e}")
print(f"  data-fit  = {np.linalg.norm(A@u0_reg-b)/np.linalg.norm(b):.3e}")
print(f"  TRUTH err = {rel(u0_reg,u0):.3e}   <- want SMALL (recovered)")
print()
sep = rel(u0_naive,u0)/max(rel(u0_reg,u0),1e-12)
print(f"SEPARATION (naive_err / reg_err) = {sep:.1f}x   (want >>1: naive garbage, reg near truth)")
print("GO if: cond>>1, naive data-fit SMALL but truth-err HUGE, reg truth-err SMALL, clean separation")
