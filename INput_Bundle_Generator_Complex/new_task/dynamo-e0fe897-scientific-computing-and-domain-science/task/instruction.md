The folder `/app/measurements/` contains experimental observations of a first-order chemical reaction system in which species A converts to B at rate constant `k1`, and B converts to C at rate constant `k2`:

```
dA/dt = -k1*A
dB/dt =  k1*A - k2*B
dC/dt =  k2*B
```

The initial amounts are `A(0)=1`, `B(0)=0`, `C(0)=0` (amounts in arbitrary units; time in the same units as the rate constants). Every file in `/app/measurements/` is a set of noisy measurements from this same experiment; each is a CSV with a time column and a column giving the measured amount of one species at those times.

Recover the two rate constants. Write your answer to `/app/output.json` as:

```
{"k1": <float>, "k2": <float>}
```
