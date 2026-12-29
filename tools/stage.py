"""Build a deterministic Inno Setup file list. Do not include profiles, histories, or runtime sample data."""

from pathlib import Path
import hashlib, json

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
ENGINE = Path("engine/2.1.1")


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def stage():
    payload = []
    targets = set()
    files = []

    def insert(source, target, brand=None):
        assert source.is_file() and not source.is_symlink() and not source.is_junction()
        assert source.resolve().is_relative_to(
            ROOT.resolve()
        ) and source.suffix.lower() not in (
            ".toml",
            ".pfx",
            ".pem.private",
            ".log",
            ".env",
            ".dat.private",
        )
        assert (
            not target.is_absolute()
            and ".." not in target.parts
            and target not in targets
        )
        targets.add(target)
        sha = digest(source)
        folder = "{app}\\" + str(target.parent)
        comp = f"NeedsAdapter('{brand}') and " if brand else ""
        files.append(
            f'Source: "{source.relative_to(ROOT)}"; DestDir: "{folder}"; Flags: ignoreversion; Check: {comp}ChangedFile(\'{sha}\')'
        )
        payload.append(
            {
                "file": str(target),
                "component": brand or "shared",
                "bytes": source.stat().st_size,
                "sha256": sha,
            }
        )

    for folder, dest in [
        (BUILD / "runtime/SlicerBridge", ENGINE),
        (BUILD / "notices", "第三方许可"),
    ]:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                insert(p, Path(dest) / p.relative_to(folder))
    for brand, exe in [
        ("anycubic", "SlicerNextDesktop.exe"),
        ("bambu", "BambuStudioDesktop.exe"),
    ]:
        insert(
            BUILD / "modules" / (brand + ".zip"),
            ENGINE / "modules" / (brand + ".zip"),
            brand,
        )
        insert(BUILD / "desktop" / exe, ENGINE / exe, brand)
    assert ENGINE / "SlicerBridge.exe" in targets and len(targets) > 50
    (BUILD / "payload-files.iss").write_text("\n".join(files) + "\n", "utf-8-sig")
    (BUILD / "payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), "utf8"
    )
    print(len(payload), "files;", sum(x["bytes"] for x in payload), "bytes")


if __name__ == "__main__":
    stage()
