from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import sys


from conftest import ROOT
from studio_common import request_guard


def test_one_request_owner_across_processes():
    expected = os.environ["SLICER_STUDIO_HOME"]
    assert expected and Path(expected).is_absolute()
    snippet = """
from studio_common import request_guard, Fault
try:
    with request_guard('demo-shared-01'):
        print("success")
except Fault:
    print("busy")
"""

    def probe():
        p = subprocess.run(
            [sys.executable, "-c", snippet],
            cwd=ROOT / "src",
            capture_output=True,
            env=dict(os.environ),
            check=True,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return p.stdout.decode("ascii").strip()

    with request_guard("demo-shared-01"):
        assert probe() == "busy"
    assert probe() == "success"


def test_packaged_component_detection_fails_closed(tmp_path):
    """Change only scratch copies. Do not run either desktop helper."""
    dest = tmp_path / "engine"
    shutil.copytree(ROOT / "build/runtime/SlicerBridge", dest)
    for brand, exe in zip(
        ("anycubic", "bambu"), ("SlicerNextDesktop.exe", "BambuStudioDesktop.exe")
    ):
        (dest / "modules").mkdir(exist_ok=True)
        shutil.copyfile(
            ROOT / "build/modules" / (brand + ".zip"),
            dest / "modules" / (brand + ".zip"),
        )
        shutil.copyfile(ROOT / "build/desktop" / exe, dest / exe)

    def rejected():
        p = subprocess.run(
            [dest / "SlicerBridge.exe", "--diagnose"],
            capture_output=True,
            timeout=40,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert p.returncode == 1 and b'"state": "error"' in p.stdout

    old = dest / "modules/anycubic.zip"
    before = old.read_bytes()
    old.write_bytes(before + b"simulated change")
    rejected()
    old.write_bytes(before)
    saved = dest / "BambuStudioDesktop.exe"
    saved.rename(dest / "held-in-scratch.dat")
    rejected()
    assert hashlib.sha256(old.read_bytes()).digest() == hashlib.sha256(before).digest()
