"""Initialize a new temporary read-only Codex CLI session. Never start a model turn."""

import json
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from verify_mcp import ALL, EXTRA


def verify(env, directory):
    cli = shutil.which("codex")
    if not cli:
        raise RuntimeError("Codex CLI unavailable")
    assert Path(env["CODEX_HOME"]) == directory / "profile"
    assert directory.parent.resolve() == Path(__file__).resolve().parents[1] / "build"
    proc = subprocess.Popen(
        [cli, "app-server", "--stdio"],
        env=env,
        cwd=directory,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    events = queue.Queue()

    def read():
        for line in proc.stdout:
            try:
                events.put(json.loads(line))
            except ValueError:
                pass
        events.put(None)

    threading.Thread(target=read, daemon=True).start()

    def send(payload):
        proc.stdin.write((json.dumps(payload) + "\n").encode())
        proc.stdin.flush()

    def rpc(n, method, **args):
        send({"id": n, "method": method, "params": args})
        deadline = time.monotonic() + 65
        while time.monotonic() < deadline:
            event = events.get(timeout=max(0.05, deadline - time.monotonic()))
            if event is None:
                raise RuntimeError("Client closed while processing " + method)
            if "method" in event:
                if "id" in event:
                    send(
                        {
                            "id": event["id"],
                            "error": {"code": -32601, "message": "Read-only check"},
                        }
                    )
                continue
            if event.get("id") != n:
                continue
            if "error" in event:
                raise RuntimeError(
                    method + " failed " + str(event["error"].get("code"))
                )
            return event["result"]
        raise TimeoutError(method)

    try:
        rpc(
            1,
            "initialize",
            clientInfo={"name": "slicer_studio_check", "version": "2.1.1"},
            capabilities={"experimentalApi": True},
        )
        send({"method": "initialized", "params": {}})
        session = rpc(
            2,
            "thread/start",
            cwd=str(directory),
            ephemeral=True,
            sandbox="read-only",
            approvalPolicy="never",
        )
        key = session["thread"]["id"]
        results = {}
        for i, server in enumerate(("slicer_studio",)):
            status = rpc(
                3 + i * 2, "mcpServerStatus/list", threadId=key, serverName=server
            )
            inventory = next(
                (s["tools"] for s in status["data"] if s["name"] == server), {}
            )
            assert set(inventory) == ALL | EXTRA, (
                server,
                len(inventory),
            )
            reply = rpc(
                4 + i * 2,
                "mcpServer/tool/call",
                threadId=key,
                server=server,
                tool="slicer_status",
                arguments={},
            )
            assert not reply.get("isError")
            info = reply.get("structuredContent") or json.loads(
                reply["content"][0]["text"]
            )
            assert (
                info["available"]
                and info["codex"] == "connected"
                and info["tool_count"] == len(inventory)
            )
            assert (
                set(info["installed"]) == {"anycubic", "bambu"}
                and info["background_only"]
            )
            results[server] = len(inventory)
        return results
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=8)
