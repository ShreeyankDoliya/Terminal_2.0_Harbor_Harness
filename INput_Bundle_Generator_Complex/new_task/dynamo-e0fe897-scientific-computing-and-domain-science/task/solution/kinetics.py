import numpy as np
A0 = 1.0   # known initial amount of species A; B(0)=C(0)=0
def _guard(k1, k2):
    if abs(k2 - k1) < 1e-8: k2 = k1 + 1e-8
    return k1, k2
def B(t, k1, k2):
    k1, k2 = _guard(k1, k2); t = np.asarray(t, float)
    return A0 * k1 / (k2 - k1) * (np.exp(-k1 * t) - np.exp(-k2 * t))
def C(t, k1, k2):
    k1, k2 = _guard(k1, k2); t = np.asarray(t, float)
    return A0 * (1 + (k1 * np.exp(-k2 * t) - k2 * np.exp(-k1 * t)) / (k2 - k1))
