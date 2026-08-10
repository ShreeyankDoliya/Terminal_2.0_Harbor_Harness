import json, os
TAU = 0.05
OUT = '/app/output.json'

def _expected():
    with open('/tests/expected_k.txt') as f:
        a, b = f.read().split()
    return float(a), float(b)

def _out():
    with open(OUT) as f:
        return json.load(f)

def test_output_exists():
    """The agent wrote /app/output.json containing recovered k1 and k2."""
    assert os.path.exists(OUT), "no /app/output.json was produced"
    d = _out()
    assert 'k1' in d and 'k2' in d, "output.json must contain keys 'k1' and 'k2'"

def test_k1_recovered():
    """Recovered k1 is within 5% relative error of the true rate constant."""
    d = _out(); e1, _ = _expected()
    assert abs(float(d['k1']) - e1) / e1 < TAU, f"k1={d['k1']} vs true {e1} (>{TAU*100:.0f}%)"

def test_k2_recovered():
    """Recovered k2 is within 5% relative error of the true rate constant (the identifiability crux)."""
    d = _out(); _, e2 = _expected()
    assert abs(float(d['k2']) - e2) / e2 < TAU, f"k2={d['k2']} vs true {e2} (>{TAU*100:.0f}%)"
