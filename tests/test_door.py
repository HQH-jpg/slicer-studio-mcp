import time
from copy import deepcopy

import bb_fixture as bb
import bs_send as sd
import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401
from test_studio_h2 import UNLOAD, review

NOTICE = "[ PPS-CF ] 需要在高温环境下打印。若门尚未关闭，请关上门。"


def test_only_this_door_notice_can_be_acknowledged():
    frame, rec = review("PPS-CF", "left", "Ext")
    rec["slice"]["bed_type"] = "High Temp Plate"
    frame.update(bed="光面PEI打印板", warnings=[NOTICE])
    v = sd.normalize(frame, rec)
    assert v["state"] == "ready" and "confirm_door_closed" in v["warning_ack_required"]
    for other in [
        [NOTICE, UNLOAD],
        [NOTICE.replace("PPS-CF", "PA")],
        [NOTICE + "!"],
        [UNLOAD],
    ]:
        frame["warnings"] = other
        assert sd.normalize(frame, rec)["state"] == "needs_review"
    frame.update(bed="纹理PEI打印板", warnings=[NOTICE])
    rec["slice"]["bed_type"] = "Textured PEI Plate"
    assert sd.normalize(frame, rec)["state"] == "needs_review"


def test_require_current_evidence_and_original_review(request, monkeypatch):
    services, files = request.getfixturevalue("harness")
    p = services[B]
    p.frame, rec = review("PPS-CF", "left", "Ext")
    rec["slice"]["bed_type"] = "High Temp Plate"
    p.frame.update(bed="光面 PEI 打印板 / 高温打印板", warnings=[NOTICE])
    monkeypatch.setattr(
        sd, "source_summary", lambda path: (deepcopy(rec["slice"]), bb.MACHINE)
    )
    r = api().Router(BOTH)
    args = preview(r, files, B, "warn-003")
    ts = int(time.time())
    for fields in [
        {},
        {"confirm_door_closed": True},
        {"confirm_door_closed": False, "door_closed_checked_at": ts},
        {"confirm_door_closed": True, "door_closed_checked_at": ts - 181},
        {"confirm_door_closed": True, "door_closed_checked_at": ts + 3600},
    ]:
        with pytest.raises(api().Fault, match="门"):
            r.call("send_print", {**args, **fields})
        assert not p.sent
    args.update(confirm_door_closed=True, door_closed_checked_at=ts)
    p.frame["warnings"].append(UNLOAD)
    with pytest.raises(api().Fault):
        r.call("send_print", args)
    assert not p.sent
    p.frame["warnings"] = [NOTICE]
    assert r.call("send_print", args)["state"] == "official_success" and p.sent
