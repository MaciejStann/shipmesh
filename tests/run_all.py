"""Run every ShipMesh test headless on the bpy module (Blender as a Python module).

    pip install bpy==5.0.1      # or bpy==4.2.0; both need Python 3.11
    python tests/run_all.py
"""
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
failed = []
for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
    name = os.path.basename(path)
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    # Judge by the test's own verdict: the bpy 4.2 module can crash on interpreter
    # shutdown (segfault, exit code -11 / 139) after every check has already passed.
    passed = "RESULT: ALL PASSED" in out
    note = f"  (bpy exit code {proc.returncode} on shutdown)" if passed and proc.returncode else ""
    print(("PASS  " if passed else "FAIL  ") + name + note)
    if not passed:
        failed.append(name)
        print("\n".join("      " + line for line in out.splitlines()
                        if "FAIL" in line or "Error" in line or "RESULT" in line))

print(f"\n{len(failed)} failed" if failed else "\nAll test files passed")
sys.exit(1 if failed else 0)
