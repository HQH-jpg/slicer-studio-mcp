"""Compare window handle and clipboard sequence, without reading or writing clipboard contents."""

from pathlib import Path
import ctypes
import subprocess
import sys
import os
import tempfile
import json
import time

ROOT = Path(__file__).resolve().parents[1]
user = ctypes.windll.user32
user.GetForegroundWindow.restype = ctypes.c_void_p


def observed():
    return (user.GetForegroundWindow(), user.GetClipboardSequenceNumber())


def check(command):
    initial = observed()
    fg = same = True
    runs = 0
    p = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=ROOT,
        env=dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1"),
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    while p.poll() is None:
        x = observed()
        fg &= x[0] == initial[0]
        same &= x[1] == initial[1]
        runs += 1
        time.sleep(0.04)
    assert p.returncode == 0, p.stdout.read()[:300]
    return {
        "foreground_unchanged": fg,
        "clipboard_sequence_unchanged": same,
        "samples": runs,
    }


if __name__ == "__main__":
    t = tempfile.mkdtemp(prefix="isolation-", dir=ROOT / "build")
    result = {
        "anycubic": check(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "tests/test_native.py",
                "--basetemp",
                t,
            ]
        ),
        "bambu": check([sys.executable, "tools/test_desktop_fixture.py"]),
    }
    print(result)
    (ROOT / "build/isolation.json").write_text(json.dumps(result, indent=2), "utf8")
