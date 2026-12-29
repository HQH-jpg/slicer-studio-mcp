"""Regressions for localized official review data. Never opens a printer or user request."""

from copy import deepcopy

import bb_fixture as bb
import bs_catalog as catalog
import bs_send as sender
import pytest
from bs_config import Problem
from test_merge import (
    BOTH,
    B,
    api,
    harness,  # noqa: F401
    preview,
)

LONG = "Smooth PEI Plate / High Temp Plate"
HIGH = "High Temp Plate"
BEND = "PETG-CF在AMS-A中需谨慎使用，因为容易断在工具头上方的弯折铁氟龙料管里。"
HOT = "[ PA ] 需要在高温环境下打印。若门尚未关闭，请关上门。"
UNLOAD = "左挤出机中已存在的耗材可能会软化，请退料。"


def model(blocked=""):
    cat = catalog.Catalog.__new__(catalog.Catalog)
    cat.models = {
        bb.MACHINE: {
            "model_id": "TEST",
            "default_bed_type": "Textured PEI Plate",
            "not_support_bed_type": blocked,
        }
    }
    return cat


def review(mat="PETG-CF", side="right", slot="A2"):
    frame = bb.ready()
    frame["cards"][0].update(material=mat, side=side, mapping=slot)
    data = deepcopy(bb.SLICE)
    data.update(
        used_materials=[{"id": "1", "type": mat}],
        filament_map=[1 if side == "left" else 2],
    )
    return frame, {"stem": bb.STEM, "machine": bb.MACHINE, "slice": data}


@pytest.mark.parametrize("label", [HIGH, LONG])
def test_bed_alias_checked_on_both_sides(label):
    printer = {"printer_model": bb.MACHINE}
    assert label in catalog.BED_TYPES
    assert model("Cool Plate").bed(printer, label) == HIGH
    for bad in (HIGH, LONG, "Cool Plate;" + LONG + ";Engineering Plate"):
        with pytest.raises(Problem):
            model(bad).bed(printer, label)
    for bad in ["Cool Plate", "High Temp Plate fake", "3D Effect Plate", "Smooth PEI"]:
        with pytest.raises(Problem):
            model("Cool Plate").bed(printer, bad)
    frame, rec = review("PPS-CF", "left", "Ext")
    rec["slice"]["bed_type"] = label
    for name in ["光面PEI打印板", "光面 PEI 打印板 / 高温打印板", "高温打印板"]:
        frame["bed"] = name
        assert sender.normalize(frame, rec)["state"] == "ready"
    for name in ["纹理PEI打印板", "高温打印板坏", "工程材料打印板"]:
        frame["bed"] = name
        assert sender.normalize(frame, rec)["state"] == "needs_review"


def test_pa_is_read_but_requires_human_resolution():
    frame, rec = review("PA", "left", "Ext")
    rec["machine"] = "Bambu Lab H2C"
    frame.update(model_label=rec["machine"] + " 0.4/0.4mm", warnings=[HOT, UNLOAD])
    res = sender.normalize(frame, rec)
    assert res["materials"] == ["PA Ext"] and res["blockers"] == [HOT, UNLOAD]
    assert res["state"] == "needs_review" and not res.get("warning_ack_required")
    assert "退料" in res["review_hint"] and "前台" in res["review_hint"]
    frame.update(warnings=[])
    assert sender.normalize(frame, rec)["state"] == "ready"
    frame["cards"][0]["side"] = "right"
    assert sender.normalize(frame, rec)["state"] == "needs_review"


def test_petg_cf_requires_exact_message_machine_card_and_ams():
    frame, rec = review()
    frame["warnings"] = [BEND]
    status = sender.normalize(frame, rec)
    assert status["warning_ack_required"] == ["accept_petg_cf_ams_a_bend"]
    assert status["warnings"] == [BEND] and not status["blockers"]
    for notices in [
        [BEND, UNLOAD],
        [BEND + "!"],
        [BEND.replace("AMS-A", "AMS-B")],
        [HOT],
        [UNLOAD],
        [BEND, BEND],
    ]:
        frame.update(warnings=notices)
        assert sender.normalize(frame, rec)["state"] == "needs_review"
    for mat, slot in [
        ("PETG", "A2"),
        ("PA", "A2"),
        ("PETG-CF", "B2"),
        ("PETG-CF", "Ext"),
        ("PETG-CF", "A12"),
    ]:
        frame, rec = review(mat, "right", slot)
        frame.update(warnings=[BEND])
        assert sender.normalize(frame, rec)["state"] == "needs_review"


def test_slot_ellipsis_requires_verified_selection_and_never_unlocks_unknown():
    frame, _rec = review()
    card = frame["cards"][0]
    truncated = {
        "slot": 2,
        "label": "A2",
        "material": "PETG-...",
        "side": "right",
        "enabled": False,
    }
    same = sender.annotate_slots([truncated], card)[0]
    assert same["selected"] and same["mapped_material"] == "PETG-CF"
    assert same["material"] == "PETG-..." and not same["enabled"]
    for fixture in [
        dict(truncated, side="left"),
        dict(truncated, label="B2"),
        dict(truncated, material="PLA..."),
        dict(truncated, material="?"),
    ]:
        assert "mapped_material" not in sender.annotate_slots([fixture], card)[0]
    assert not any(
        "mapped_material" in v for v in sender.annotate_slots([truncated] * 2, card)
    )


def test_scoped_ack_is_mandatory_and_cannot_skip_other_gates(request, monkeypatch):
    services, files = request.getfixturevalue("harness")
    p = services[B]
    p.frame, rec = review()
    p.frame["warnings"] = [BEND]
    monkeypatch.setattr(
        sender, "source_summary", lambda path: (deepcopy(rec["slice"]), bb.MACHINE)
    )
    router = api().Router(BOTH)
    args = preview(router, files, B, "warn-001")
    with pytest.raises(api().Fault, match="AMS-A"):
        router.call("send_print", args)
    assert not p.sent
    args["accept_petg_cf_ams_a_bend"] = True
    with pytest.raises(api().Fault):
        router.call("send_print", dict(args, bed_clear=False))
    p.frame["warnings"].append(UNLOAD)
    with pytest.raises(api().Fault):
        router.call("send_print", args)
    assert not p.sent
    p.frame["warnings"] = [BEND]
    assert router.call("send_print", args)["state"] == "official_success"
    assert p.calls.count("send") == 1


def test_status_exposes_only_allowlisted_boolean_diagnostics(request):
    services, files = request.getfixturevalue("harness")
    port = services[B]
    original = port.perform

    def read(r, op, **kw):
        data = original(r, op, **kw)
        if op.startswith("workbench"):
            data.update(
                idle=False,
                idle_checks={
                    "pause_disabled": True,
                    "stop_disabled": False,
                    "other_title": "private",
                    "progress_100": "100%",
                    "online": 1,
                    "no_problem_text": True,
                },
            )
        return data

    port.perform = read
    router = api().Router(BOTH)
    args = preview(router, files, B, "diag-001")
    result = router.call(
        "get_printer_status",
        {k: args[k] for k in ("brand", "request_id", "printer_name")},
    )
    assert not result["idle"] and result["idle_basis"] == "unverified"
    assert result["idle_checks"] == {
        "pause_disabled": True,
        "stop_disabled": False,
        "no_problem_text": True,
    }
    assert "private" not in str(result) and not port.sent
