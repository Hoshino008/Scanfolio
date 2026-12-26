"""Run using any supported interpreter, e.g. py -3.11 -I -X utf8 tests/windows.py."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

base = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="sf-regression-") as tmp:
    env = dict(os.environ, SCANFOLIO_HOME=tmp)
    python = Path(tmp) / "venv/Scripts/python.exe"

    def run(*cmd):
        print("\n>", *cmd, flush=True)
        subprocess.run(cmd, cwd=base, env=env, check=True, stdin=subprocess.DEVNULL)

    run(sys.executable, "-I", "-X", "utf8", "setup.py", "--engine-only", "--sample")
    run(str(python), "-I", "-c", "import sys; assert sys.version_info[:2] == "
        + repr(sys.version_info[:2]))
    run(str(base / "Manage-Windows.cmd"), "--doctor")
    if shutil.which("node"):
        run("node", "tests/bundle.mjs")
    else:
        print("SKIP Node bridge test (Node.js unavailable)")
    for script in ["demo.py", "recovery.py", "v21.py", "test_v22.py", "regressions.py"]:
        run(str(python), "-I", "-B", "-X", "utf8", "tests/" + script)
print("PASS Windows isolated regression")
