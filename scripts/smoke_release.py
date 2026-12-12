"""Check that the built dashboard and API work through the loopback server."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PORT = 18765


def get(path):
    connection = HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        assert response.status == 200, (path, response.status)
        return response.read()
    finally:
        connection.close()


def main():
    token = uuid4().hex
    stop = ROOT / "runtime" / f"stop-{token}"
    env = dict(os.environ, POWER_GRID_PORT=str(PORT))
    with subprocess.Popen([sys.executable, "-m", "server.run", "--token", token], cwd=ROOT, env=env) as proc:
        try:
            deadline = time.monotonic() + 15
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    if json.loads(get("/api/health")) == {"status": "ok"}:
                        break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError("The loopback service did not start.")
            assert b"<title>Power Grid Security" in get("/")
            assert json.loads(get("/api/rules?page_size=1"))["total"] == 100
            sample = get("/api/sample/packets").decode("utf-8-sig")
            assert sample.startswith("packet_id,timestamp,src_ip")
            assert sample.count("\n") >= 2_001
        finally:
            if proc.poll() is None:
                stop.touch()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
                    raise RuntimeError("The loopback service did not stop gracefully.") from None
                finally:
                    stop.unlink(missing_ok=True)
        assert proc.returncode == 0
    print("Built dashboard, sample CSV, policy API and graceful shutdown verified.")


if __name__ == "__main__":
    main()
