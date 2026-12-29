"""Isolated, local-only contract run. No physical actions or cloud queries."""

import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
A, B = "anycubic", "bambu"
MACHINES = {A: "Anycubic Kobra 4 0.4 nozzle", B: "Bambu Lab H2D 0.4 nozzle"}
LOCAL = {
    "plan_pickup",
    "slicer_status",
    "list_presets",
    "get_preset",
    "inspect_model",
    "slice_model",
    "get_job",
    "list_jobs",
    "preview_plate",
    "inspect_gcode",
}
ALL = LOCAL | {
    "arrange_models",
    "open_in_slicer",
    "prepare_print",
    "list_printers",
    "select_printer",
    "list_filament_slots",
    "set_filament_slot",
    "get_print_status",
    "list_print_requests",
    "close_print_preview",
    "send_print",
    "cancel_print",
}
EXTRA = {"get_print_review", "get_printer_status"}


def profile(base):
    env = dict(os.environ)
    for key, folder in (
        ("CODEX_HOME", "profile"),
        ("ASN_MCP_HOME", "ac"),
        ("BS_MCP_HOME", "bb"),
        ("SLICER_STUDIO_HOME", "bridge"),
    ):
        loc = (base / folder).resolve()
        loc.mkdir(exist_ok=True, parents=True)
        env[key] = str(loc)
    return env


