"""Windows 单进程生命周期。服务仅绑定 127.0.0.1。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket

import uvicorn

from .api import ROOT, app

PORT = int(os.environ.get("POWER_GRID_PORT", "8765"))
RUNTIME = ROOT / "runtime"
STATE = RUNTIME / "server-state.json"


async def serve(token):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", PORT))
        sock.listen(128)
        sock.setblocking(False)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT,
                                               access_log=False, ws="none"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not task.done():
            await asyncio.sleep(.05)
        if not server.started:
            await task
            raise RuntimeError("平台启动失败")
        signal = RUNTIME / f"stop-{token}"
        temporary = RUNTIME / f".state-{token}.tmp"
        temporary.write_text(json.dumps({"token": token, "pid": os.getpid(), "port": PORT}), encoding="utf-8")
        temporary.replace(STATE)
        try:
            while not task.done() and not signal.exists():
                await asyncio.sleep(.15)
            server.should_exit = True
            await task
        finally:
            signal.unlink(missing_ok=True)
            STATE.unlink(missing_ok=True)
    finally:
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--token", required=True)
    args = parser.parse_args()
    asyncio.run(serve(args.token))
