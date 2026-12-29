"""Upgrade a known previous QA release without modifying production paths."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import verify_install as vi
import verify_mcp as vm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from registration import PRIOR_BRIDGES, _text_entry


def upgrade(previous):
    assert __debug__ and vi.registration() is None and vi.EXE.is_file()
    assert (
        previous.name == "Slicer-Studio-QA.exe"
        and previous.parent.name == "qa-installer"
    )
    assert previous.is_file() and not previous.is_symlink()
    original = vi.sha(vi.CLIENT)
    t = Path(tempfile.mkdtemp(dir=vi.BUILD, prefix="upgrade-")).resolve()
    dest = t / "测试工作台"
    env = vm.profile(t)
    cfg = t / "profile/config.toml"
    cfg.write_bytes(vi.SEED)
    oldexe = dest / "engine/SlicerBridge.exe"
    newexe = dest / "engine/2.1.1/SlicerBridge.exe"
    opts = [*vi.SILENT, "/NOICONS", "/TASKS=codex,!desktopicon", "/DIR=" + str(dest)]
    try:
        vi.launch(
            previous,
            [*opts, "/COMPONENTS=anycubic,bambu", "/LOG=" + str(t / "old.log")],
            env,
        )
        assert vi.registration() == dest
        old_cfg = cfg.read_bytes()
        before = vi.sha(oldexe)
        assert before in PRIOR_BRIDGES
        eol = next(
            e for e in ["\r\n", "\n"] if old_cfg.count(_text_entry(oldexe, e)) == 1
        )
        with subprocess.Popen(
            [oldexe, "--serve"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as proc:
            try:
                proc.stdin.write(
                    b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"upgrade","version":"1"}}}\n'
                )
                proc.stdin.flush()
                hello = json.loads(proc.stdout.readline())["result"]["serverInfo"]
                assert hello["version"] == "2.0.0" and hello["name"] == "slicer_studio"
                vi.launch(
                    vi.EXE,
                    [*opts, "/COMPONENTS=bambu", "/LOG=" + str(t / "new.log")],
                    env,
                )
                vi.verify_files(dest, [vm.A, vm.B])
                assert vi.sha(oldexe) == before and proc.poll() is None
                assert cfg.read_bytes() == old_cfg.replace(
                    _text_entry(oldexe, eol), _text_entry(newexe, eol), 1
                )
                assert vi.verify(env, t) == {"slicer_studio": 24}
                proc.stdin.write(
                    b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
                )
                proc.stdin.flush()
                tools = json.loads(proc.stdout.readline())["result"]["tools"]
                assert len(tools) == 23 and not any(
                    i["name"] == "plan_pickup" for i in tools
                )
            finally:
                proc.stdin.close()
                try:
                    proc.wait(15)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(12)
    finally:
        if vi.registration() == dest:
            un = dest / "unins000.exe"
            assert (
                dest.parent.parent == vi.BUILD
                and un.resolve().parent == dest
                and not un.is_symlink()
            )
            vi.launch(un, [*vi.SILENT, "/LOG=" + str(t / "remove.log")], env)
            for _ in range(32):
                if vi.registration() is None and not newexe.exists():
                    break
                time.sleep(0.25)
            assert (
                vi.registration() is None
                and not newexe.exists()
                and not oldexe.exists()
            )
        assert original == vi.sha(vi.CLIENT)
    assert cfg.read_bytes() == vi.SEED
    out = {
        "original_session_tools": 23,
        "new_session_tools": 24,
        "old_session_survived": True,
        "rollback": True,
        "production_config_unchanged": True,
    }
    (vi.BUILD / "qa-upgrade.json").write_text(json.dumps(out, indent=2), "utf8")
    print("QA upgrade and rollback passed", flush=True)


if __name__ == "__main__":
    upgrade(Path(sys.argv[1]).absolute())