def command(exe, env, *args):
    result = subprocess.run(
        [exe, *args],
        env=env,
        timeout=75,
        check=False,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        raise AssertionError(
            (result.returncode, result.stdout[:200], result.stderr[:250])
        )
    return json.loads(result.stdout)


async def exercise(env, brands, model=None, assets=None):
    start = time.monotonic()
    entry = tomllib.loads(
        (Path(env["CODEX_HOME"]) / "config.toml").read_text("utf-8-sig")
    )["mcp_servers"]["slicer_studio"]
    assert entry["args"] == ["--serve"]
    keys = {
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "PROGRAMDATA",
        "WINDIR",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "NUMBER_OF_PROCESSORS",
        "PATH",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "CODEX_HOME",
        "ASN_MCP_HOME",
        "BS_MCP_HOME",
        "SLICER_STUDIO_HOME",
    }
    server = StdioServerParameters(
        command=entry["command"],
        args=entry["args"],
        env={k: v for k, v in env.items() if k.upper() in keys},
    )
    async with (
        stdio_client(server) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        hello = await client.initialize()
        assert hello.serverInfo.name == "slicer_studio"
        await client.send_ping()
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == (ALL | (EXTRA if B in brands else set()))
        assert all(
            tools[n].annotations.destructiveHint for n in ["send_print", "cancel_print"]
        )
        handshake = round(time.monotonic() - start, 2)

        async def call(tool, **data):
            assert tool in LOCAL
            out = await client.call_tool(tool, data)
            if out.isError:
                raise AssertionError(tool + " " + out.content[0].text[:230])
            if tool == "preview_plate":
                return out.content[0]
            assert json.loads(out.content[0].text) == out.structuredContent
            return out.structuredContent

        status = await call("slicer_status")
        assert status["codex"] == "connected" and status["background_only"]
        assert status["tool_count"] == len(tools) and set(status["installed"]) == set(
            brands
        )
        assert (await client.call_tool("list_presets", {"kind": "machine"})).isError
        results = []
        for item in status["adapters"]:
            brand = item["brand"]
            assert (
                item["available"]
                and item["sender_available"]
                and item["idle_preflight"]
            )
            printer = MACHINES[brand]
            candidates = await call(
                "list_presets", brand=brand, kind="machine", search=printer
            )
            assert printer in {p["id"] for p in candidates["items"]}
            details = await call("get_preset", brand=brand, kind="machine", id=printer)
            assert details["id"] == printer and "gcode_flavor" in details
            data = {
                "brand": brand,
                "machine": printer,
                "version": item["version"],
                "presets": item["profiles"],
            }
            if model:
                ins = await call("inspect_model", brand=brand, path=str(model))
                assert ins["triangles"] > 0
                options = (
                    {"nozzle_side": "right", "bed_type": "Textured PEI Plate"}
                    if brand == B
                    else {}
                )
                if assets:
                    options.update(
                        settings={
                            "layer_height": 0.2,
                            "wall_loops": 3,
                            "infill_percent": 15,
                            "support": False,
                        }
                    )
                job = await call(
                    "slice_model",
                    brand=brand,
                    models=[str(model)],
                    printer=printer,
                    **options,
                )
                assert job["state"] == "completed" and len(job["plates"]) == 1
                plate = job["plates"][0]
                assert plate["objects"] == 1 and job["sent_to_printer"] is False
                code = job["job_id"]
                assert await call("get_job", brand=brand, job_id=code) == job
                plan = await call(
                    "plan_pickup",
                    project="离线排期验证",
                    pickup_at="2026-12-30T08:00:00+08:00",
                    as_of="2026-12-29T08:00:00+08:00",
                    parts=[{"name": "样件", "required": 1, "accepted": 0}],
                    runs=[
                        {
                            "run": "A",
                            "brand": brand,
                            "printer": printer,
                            "makes": {"样件": 1},
                            "job_id": code,
                            "plate": 1,
                        }
                    ],
                )
                assert plan["feasible"] and not plan["submitted"]
                assert plan["schedule"][0]["duration_source"] == "get_job"
                assert any(
                    k["job_id"] == code and k["brand"] == brand
                    for k in (await call("list_jobs", limit=3))["items"]
                )
                base = Path(env["ASN_MCP_HOME" if brand == A else "BS_MCP_HOME"])
                for out in (plate["file"], job["project"]):
                    path = Path(out)
                    assert path.is_file() and path.resolve().is_relative_to(
                        base.resolve()
                    )
                assert plate["file"].lower().endswith(".gcode")
                if brand == B:
                    assert plate["package"].endswith(".gcode.3mf")
                    with ZipFile(plate["package"]) as z:
                        assert z.testzip() is None and any(
                            n.endswith(".gcode") for n in z.namelist()
                        )
                gcode = await call("inspect_gcode", brand=brand, path=plate["file"])
                assert gcode["layers"] > 0 and gcode["weight_g"] > 0
                thumb = await call("preview_plate", brand=brand, job_id=code, plate=1)
                png = base64.b64decode(thumb.data)
                assert thumb.type == "image" and png.startswith(b"\x89PNG\r\n\x1a\n")
                data.update(
                    {
                        "layers": gcode["layers"],
                        "weight_g": gcode["weight_g"],
                        "seconds": gcode.get("seconds"),
                        "filament": job.get("presets", {}).get("filament"),
                        "type": ".gcode.3mf" if brand == B else ".gcode",
                        "png": True,
                        "sent_to_printer": False,
                    }
                )
                if assets:
                    assets.mkdir(exist_ok=True, parents=True)
                    (assets / (brand + "-plate.png")).write_bytes(png)
            results.append(data)
        result = {
            "protocol": hello.protocolVersion,
            "handshake_s": handshake,
            "tools": len(tools),
            "adapters": results,
        }
        if assets:
            (assets / "metrics.json").write_text(
                json.dumps(result, indent=2, ensure_ascii=False), "utf8"
            )
        return result


def run(env, brands, model=None, assets=None):
    return asyncio.run(asyncio.wait_for(exercise(env, brands, model, assets), 320))


if __name__ == "__main__":
    testroot = ROOT / "film/demo"
    local = profile(testroot)
    binary = Path(sys.argv[1]).resolve()
    command(binary, local, "--register-codex")
    if "--cube" in sys.argv:
        print(run(local, [A, B], ROOT / "tests/data/cube.stl"), flush=True)
    if "--cup" in sys.argv:
        print(
            run(local, [A, B], testroot / "Spiral_Pen_Cup.stl", ROOT / "film/assets"),
            flush=True,
        )
    snap = command(binary, local, "--snapshot")
    assert not snap["requests"]
    (testroot / "snapshot.json").write_text(
        json.dumps(snap, ensure_ascii=False, indent=2), "utf8"
    )
