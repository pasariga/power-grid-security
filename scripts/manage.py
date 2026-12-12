"""项目的一键运行入口，始终以项目根目录为工作目录。"""
import argparse
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
RUNTIME = ROOT / "runtime"
STATE = RUNTIME / "server-state.json"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PORT = int(os.environ.get("POWER_GRID_PORT", "8765"))
URL = f"http://127.0.0.1:{PORT}/"


def fingerprint(files):
    hasher = hashlib.sha256()
    for path in sorted(files, key=lambda file: file.relative_to(ROOT).as_posix()):
        hasher.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        hasher.update(path.read_bytes())
    return hasher.hexdigest()


def current(marker, value):
    return marker.is_file() and marker.read_text(encoding="utf-8") == value


def setup_python(develop=False):
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True, cwd=ROOT)
    package = "requirements-dev.txt" if develop else "requirements.txt"
    sources = [ROOT / "requirements.txt"]
    if develop:
        sources.append(ROOT / package)
    stamp = VENV / f".installed-{package}"
    value = fingerprint(sources)
    if not current(stamp, value):
        subprocess.run([str(PYTHON), "-m", "pip", "install", "-r", package], check=True, cwd=ROOT)
        stamp.write_text(value, encoding="utf-8")


def setup_frontend():
    dependencies = [WEB / "package.json", WEB / "package-lock.json"]
    sources = dependencies + [WEB / "vite.config.js", WEB / "index.html"]
    sources += [file for file in (WEB / "src").rglob("*") if file.is_file()]
    if (WEB / "public").is_dir():
        sources += [file for file in (WEB / "public").rglob("*") if file.is_file()]
    built = WEB / "dist" / ".source-hash"
    version = fingerprint(sources)
    if (WEB / "dist" / "index.html").is_file() and current(built, version):
        return
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if npm is None:
        raise RuntimeError("找不到 npm。首次构建或修改前端时需要 Node.js 22 或更高版本。")
    modules = WEB / "node_modules" / ".project-lock-hash"
    module_version = fingerprint(dependencies)
    if not current(modules, module_version):
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], check=True, cwd=WEB)
        modules.write_text(module_version, encoding="utf-8")
    subprocess.run([npm, "run", "build"], check=True, cwd=WEB)
    built.write_text(version, encoding="utf-8")


def probe():
    connection = HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        return response.status == 200 and json.loads(response.read()) == {"status": "ok"}
    except (OSError, ValueError):
        return False
    finally:
        connection.close()


def state_token():
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    token = data.get("token")
    return token if isinstance(token, str) and re.fullmatch(r"[a-f0-9]{32}", token) else None


def open_platform(no_browser):
    print(f"平台地址  {URL}", flush=True)
    if not no_browser:
        webbrowser.open(URL)


def start(args):
    if state_token() and probe():
        open_platform(args.no_browser)
        return
    setup_python()
    setup_frontend()
    RUNTIME.mkdir(exist_ok=True)
    token = uuid4().hex
    log = RUNTIME / "server.log"
    with log.open("ab") as handle:
        proc = subprocess.Popen([str(PYTHON), "-m", "server.run", "--token", token], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    deadline = monotonic() + 25
    while monotonic() < deadline:
        if state_token() == token and probe():
            open_platform(args.no_browser)
            return
        if proc.poll() is not None:
            break
        sleep(.2)
    raise RuntimeError(f"平台未就绪，请查看 {log}。端口必须由本服务独占。")


def stop(_):
    token = state_token()
    if not token or not probe():
        print("本项目服务当前未运行。")
        return
    (RUNTIME / f"stop-{token}").touch()
    deadline = monotonic() + 45
    while monotonic() < deadline:
        if state_token() != token:
            print("平台已停止。")
            return
        sleep(.2)
    raise RuntimeError("仍在等待批任务完成和服务退出，停止请求已提交。")


def run_dataset(args):
    cmd = [sys.executable, "-m", "server.dataset", "--count", str(args.count),
           "--rules", str(args.rules), "--seed", str(args.seed), "--output", args.output]
    return subprocess.run(cmd, cwd=ROOT).returncode


def logged(command, filename):
    destination = ROOT / "results" / filename
    destination.parent.mkdir(exist_ok=True)
    environment = dict(os.environ, PYTHONIOENCODING="utf-8")
    with destination.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", env=environment)
        with proc.stdout as output:
            for line in output:
                print(line, end="", flush=True)
                log.write(line)
                log.flush()
        return proc.wait()


def test(_):
    setup_python(develop=True)
    return logged([str(PYTHON), "-m", "pytest", "-v", "--color=no",
                   "--junitxml", "results/pytest-junit.xml"], "pytest-output.txt")


def benchmark(args):
    setup_python()
    return logged([str(PYTHON), "-m", "server.benchmark", "--repeats", str(args.repeats),
                   "--seed", str(args.seed)], "benchmark-output.txt")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("start").add_argument("--no-browser", action="store_true")
    sub.add_parser("stop")
    sub.add_parser("test")
    dataset = sub.add_parser("dataset")
    dataset.add_argument("--count", type=int, default=100_000)
    dataset.add_argument("--rules", type=int, default=100)
    dataset.add_argument("--seed", type=int, default=20261212)
    dataset.add_argument("--output", default="data")
    performance = sub.add_parser("benchmark")
    performance.add_argument("--repeats", type=int, default=3)
    performance.add_argument("--seed", type=int, default=20261212)
    args = parser.parse_args()
    try:
        actions = {"start": start, "stop": stop, "test": test,
                   "dataset": run_dataset, "benchmark": benchmark}
        return actions[args.action](args) or 0
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
