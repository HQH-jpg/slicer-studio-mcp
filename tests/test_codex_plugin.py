"""Check the two distribution routes without a desktop or printer."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_marketplace_points_to_skill_only_for_installer_users():
    index = json.loads((ROOT / ".agents/plugins/marketplace.json").read_bytes())
    assert index["name"] == "slicer-tools" and len(index["plugins"]) == 1
    entry = index["plugins"][0]
    plugin = ROOT / entry["source"]["path"]
    assert plugin.resolve() == ROOT / "plugins/slicer-studio"
    manifest = json.loads((plugin / "plugin.json").read_bytes())
    assert manifest["name"] == entry["name"] == "slicer-studio"
    assert (plugin / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert not (plugin / "mcp.json").exists()
    skill = plugin / "skills/print-project"
    assert "plan_pickup" in (skill / "SKILL.md").read_text("utf8")
    for src in (ROOT / "docs").rglob("*.md"):
        target = skill / "references" / src.relative_to(ROOT / "docs")
        assert src.read_bytes() == target.read_bytes()


def test_native_plugin_does_not_read_or_change_direct_registration(monkeypatch):
    import plugin_entry
    import registration
    import studio

    monkeypatch.setattr(
        registration.Settings, "read", lambda *_: pytest.fail("config read")
    )
    monkeypatch.setattr(
        registration.Settings, "change", lambda *_: pytest.fail("config write")
    )
    calls = []
    monkeypatch.setattr(
        studio.Router, "serve", lambda self: calls.append(self.settings.status())
    )
    assert plugin_entry.main(["--serve"]) == 0
    assert calls == ["plugin"]
    assert plugin_entry.main(["--register-codex"]) != 0
    assert plugin_entry.main(["--serve", "--unregister-codex"]) != 0
    assert calls == ["plugin"]


def test_published_examples_replay_without_hardware():
    from studio import Router

    router = Router(("anycubic", "bambu"))
    cases = list((ROOT / "examples/pickup").glob("*-输入.json"))
    assert len(cases) == 4
    for case in cases:
        output = router.call("plan_pickup", json.loads(case.read_bytes()))
        target = case.with_name(case.name.replace("输入", "结果"))
        assert output == json.loads(target.read_bytes())
        assert not output["submitted"] and not output["automation_created"]
