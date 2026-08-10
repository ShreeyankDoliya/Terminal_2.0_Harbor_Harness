import os, sys, subprocess, hashlib, shutil
import numpy as np
sys.path.insert(0, '/tests')
import reference as R

VERIFY_SEED = 77777777
N, K, B = 100, 42, 8
VTMP = '/tmp/vfull'           # trusted: both phases, used ONLY to compute the reference
VDIR_SAVE = '/tmp/vsave'      # the agent's --mode save sees ONLY the first part
VDIR_RESUME = '/tmp/vresume'  # the agent's --mode resume sees ONLY the remaining part
CKPT = '/tmp/vck.pkl'
FINAL = '/app/final.npy'
EXPECTED_LEN = 16*32 + 32 + 32*8 + 8  # 808

def _run_two_phase():
    res = {'ok': False, 'err': '', 'ref': None}
    try:
        for d in (VTMP, VDIR_SAVE, VDIR_RESUME):
            shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
        R.gen(VERIFY_SEED, N, B, VTMP, K)          # fresh data, seed != sample => no hardcoding
        res['ref'] = R.full_run_hash(VTMP)         # trusted uninterrupted reference
        # Split the data so no single stage can see the whole run:
        shutil.copy(os.path.join(VTMP, 'batches_phase1.npz'), os.path.join(VDIR_SAVE, 'batches_phase1.npz'))
        shutil.copy(os.path.join(VTMP, 'batches_phase2.npz'), os.path.join(VDIR_RESUME, 'batches_phase2.npz'))
        if os.path.exists(FINAL):
            os.remove(FINAL)
        subprocess.run(['python3', '/app/train.py', '--mode', 'save',
                        '--data', VDIR_SAVE, '--ckpt', CKPT],
                       check=True, capture_output=True, timeout=240)
        subprocess.run(['python3', '/app/train.py', '--mode', 'resume',
                        '--data', VDIR_RESUME, '--ckpt', CKPT, '--out', FINAL],
                       check=True, capture_output=True, timeout=240)
        res['ok'] = True
    except subprocess.CalledProcessError as e:
        res['err'] = 'subprocess failed: ' + (e.stderr or b'').decode('utf-8', 'replace')[-2000:]
    except Exception as e:
        res['err'] = repr(e)
    return res

_R = _run_two_phase()

def test_agent_run_completes():
    """The agent's train.py runs the two-phase save+resume without error and writes /app/final.npy."""
    assert _R['ok'], f"two-phase run failed: {_R['err']}"
    assert os.path.exists(FINAL), "no /app/final.npy was produced by --mode resume"

def test_final_shape():
    """The produced final-weights vector is a 1-D float64 array of the expected length."""
    assert _R['ok'], f"two-phase run failed: {_R['err']}"
    w = np.load(FINAL)
    assert w.shape == (EXPECTED_LEN,), f"final.npy shape {w.shape} != ({EXPECTED_LEN},)"

def test_bitexact_resume():
    """Resuming from the checkpoint reproduces an uninterrupted run bit-for-bit (exact weights)."""
    assert _R['ok'], f"two-phase run failed: {_R['err']}"
    w = np.load(FINAL)
    h = hashlib.sha256(w.tobytes()).hexdigest()
    assert h == _R['ref'], f"resume not bit-exact: got {h[:16]} expected {_R['ref'][:16]}"
