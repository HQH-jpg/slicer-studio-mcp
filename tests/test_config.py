import json
import tomllib
import pytest


def cfg():
    import registration as reg

    return reg


BOTH = ("anycubic", "bambu")
BASE = b'# preserve\r\n[preferences]\r\nfoo = "unchanged"\r\n'


@pytest.mark.parametrize(
    "breakage", ["", "different", "modified", "tampered", "custom"]
)
def test_versioned_bridge_switch_keeps_old_process_and_custom_tables(
    tmp_path, monkeypatch, breakage
):
    reg = cfg()
    engine = tmp_path / "app" / "engine"
    previous = engine / "SlicerBridge.exe"
    current = engine / reg.VERSION / "SlicerBridge.exe"
    current.parent.mkdir(parents=True)
    current.write_bytes(b"next engine")
    previous.write_bytes(b"first engine")
    monkeypatch.setattr(reg, "PRIOR_BRIDGES", {reg.digest(previous)})
    cmd = previous if breakage != "different" else tmp_path / "other" / previous.name
    if cmd != previous:
        cmd.parent.mkdir()
        cmd.write_bytes(previous.read_bytes())
    before = BASE + reg._text_entry(cmd, "\n")
    if breakage == "modified":
        before = before.replace(b"tool_timeout_sec = 960", b"tool_timeout_sec = 720")
    if breakage == "tampered":
        previous.write_bytes(b"unknown")
    if breakage == "custom":
        before = before.replace(b"# Slicer Studio MCP v2", b"# Hand configured")
    cfg_file = tmp_path / "app.toml"
    cfg_file.write_bytes(before)
    manager = reg.Settings(cfg_file, current)
    old = previous.read_bytes()
    if breakage:
        with pytest.raises(reg.Conflict):
            manager.change("add", BOTH)
        assert cfg_file.read_bytes() == before
        return
    assert (
        manager.change("add", BOTH) == "connected" and manager.status() == "connected"
    )
    assert cfg_file.read_bytes() == BASE + reg._text_entry(current, "\n")
    assert previous.read_bytes() == old
    assert manager.change("remove", BOTH) == "removed"
    assert cfg_file.read_bytes() == BASE


def make(tmp, brand, foreign=False):
    root = tmp / brand
    root.mkdir(exist_ok=True)
    a = brand == BOTH[0]
    name = "anycubic_slicer_next" if a else "bambu_studio"
    label = "Anycubic Slicer Next" if a else "Bambu Studio"
    file = root / ("SlicerNextMCP.exe" if a else "BambuStudioMCP.exe")
    file.write_bytes(b"fixture")
    lines = [
        "",
        f"# BEGIN {label} MCP v1",
        f"[mcp_servers.{name}]",
        "command = " + json.dumps(str(file), ensure_ascii=False),
        'args = ["--serve"]',
        'env_vars = ["CODEX_HOME"]',
        "startup_timeout_sec = 20",
        "tool_timeout_sec = 960",
    ]
    if foreign:
        lines += [
            "",
            f"[mcp_servers.unrelated_{brand}]",
            "command = 'demo.exe'",
            'args = ["--abc"]',
        ]
    lines += [f"# END {label} MCP v1", ""]
    return file, "\r\n".join(lines).encode()


@pytest.mark.parametrize("foreign", [True, False])
@pytest.mark.parametrize("brands", [BOTH, BOTH[:1], BOTH[1:]])
def test_exact_reversible(tmp_path, foreign, brands):
    reg = cfg()
    path = tmp_path / "client/config.toml"
    path.parent.mkdir()
    ap, ac = make(tmp_path, BOTH[0], foreign)
    bp, bb = make(tmp_path, BOTH[1], foreign)
    body = BASE + ac + bb
    path.write_bytes(body)
    mgr = reg.Settings(path, tmp_path / "app.exe", {BOTH[0]: ap, BOTH[1]: bp})
    assert mgr.change("add", brands) == "connected"
    after = path.read_bytes()
    parsed = tomllib.loads(after.decode())["mcp_servers"]
    assert parsed["slicer_studio"]["command"] == str(tmp_path / "app.exe")
    assert ("anycubic_slicer_next" in parsed) == (BOTH[0] not in brands)
    assert ("bambu_studio" in parsed) == (BOTH[1] not in brands)
    if foreign:
        assert (
            parsed["unrelated_anycubic"]
            == parsed["unrelated_bambu"]
            == {"command": "demo.exe", "args": ["--abc"]}
        )
    assert mgr.change("add", brands) == "connected" and path.read_bytes() == after
    assert mgr.status() == "connected"
    assert mgr.change("remove", brands) == "removed"
    assert path.read_bytes() == body


@pytest.mark.parametrize(
    "data",
    [
        b"[invalid",
        b'[mcp_servers.slicer_studio]\ncommand="other"\n',
        b'[mcp_servers.bambu_studio]\ncommand="foreign"\n',
    ],
)
def test_no_takeover(tmp_path, data):
    reg = cfg()
    path = tmp_path / "config.toml"
    path.write_bytes(data)
    mgr = reg.Settings(path, tmp_path / "app.exe", {})
    with pytest.raises(reg.Conflict):
        mgr.change("add", BOTH)
    assert path.read_bytes() == data


def test_missing_and_later_edits(tmp_path):
    reg = cfg()
    path = tmp_path / "new/config.toml"
    mgr = reg.Settings(path, tmp_path / "app.exe", {})
    assert mgr.status() == "absent"
    assert mgr.change("add", BOTH) == "connected"
    saved = path.read_bytes()
    extra = b'\n[mcp_servers.other]\ncommand="x"\n'
    path.write_bytes(saved + extra)
    assert mgr.change("remove", BOTH) == "removed"
    assert path.read_bytes() == extra
    assert mgr.change("add", BOTH) == "connected"
    changed = path.read_bytes().replace(b"--serve", b"--other")
    path.write_bytes(changed)
    with pytest.raises(reg.Conflict):
        mgr.change("remove", BOTH)
    assert path.read_bytes() == changed


def test_explicit_disabled_and_unknown_are_preserved(tmp_path):
    reg = cfg()
    app, data = make(tmp_path, BOTH[0])
    config = tmp_path / "config.toml"
    for body, known in (
        (data.replace(b"--serve", b"--unused"), app),
        (data.replace(b"960", b"960\r\nenabled=false"), app),
        (data, tmp_path / "foreign.exe"),
    ):
        config.write_bytes(body)
        with pytest.raises(reg.Conflict):
            reg.Settings(config, tmp_path / "app.exe", {BOTH[0]: known}).change(
                "add", BOTH
            )
        assert config.read_bytes() == body


def test_supplement_and_uninstall_restores_order(tmp_path):
    reg = cfg()
    path = tmp_path / "config.toml"
    ap, ac = make(tmp_path, "anycubic", True)
    bp, bb = make(tmp_path, "bambu", True)
    before = (BASE + ac + bb).replace(b"\r\n", b"\n")
    path.write_bytes(before)
    m = reg.Settings(path, tmp_path / "app.exe", {"anycubic": ap, "bambu": bp})
    m.change("add", ("anycubic",))
    m.change("add", BOTH)
    assert set(tomllib.loads(path.read_text())["mcp_servers"]) == {
        "unrelated_anycubic",
        "unrelated_bambu",
        "slicer_studio",
    }
    m.change("remove", BOTH)
    assert path.read_bytes() == before
