"""Single-tenant tests on generated, local requests only."""

from copy import deepcopy

import bb_fixture as bb
import bs_send as sd
import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401
from test_studio_h2 import BEND, review


def modal(request, monkeypatch):
    ports, files = request.getfixturevalue("harness")
    p = ports[B]
    p.frame, rec = review()
    p.frame["warnings"] = [BEND]
    p.status = "operator_needed"
    monkeypatch.setattr(
        sd, "source_summary", lambda path: (deepcopy(rec["slice"]), bb.MACHINE)
    )
    r = api().Router(BOTH)
    args = preview(r, files, B, "follow-001")
    args[sd.BEND_ACK] = True
    out = r.call("send_print", args)
    assert out["state"] == "operator_needed" and out["submitted"] is None
    return p, r, {"brand": B, "request_id": args["request_id"]}


def test_modal_only_while_original_prompt_open(request, monkeypatch):
    p, r, args = modal(request, monkeypatch)
    orig = p.perform

    def port(record, op, **kw):
        if op in ("receipt", "followup_image"):
            assert kw["dialog"] == "876" and kw["printer"] == bb.TARGET
            if op == "receipt":
                return {
                    "ok": True,
                    "receipt": "operator_needed",
                    "followup": {"messages": [BEND], "buttons": ["确定", "取消"]},
                }
            return orig(record, "image")
        return orig(record, op, **kw)

    monkeypatch.setattr(p, "perform", port)
    before = sd.load_record(args["request_id"])
    assert r.call("get_print_status", args)["followup"]["messages"] == [BEND]
    assert r.call("get_print_review", dict(**args, view="followup")).startswith(
        b"\x89PNG"
    )
    assert before == sd.load_record(args["request_id"])
    assert p.calls.count("send") == 1
    for state in ["ready", "unknown", "cancelled", "official_success", "sending"]:
        sd.save_record(dict(before, state=state))
        with pytest.raises(api().Fault):
            r.call("get_print_review", dict(**args, view="followup"))
    assert p.calls.count("send") == 1
