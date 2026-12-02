"""Снять сценарий на отдельном локальном учебном банке. Занятый порт не переиспользуется."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
base = int(sys.argv[1]) if len(sys.argv) > 1 else 8570
for port in range(base, base + 6):
    with socket.socket() as test:
        test.bind(("127.0.0.1", port))
env = dict(os.environ, HW_PORT_BASE=str(base), HW_TZ_DATA_DIR="work/tz/data-v2",
           HW_TZ_CLOUD_MODEL="0", HW_STAFF_NO_PASSWORD="1", AGENT_LLM_PROVIDER="stub")
with subprocess.Popen([sys.executable, "-u", "scripts/dev.py", "--stub", "--dev", "--no-browser"],
                      cwd=ROOT, env=env, start_new_session=True, stdout=subprocess.DEVNULL) as stand:
    try:
        for attempt in range(90):
            if stand.poll() is not None:
                raise RuntimeError("Учебный банк остановился при запуске")
            try:
                for port, route in [(base+1, "/health"), (base+4, "/health"), (base+5, "/tz")]:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{route}", timeout=2):
                        pass
                break
            except OSError:
                time.sleep(1)
        else:
            raise TimeoutError("Учебный банк не ответил")
        subprocess.run(["node", "media/src/capture.mjs", str(base+5)], cwd=ROOT, check=True, env=env)
    finally:
        os.killpg(stand.pid, signal.SIGTERM)
