"""Initialize a new temporary read-only Codex CLI session. Never start a model turn."""

import base64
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
        deadline = time.monotonic() + 240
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

            def local_call(n, op, server=server, **params):
                assert op in (
                    "list_jobs",
                    "list_presets",
                    "slice_model",
                    "get_job",
                    "preview_plate",
                    "inspect_model",
                    "plan_pickup",
                )
                result = rpc(
                    n,
                    "mcpServer/tool/call",
                    threadId=key,
                    server=server,
                    tool=op,
                    arguments=params,
                )
                if result.get("isError"):
                    raise RuntimeError(
                        op + " failed: " + result["content"][0]["text"][:130]
                    )
                if op == "preview_plate":
                    assert result["content"][0]["type"] == "image"
                    return base64.b64decode(result["content"][0]["data"])
                return result.get("structuredContent") or json.loads(
                    result["content"][0]["text"]
                )

            rows = []
            runs = []
            for j, adapter in enumerate(info["adapters"]):
                assert adapter["available"] and adapter["sender_available"]
                home = directory / ("ac" if adapter["brand"] == "anycubic" else "bb")
                assert (
                    Path(adapter["jobs_folder"])
                    .resolve()
                    .is_relative_to(home.resolve())
                ), "Isolation required"
            print(
                "Codex connected",
                info["server"],
                len(inventory),
                "tools. Verified isolated folders.",
                flush=True,
            )
            source = ROOT / "film/demo/Spiral_Pen_Cup.stl"
            demo = json.loads((ROOT / "film/assets/metrics.json").read_bytes())
            assert local_call(5, "list_jobs", limit=4)["items"] == []
            for j, adapter in enumerate(demo["adapters"]):
                n = 10 * j + 10
                brand = adapter["brand"]
                machine = adapter["machine"]
                presets = local_call(
                    n, "list_presets", brand=brand, kind="machine", search=machine
                )
                assert machine in [x["id"] for x in presets["items"]]
                assert (
                    local_call(n + 1, "inspect_model", brand=brand, path=str(source))[
                        "triangles"
                    ]
                    == 114560
                )
                options = (
                    {}
                    if j == 0
                    else {"nozzle_side": "right", "bed_type": "Textured PEI Plate"}
                )
                job = local_call(
                    n + 2,
                    "slice_model",
                    brand=brand,
                    models=[str(source)],
                    printer=machine,
                    settings={
                        "layer_height": 0.20,
                        "wall_loops": 3,
                        "infill_percent": 15,
                        "support": False,
                    },
                    **options,
                )
                assert job["state"] == "completed" and job["sent_to_printer"] is False
                code = job["job_id"]
                assert local_call(n + 3, "get_job", brand=brand, job_id=code) == job
                plate = job["plates"][0]
                runs.append(
                    {
                        "run": brand,
                        "brand": brand,
                        "printer": machine,
                        "job_id": code,
                        "plate": 1,
                        "makes": {"笔筒": 1},
                    }
                )
                assert all(
                    plate[k] == adapter[k] for k in ("layers", "seconds", "weight_g")
                )
                image = local_call(
                    n + 4, "preview_plate", brand=brand, job_id=code, plate=1
                )
                assert (
                    image
                    == (ROOT / "film/assets" / (brand + "-plate.png")).read_bytes()
                )
                rows.append(
                    {
                        "brand": brand,
                        "machine": machine,
                        "layers": plate["layers"],
                        "seconds": plate["seconds"],
                        "weight_g": plate["weight_g"],
                        "preview_matched": True,
                        "sent_to_printer": False,
                    }
                )
                print(brand, plate["layers"], plate["weight_g"], "g", flush=True)
            assert len(local_call(45, "list_jobs", limit=5)["items"]) == 2
            args = {
                "project": "笔筒",
                "as_of": "2026-12-29T19:30:00+08:00",
                "pickup_at": "2026-12-30T08:00:00+08:00",
                "parts": [{"name": "笔筒", "required": 12, "accepted": 10}],
                "runs": runs,
            }
            plan = local_call(46, "plan_pickup", **args)
            starts = [r["start_at"][11:16] for r in plan["schedule"]]
            assert (
                plan["feasible"]
                and starts == ["02:31", "03:37"]
                and not plan["submitted"]
                and not plan["automation_created"]
            )
            assert all(r["duration_source"] == "get_job" for r in plan["schedule"])
            next(r for r in runs if r["brand"] == "anycubic")["available_at"] = (
                "2026-12-30T05:00:00+08:00"
            )
            late = local_call(47, "plan_pickup", **args)
            assert (
                not late["feasible"]
                and late["latest_collection_forecast"][11:16] == "09:23"
            )
            assert max(row["late_minutes"] for row in late["schedule"]) == 83
            results["plan"] = {
                "latest_starts": starts,
                "if_5am": "09:23",
                "late_minutes": 83,
                "source": "get_job",
                "automatic": False,
            }
            print(
                "plan",
                starts,
                "late case",
                late["latest_collection_forecast"][11:16],
                flush=True,
            )
            results.update(
                {
                    "server": server,
                    "tool_count": len(inventory),
                    "codex": info["codex"],
                    "adapters": rows,
                    "background_only": info["background_only"],
                    "tested_through": "Codex app-server stdio",
                }
            )
        return results
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=8)


if __name__ == "__main__":
    import sys
    import tempfile

    ROOT = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT / "src"))
    from verify_mcp import profile

    from registration import _text_entry

    exe = Path(sys.argv[1]).resolve(strict=True)
    assert exe.name == "SlicerBridge.exe" and exe.is_file()
    local = Path(tempfile.mkdtemp(prefix="codex-demo-", dir=ROOT / "build")).resolve()
    testenv = profile(local)
    # Only the selected service is passed to this ephemeral Codex process.
    # Its job roots are sandbox copies. No real profile data or account is copied.
    config = (
        _text_entry(exe, "\n")
        .decode()
        .replace(
            'env_vars = ["CODEX_HOME"]',
            'env_vars = ["CODEX_HOME","ASN_MCP_HOME","BS_MCP_HOME","SLICER_STUDIO_HOME"]',
        )
    )
    (local / "profile/config.toml").write_text(config, "utf8")
    result = verify(testenv, local)
    assert len(result["adapters"]) == 2
    (ROOT / "build/production-cup.json").write_text(
        json.dumps(result, indent=2), "utf8"
    )
    print("two original previews matched through Codex, no printer calls")
