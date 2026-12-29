import json
import os
import sys
import subprocess
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]


def invoke(*args, code=0):
    script = ROOT / "src/bridge.py"
    assert script.exists()
    p = subprocess.run(
        [sys.executable, str(script), *args],
        check=False,
        capture_output=True,
        timeout=45,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert p.returncode == code, p.stderr[:260]
    assert not p.stderr
    return json.loads(p.stdout)


def test_dashboard_local_only_and_config(tmp_path):
    data = invoke("--snapshot")
    assert data["server"] == "slicer_studio" and data["codex"] == "absent"
    assert len(data["adapters"]) == 2 and data["tool_count"] == 24
    assert data["jobs"] == data["requests"] == []
    assert all(
        d["available"] and d["default_background"] and d["profiles"]["machine"] > 0
        for d in data["adapters"]
    )
    assert invoke("--register-codex")["state"] == "connected"
    assert invoke("--diagnose")["codex"] == "connected"
    assert invoke("--unregister-codex")["state"] == "removed"
    assert not (tmp_path / "client/config.toml").read_bytes()


def test_gui_never_passes_through_an_arbitrary_command():
    assert invoke("send_print", code=1)["state"] == "error"
    assert invoke("--set-slicer", "invalid", "test.exe", code=1)["state"] == "error"
    assert invoke("--set-slicer", "bambu", sys.executable, code=1)["state"] == "error"
    assert invoke("--preview", "anycubic", "../", "1", code=1)["state"] == "error"


@pytest.mark.parametrize(
    "brand,stem", [("anycubic", "SN010203040509"), ("bambu", "BS010203040509")]
)
def test_helper_runs_on_noninteractive_desktop_only(brand, stem):
    import win32api
    import win32service
    from studio_common import NATIVE
    import sn_background, bs_background

    helper = ROOT / "build/desktop" / NATIVE[brand]
    assert helper.is_file()

    def desktop():
        return win32service.GetUserObjectInformation(
            win32service.GetThreadDesktop(win32api.GetCurrentThreadId()), 2
        )

    original = desktop()
    device = bs_background if brand == "bambu" else sn_background
    assert device.desktop_name(stem) != original
    payload = json.dumps(
        {
            "op": "observe",
            "pid": os.getpid(),
            "exe": "invalid",
            "stem": stem,
            "background": "yes",
        }
    ).encode()
    output = json.loads(
        device.run_helper(helper, stem, payload, timeout=12, create=True)
    )
    assert output["ok"] is False and output.get("reason")
    assert desktop() == original


def test_desktop_source_has_no_printer_invocations():
    code = ROOT / "ui/Hub.cs"
    assert code.is_file()
    ui = code.read_text("utf8")
    assert all(
        word in ui
        for word in (
            "--snapshot",
            "--preview",
            "FileMode.CreateNew",
            "--set-slicer",
            "--register-codex",
            "--unregister-codex",
            "--serve",
        )
    )
    assert all(
        word not in ui
        for word in (
            "send_print",
            "cancel_print",
            "prepare_print",
            "cmd.exe",
            "powershell.exe",
        )
    )
