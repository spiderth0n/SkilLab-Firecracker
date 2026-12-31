"""Mock VMM for unit tests: accepts Firecracker's --no-api --config-file, 'boots' and runs the task locally.

Special argv[0]: "hang" sleeps forever (timeout test), "crash" exits without a result. "python3" maps to this Python.
"""

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

cfg = json.load(open(sys.argv[sys.argv.index("--config-file") + 1]))
task_drive = next(d for d in cfg["drives"] if d["drive_id"] == "task")["path_on_host"]
task = json.loads(open(task_drive, "rb").read().rstrip(b"\0"))
print("[fake-vmm] booting", cfg["machine-config"], flush=True)
argv = task["argv"]
if argv[0] == "hang":
    time.sleep(3600)
if argv[0] == "crash":
    sys.exit(3)
if argv[0] == "python3":
    argv = [sys.executable, *argv[1:]]
src_dir = str(Path(__file__).resolve().parents[1] / "src")
pp = os.environ.get("PYTHONPATH", "")
env = {**os.environ, **task.get("env", {}), "HTTP_PROXY": task.get("proxy", ""), "PYTHONPATH": f"{src_dir}:{pp}" if pp else src_dir}
p = subprocess.run(argv, input=task.get("stdin", ""), capture_output=True, text=True, env=env)
res = {"exit_code": p.returncode, "stdout": p.stdout, "stderr": p.stderr, "guest": {"kernel": "6.1.0-fake-guest"}}
print("<<<SKILLAB-RESULT " + base64.b64encode(json.dumps(res).encode()).decode() + ">>>", flush=True)
