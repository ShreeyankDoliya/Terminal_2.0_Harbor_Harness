import numpy as np
from scipy.optimize import least_squares
np.random.seed(0)
A0=1.0; K1,K2=2.0,0.5
T_short=0.12; M=30; T_long=3.0; relB=0.03; relC=0.01; tau=0.05

def _g(k1,k2):
    if abs(k2-k1)<1e-8: k2=k1+1e-8
    return k1,k2
def B(t,k1,k2):
    k1,k2=_g(k1,k2); return A0*k1/(k2-k1)*(np.exp(-k1*t)-np.exp(-k2*t))
def C(t,k1,k2):
    k1,k2=_g(k1,k2); return A0*(1+(k1*np.exp(-k2*t)-k2*np.exp(-k1*t))/(k2-k1))

t=np.linspace(0.01,T_short,M)
Bt=B(t,K1,K2); sigmaB=relB*Bt.max(); Bobs=Bt+sigmaB*np.random.randn(M)
Cl=C(T_long,K1,K2); sigmaC=relC*A0; Cobs=Cl+sigmaC*np.random.randn()
print(f"truth k1={K1} k2={K2} | maxB={Bt.max():.3f} C(T_long)={Cl:.4f}")

def resB(th):
    k1,k2=np.exp(th); return (B(t,k1,k2)-Bobs)/sigmaB
def resJ(th):
    k1,k2=np.exp(th); return np.concatenate([(B(t,k1,k2)-Bobs)/sigmaB,[(C(T_long,k1,k2)-Cobs)/sigmaC]])
def fit(res,th0):
    try:
        r=least_squares(res,th0,method='lm',max_nfev=5000); return np.exp(r.x)
    except Exception: return np.exp(th0)
def perr(k): return max(abs(k[0]-K1)/K1, abs(k[1]-K2)/K2)
def rmsB(k): return np.sqrt(np.mean(((B(t,*k)-Bobs)/sigmaB)**2))

k0=fit(resB,np.log([1.0,1.2])); print(f"PRE-SANITY B-only from (1,1.2): k=({k0[0]:.3f},{k0[1]:.3f}) perr={perr(k0)*100:.1f}% rmsB={rmsB(k0):.2f}")
kr=fit(resB,np.log([1.0,1.0000001])); print(f"REFLEXIVE B-only from ~(1,1): k=({kr[0]:.3f},{kr[1]:.3f}) perr={perr(kr)*100:.1f}% rmsB={rmsB(kr):.2f}  (agent submits this)")
eps=1e-6; th=np.log([K1,K2]); J=np.zeros((M,2))
for j in range(2):
    thp=th.copy(); thp[j]+=eps; J[:,j]=(resB(thp)-resB(th))/eps
sv=np.linalg.svd(J,compute_uv=False); print(f"B-only Jacobian sv={sv} ratio={sv.min()/sv.max():.2e} (sloppy if <<1)")

inits=np.exp(np.random.uniform(np.log(0.1),np.log(6.0),size=(20,2)))
k1s=np.array([fit(resB,np.log(ini)) for ini in inits])
res_ok=sum(rmsB(k)<1.2 for k in k1s); wrong=sum(perr(k)>0.20 for k in k1s)
bonly_err=np.array([perr(k) for k in k1s])
print(f"SPIKE-1 (B-only,20): residual<=1.2x {res_ok}/20 | perr>20% {wrong}/20 | median perr {np.median(bonly_err)*100:.1f}%")
print(f"  k1 range [{k1s[:,0].min():.2f},{k1s[:,0].max():.2f}] k2 range [{k1s[:,1].min():.2f},{k1s[:,1].max():.2f}] | k1*k2 [{(k1s[:,0]*k1s[:,1]).min():.3f},{(k1s[:,0]*k1s[:,1]).max():.3f}]")
k2s=np.array([fit(resJ,np.log(ini)) for ini in inits])
jerr=np.array([perr(k) for k in k2s])
print(f"SPIKE-2 (joint,20): max perr {jerr.max()*100:.2f}% | median {np.median(jerr)*100:.2f}%")
print(f"SPIKE-3 sep @tau={tau}: B-only OUTSIDE {np.mean(bonly_err>tau)*100:.0f}% | joint INSIDE {np.mean(jerr<tau)*100:.0f}%")
print("GO if pre-sanity perr>20%, sloppy ratio<<1, SPIKE1 res>=90%&wrong>=70%, SPIKE2 max<2%, SPIKE3 ~100%/~100%")
