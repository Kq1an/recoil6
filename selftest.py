"""Run every offline check (no game needed): python selftest.py"""
import subprocess, sys
from pathlib import Path
root = Path(__file__).parent
ok = True
for t in ("tests/test_recoil_synth.py", "tests/test_vision.py", "tests/test_pico.py", "tests/test_ammo.py"):
    print("=" * 10, t)
    ok &= subprocess.run([sys.executable, "-X", "utf8", str(root / t)], cwd=root).returncode == 0
import plan
ops, w = plan.load()
probs = plan.coverage_problems(ops, w)
print("=" * 10, "checklist coverage:", "OK" if not probs else probs)
ok &= not probs
print("\nALL OFFLINE CHECKS PASSED" if ok else "\nSOME CHECKS FAILED")
sys.exit(0 if ok else 1)
