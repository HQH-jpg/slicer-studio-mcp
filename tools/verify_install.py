"""Verify the QA AppId only. No active end-user installations are uninstalled."""

import hashlib
import json
import os
import subprocess
import tempfile
import tomllib
import time
import winreg
from pathlib import Path
import sys

import verify_mcp as vm
from verify_codex import verify

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
EXE = BUILD / "qa-installer/Slicer-Studio-QA.exe"
REG = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E87C7B2-6DD9-4461-94E3-B1F8756E406D}_is1"
CLIENT = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
SEED = b'# verify separate file\r\n[mcp_servers.local_fixture]\r\ncommand="fixture.exe"\r\nenabled=false\r\n'


def registration():
    paths = set()
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, REG, 0, winreg.KEY_READ | view
            )
        except FileNotFoundError:
            continue
        with key:
            loc = winreg.QueryValueEx(key, "InstallLocation")[0]
            assert Path(loc).is_absolute()
            paths.add(Path(loc).resolve())
    assert len(paths) <= 1
    return paths.pop() if paths else None


def sha(p):
    if not p.is_file():
        return None
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_files(dest, brands):
    for line in json.loads((BUILD / "payload.json").read_bytes()):
        p = dest / line["file"]
        if line["component"] in ("shared", *brands):
            assert sha(p) == line["sha256"], line["file"]
        else:
            assert not p.exists(), line["file"]
    for p in (ROOT / "docs").rglob("*"):
        if p.is_file():
            assert sha(p) == sha(dest / p.relative_to(ROOT / "docs"))
    assert sha(BUILD / "SlicerMCP.exe") == sha(dest / "SlicerMCP.exe")
    for name in ("LICENSE", "PRIVACY.md", "THIRD_PARTY.md"):
        assert (ROOT / name).is_file() and sha(ROOT / name) == sha(dest / name)
    assert not any(dest.glob("*.toml"))
    assert (
        not (dest / "SlicerNextMCP.exe").exists()
        and not (dest / "BambuStudioMCP.exe").exists()
    )


def launch(exe, args, env, expected=0):
    assert Path(env["CODEX_HOME"]).resolve().is_relative_to(BUILD)
    r = subprocess.run(
        [exe, *args],
        env=env,
        cwd=exe.parent,
        timeout=160,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert r.returncode == expected, (exe.name, r.returncode, expected)
    return r


def run(which):
    assert (
        __debug__ and registration() is None and EXE.is_file() and not EXE.is_symlink()
    )
    baseline = sha(CLIENT)
    t = Path(tempfile.mkdtemp(dir=BUILD, prefix="install-" + which + "-")).resolve()
    dest = t / "工作台 test"
    env = vm.profile(t)
    cfg = t / "profile/config.toml"
    invalid = which == "conflict"
    seed = SEED
    if invalid:
        seed += b'\r\n[mcp_servers.slicer_studio]\r\ncommand = "custom.exe"\r\nenabled=false\r\n'
    if which == "migrate":
        sys.path.insert(0, str(ROOT / "src"))
        from registration import _candidates, _entry, LABELS, NAMES

        for brand in [vm.A, vm.B]:
            path = next(_candidates(brand))
            rows = [
                "",
                f"# BEGIN {LABELS[brand]} MCP v1",
                f"[mcp_servers.{NAMES[brand]}]",
            ]
            rows += [
                k + " = " + json.dumps(v, ensure_ascii=False)
                for k, v in _entry(path).items()
            ]
            rows += [
                "",
                f"[mcp_servers.other_{brand}]",
                'command = "no-change.exe"',
                "enabled = false",
                f"# END {LABELS[brand]} MCP v1",
                "",
            ]
            seed += "\r\n".join(rows).encode()
    cfg.write_bytes(seed)
    app = dest / "engine/2.1.1/SlicerBridge.exe"
    record = {"scenario": which}
    brands = []

    def install(values, register):
        options = [
            "/NOICONS",
            "/DIR=" + str(dest),
            "/COMPONENTS=" + ",".join(values),
            "/TASKS=" + ("codex" if register else "!codex") + ",!desktopicon",
            "/LOG=" + str(t / ("install" + str(len(brands)) + ".log")),
        ]
        launch(EXE, [*SILENT, *options], env, expected=10 if invalid else 0)
        assert registration() == dest
        brands.extend(b for b in values if b not in brands)
        verify_files(dest, brands)
        assert sha(CLIENT) == baseline
        if invalid or not register:
            assert cfg.read_bytes() == seed
        else:
            entries = tomllib.loads(cfg.read_text("utf8"))["mcp_servers"]
            assert entries["slicer_studio"]["command"] == str(app)
            assert entries["local_fixture"]["enabled"] is False
            if which == "migrate":
                assert set(entries) == {
                    "slicer_studio",
                    "local_fixture",
                    "other_anycubic",
                    "other_bambu",
                }

    try:
        select = (
            [vm.A]
            if which in ("a", "add")
            else [vm.B]
            if which == "b"
            else [vm.A, vm.B]
        )
        install(select, which != "manual")
        if which == "manual":
            assert vm.command(app, env, "--diagnose")["codex"] == "absent"
            assert vm.command(app, env, "--register-codex")["state"] == "connected"
        if not invalid:
            record["test"] = vm.run(
                env,
                brands,
                ROOT / "tests/data/cube.stl" if which in ("a", "b", "both") else None,
            )
            status = vm.command(dest / "SlicerMCP.exe", env, "--status")
            assert (
                set(status["installed"]) == set(brands)
                and status["codex"] == "connected"
            )
        if which == "add":
            # The original process must stay alive even with its executable and DLLs in use.
            p = subprocess.Popen(
                [app, "--serve"],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                p.stdin.write(
                    b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}\n'
                )
                p.stdin.flush()
                assert (
                    json.loads(p.stdout.readline())["result"]["serverInfo"]["name"]
                    == "slicer_studio"
                )
                install([vm.B], True)
                record["after"] = vm.run(env, brands)
                assert p.poll() is None
            finally:
                p.stdin.close()
                try:
                    p.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    p.wait(timeout=10)
        if which == "both":
            record["codex"] = verify(env, t)
    finally:
        if registration() == dest:
            un = dest / "unins000.exe"
            assert (
                dest.parent.parent == BUILD
                and un.resolve().parent == dest
                and not un.is_symlink()
            )
            launch(un, [*SILENT, "/LOG=" + str(t / "remove.log")], env)
            for i in range(32):
                if registration() is None and not app.exists():
                    break
                time.sleep(0.25)
            assert registration() is None and not app.exists()
        assert baseline == sha(CLIENT)
    assert cfg.read_bytes() == seed
    record["rollback"] = True
    print(which, "installed and removed; independent profile restored", flush=True)
    return record


if __name__ == "__main__":
    results = []
    for name in sys.argv[1:] or [
        "a",
        "b",
        "both",
        "add",
        "manual",
        "conflict",
        "migrate",
    ]:
        results.append(run(name))
        (BUILD / "qa-results.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False), "utf8"
        )
