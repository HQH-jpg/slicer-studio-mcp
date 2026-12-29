"""Exercise both installed layouts using temporary files only."""

from pathlib import Path

import pytest

import registration as reg


@pytest.mark.parametrize("layout", ["", "2.1.0"])
@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_migrate_known_build_keeps_old_engine_and_recovers_exact_input(
    tmp_path, monkeypatch, layout, eol
):
    engine = tmp_path / "app" / "engine"
    old = engine / layout / "SlicerBridge.exe"
    new = engine / reg.VERSION / old.name
    new.parent.mkdir(parents=True)
    old.parent.mkdir(exist_ok=True)
    old.write_bytes(b"old engine")
    new.write_bytes(b"new engine")
    if layout:
        monkeypatch.setitem(reg.VERSIONED_BRIDGES, layout, {reg.digest(old)})
    else:
        monkeypatch.setattr(reg, "PRIOR_BRIDGES", {reg.digest(old)})
    cfg = tmp_path / "config.toml"
    prefix = b"\xef\xbb\xbf[preferences]\r\nflag = true\r\n"
    suffix = b'\n[mcp_servers.other]\ncommand = "unrelated.exe"\n'
    original = prefix + reg._text_entry(old, eol) + suffix
    cfg.write_bytes(original)
    manager = reg.Settings(cfg, new)
    with old.open("rb") as active:
        assert manager.change("add", ("anycubic", "bambu")) == "connected"
        assert active.read() == b"old engine"
    assert old.read_bytes() == b"old engine"
    assert cfg.read_bytes() == prefix + reg._text_entry(new, eol) + suffix
    assert manager.change("add", ("anycubic", "bambu")) == "connected"
    (backup,) = tmp_path.glob("config.toml.before-slicer-studio-*.bak")
    assert backup.read_bytes() == original
    assert manager.change("remove", ("anycubic", "bambu")) == "removed"
    assert cfg.read_bytes() == prefix + suffix


@pytest.mark.parametrize(
    "case", ["tampered", "wrong_build", "other_dir", "unknown", "disabled", "args"]
)
def test_reject_modified_or_cross_version_entry(tmp_path, monkeypatch, case):
    engine = tmp_path / "app" / "engine"
    new = engine / reg.VERSION / "SlicerBridge.exe"
    new.parent.mkdir(parents=True)
    new.write_bytes(b"next")
    folder = tmp_path / "other" / "engine" if case == "other_dir" else engine
    old = folder / ("2.1.9" if case == "unknown" else "2.1.0") / new.name
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    monkeypatch.setitem(reg.VERSIONED_BRIDGES, "2.1.0", {reg.digest(old)})
    if case == "tampered":
        old.write_bytes(b"altered")
    if case == "wrong_build":
        old.write_bytes(b"known but not this version")
        monkeypatch.setattr(reg, "PRIOR_BRIDGES", {reg.digest(old)})
    body = reg._text_entry(old, "\n")
    if case == "disabled":
        body += b"enabled = false\n"
    if case == "args":
        body = body.replace(b"--serve", b"--custom")
    cfg = tmp_path / "config.toml"
    cfg.write_bytes(body)
    with pytest.raises(reg.Conflict):
        reg.Settings(cfg, new).change("add", ("bambu",))
    assert cfg.read_bytes() == body
    assert not list(tmp_path.glob("*.bak"))


def test_previous_components_carried_forward_without_process_restart():
    script = (Path(__file__).resolve().parents[1] / "setup.iss").read_text("utf-8-sig")
    assert "CloseApplications=no" in script and "RestartApplications=no" in script
    for part in ["", *[v + "\\" for v in reg.VERSIONED_BRIDGES]]:
        assert "{app}\\engine\\" + part + "modules\\'" in script
