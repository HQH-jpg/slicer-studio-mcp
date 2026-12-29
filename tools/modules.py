"""Stage only explicit Python adapters. No environment files, caches, personal jobs or credentials."""

import hashlib
import ast
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

BASE = Path(__file__).resolve().parents[1]
BUILD = BASE / "build"


def main():
    modules = BUILD / "modules"
    modules.mkdir(exist_ok=True, parents=True)
    assert not modules.is_junction() and not modules.is_symlink()
    frozen = {}
    dependencies = set()
    for brand, prefix, name in [
        ("anycubic", "sn", "SlicerNextDesktop.exe"),
        ("bambu", "bs", "BambuStudioDesktop.exe"),
    ]:
        folder = BASE / "adapters" / brand
        helpers = BUILD / "desktop" / name
        dest = modules / (brand + ".zip")
        assert helpers.is_file() and not dest.is_symlink()
        files = [
            "server",
            "send",
            "control",
            "background",
            "jobs",
            "catalog",
            "files",
            "config",
        ] + (["plate"] if brand == "bambu" else [])
        with ZipFile(dest, "w") as z:
            for n in sorted(files):
                p = folder / (prefix + "_" + n + ".py")
                assert not p.is_symlink()
                raw = p.read_bytes()
                tree = ast.parse(raw)
                for item in ast.walk(tree):
                    if isinstance(item, ast.Import):
                        dependencies.update(v.name for v in item.names)
                    if isinstance(item, ast.ImportFrom):
                        dependencies.add(item.module)
                info = ZipInfo(p.name, date_time=(2026, 1, 1, 0, 0, 0))
                z.writestr(info, raw, compress_type=ZIP_DEFLATED, compresslevel=8)
        for artifact in (helpers, dest):
            frozen[artifact.name] = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (BUILD / "frozen_manifest.py").write_text(
        "EXPECTED=" + repr(frozen) + "\n", encoding="utf8"
    )
    imports = sorted(
        k
        for k in dependencies
        if not k.startswith(("sn_", "bs_", "__future__", "studio_common"))
    )
    (BUILD / "imports.txt").write_text("\n".join(imports), encoding="ascii")
    print("Shared runtime needs", len(imports), "local modules, two optional adapters")


if __name__ == "__main__":
    main()
