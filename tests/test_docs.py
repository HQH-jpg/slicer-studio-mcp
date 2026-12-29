import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs"


def test_examples_use_current_router_and_safe_defaults():
    import bs_server
    import sn_server

    from studio import Router

    tools = Router(("anycubic", "bambu")).tools
    guide = (DOC / "给AI的操作指南.md").read_text("utf-8-sig")
    values = [
        json.loads(item)
        for item in re.findall(r"```json\n(.*?)\n```", guide, re.DOTALL)
    ]
    which = [
        "plan_pickup",
        "slice_model",
        "slice_model",
        "slice_model",
        "prepare_print",
        "set_filament_slot",
        "set_filament_slot",
        "send_print",
        "cancel_print",
    ]
    assert len(values) == len(which)
    for name, value in zip(which, values):
        Draft202012Validator(tools[name].inputSchema).validate(value)
        if name == "plan_pickup":
            assert "brand" not in value and len(value["runs"]) == 2
            plan = Router(("anycubic", "bambu")).call(name, value)
            assert [r["start_at"][11:16] for r in plan["schedule"]] == [
                "02:31",
                "03:37",
            ]
            continue
        copy = value.copy()
        adapter = {"anycubic": sn_server, "bambu": bs_server}[copy.pop("brand")]
        Draft202012Validator(adapter.TOOLS[name][1]).validate(copy)
        assert all(
            v is False
            for k, v in value.items()
            if k.startswith(
                ("confirm_", "bed_clear", "material_checked", "accept_", "cancel_")
            )
        )
        assert value.get("background", True)
    assert all(k in guide for k in tools)
    assert "180 秒" in guide and "回执" in guide


def test_docs_links_and_tables_and_brand():
    for p in DOC.rglob("*.md"):
        contents = p.read_text("utf-8-sig")
        assert "slicer_studio" in contents
        for text in (
            "两个服务",
            "anycubic_slicer_next",
            "bambu_studio",
            "原服务",
            "服务 + ",
            "组合安装版",
            "前台发送",
        ):
            assert text not in contents, (p.name, text)
        width = None
        for line in contents.splitlines():
            if not line.startswith("|"):
                width = None
                continue
            width = width or line.count("|")
            assert line.count("|") == width, line
        for ref in re.findall(r"\]\(([^)]+)\)", contents):
            assert (p.parent / ref).is_file()
    page = (DOC / "使用说明.html").read_text("utf-8-sig")
    assert (
        "slicer_studio" in page
        and "使用说明" in page
        and "http:" not in page
        and "https:" not in page
    )
    assert "<script" not in page.lower()
    for ref in re.findall(r'href="([^"#]+)"', page):
        assert (DOC / ref).is_file(), ref
