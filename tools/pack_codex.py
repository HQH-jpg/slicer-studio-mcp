"""Create a portable Windows plugin and an offline Codex marketplace in a clean build."""

import hashlib
import json
import shutil
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"


def write_json(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def copy_file(src, dst):
    if (
        not src.is_file()
        or src.is_symlink()
        or src.is_junction()
        or not src.resolve().is_relative_to(ROOT)
        or dst.exists()
    ):
        raise RuntimeError(f"Unexpected input or duplicate path: {src.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def copy_payload(src, dst):
    for p in sorted(src.rglob("*")):
        if p.is_symlink() or p.is_junction():
            raise RuntimeError("Linked directories are not supported")
        if p.is_dir():
            continue
        if p.suffix.lower() in {
            ".log",
            ".toml",
            ".env",
            ".db",
            ".pfx",
            ".key",
            ".gcode",
            ".3mf",
            ".pyc",
            ".pdb",
        }:
            raise RuntimeError(f"Unexpected file {p.name}")
        copy_file(p, dst / p.relative_to(src))


def archive(source, target):
    files = sorted(x for x in source.rglob("*") if x.is_file())
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=8) as z:
        for p in files:
            z.write(p, p.relative_to(source).as_posix())
    with ZipFile(target) as z:
        assert z.testzip() is None
        assert all(
            z.read(f.relative_to(source).as_posix()) == f.read_bytes() for f in files
        )
    print(hashlib.sha256(target.read_bytes()).hexdigest(), target.name)


def main():
    marketplace = BUILD / "codex-marketplace"
    plugin = marketplace / "plugins/slicer-studio"
    source = ROOT / "plugins/slicer-studio"
    manifest = json.loads((source / "plugin.json").read_bytes())
    version = manifest["version"]
    if version != "2.1.1":
        raise ValueError("Review bridge and manifest versions before packaging")
    runtime = BUILD / "runtime/SlicerBridge"
    if not (runtime / "SlicerBridge.exe").is_file():
        raise RuntimeError("Run tools/build_plugin.ps1 in a new source directory")
    marker = BUILD / "plugin-bridge.sha256"
    if (
        marker.read_text("ascii").strip()
        != hashlib.sha256((runtime / "SlicerBridge.exe").read_bytes()).hexdigest()
    ):
        raise RuntimeError("Expected a fresh plugin build")
    marketplace.mkdir()
    index = Path(".agents/plugins/marketplace.json")
    copy_file(ROOT / index, marketplace / index)
    copy_payload(source, plugin)
    engine = plugin / "engine" / version
    copy_payload(runtime, engine)
    for name in ["anycubic.zip", "bambu.zip"]:
        copy_file(BUILD / "modules" / name, engine / "modules" / name)
    for name in ["BambuStudioDesktop.exe", "SlicerNextDesktop.exe"]:
        copy_file(BUILD / "desktop" / name, engine / name)
    copy_payload(BUILD / "notices", plugin / "notices")
    if (plugin / "LICENSE").read_bytes() != (ROOT / "LICENSE").read_bytes():
        raise ValueError("Marketplace license differs from project license")
    for name in ["PRIVACY.md", "THIRD_PARTY.md"]:
        copy_file(ROOT / name, plugin / name)
    ui = manifest["extensions"]["com.openai"]["interface"]
    ui["longDescription"] = (
        "Windows x64 桌面插件，自带双品牌本地 MCP 服务，需另装对应官方切片器。"
        "用台账核对数量，离线切片，按取件时间倒排。后台发机或取消须单独授权。"
    )
    write_json(plugin / "plugin.json", manifest)
    write_json(
        plugin / "mcp.json",
        {
            "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
            "mcpServers": {
                "slicer_studio": {
                    "type": "stdio",
                    "command": f"./engine/{version}/SlicerBridge.exe",
                    "args": ["--serve"],
                    "cwd": "${PLUGIN_ROOT}",
                }
            },
        },
    )
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    archive(plugin, dest / f"Slicer-Studio-Plugin-{version}-win-x64.zip")
    archive(marketplace, dest / f"Slicer-Studio-Codex-{version}-win-x64.zip")


if __name__ == "__main__":
    main()
