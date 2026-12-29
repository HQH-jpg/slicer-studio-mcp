from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def test_components_present_separate_and_minimal():
    for name, prefix in [("anycubic", "sn_"), ("bambu", "bs_")]:
        p = ROOT / "build/modules" / (name + ".zip")
        assert p.is_file()
        with ZipFile(p) as z:
            assert z.testzip() is None
            assert (
                prefix + "send.py" in z.namelist()
                and prefix + "background.py" in z.namelist()
            )
            for filename in z.namelist():
                assert (
                    filename.startswith(prefix)
                    and filename.endswith(".py")
                    and "/" not in filename
                )
                assert (
                    z.read(filename)
                    == (ROOT / "adapters" / name / filename).read_bytes()
                )
                assert b"def serve()" not in z.read(filename)


def test_one_frozen_runtime_only():
    app = ROOT / "build/runtime/SlicerBridge"
    assert (
        "xml.etree.ElementTree"
        in (ROOT / "build/imports.txt").read_text("ascii").splitlines()
    )
    assert (app / "_internal/_elementtree.pyd").exists()
    assert (app / "SlicerBridge.exe").is_file()
    assert (app / "_internal/python313.dll").is_file()
    assert not list(app.rglob("*StudioMCP.exe"))
    assert not list(app.rglob("SlicerNextMCP.exe"))
    assert not list(app.rglob("*.toml"))
    assert not list(app.rglob("_tk_data"))


def test_package_and_one_service():
    script = ROOT / "setup.iss"
    assert script.exists()
    code = script.read_text("utf-8-sig")
    for word in (
        "--register-codex",
        "--unregister-codex",
        'Name: "anycubic"',
        'Name: "bambu"',
        "切片 MCP",
        "SlicerBridge.exe",
        "SlicerMCP.exe",
        "打印项目台账模板.md",
        "给AI的操作指南.md",
        "打印项目管理.md",
        "PrivilegesRequired=lowest",
    ):
        assert word in code
    assert "cancel_print" not in code and "send_print" not in code
    assert (
        ROOT / "dist/Slicer-Studio-MCP-Setup-2.1.1-x64.exe"
    ).stat().st_size < 29616079
