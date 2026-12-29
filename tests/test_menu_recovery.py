import bb_fixture as bb
import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401


@pytest.mark.parametrize(
    "case", ["recovers", "blank", "down", "duplicate", "stale", "unknown", "changed"]
)
def test_bounded_printer_menu(request, monkeypatch, case):
    ports, files = request.getfixturevalue("harness")
    p = ports[B]
    r = api().Router(BOTH)
    args = preview(r, files, B, "menu-fail-007")
    orig = p.perform
    trace = []

    def port(rec, op, **kw):
        trace.append(op)
        if op == "expand":
            if case == "duplicate":
                return {
                    "ok": True,
                    "phase": "choices",
                    "devices": [bb.TARGET, bb.TARGET],
                }
            if case == "stale":
                return {"ok": True, "phase": "choices", "devices": ["Other"]}
            if case == "unknown":
                return {"ok": False, "reason": "modal_open"}
            if case == "down" or trace.count("expand") == 1:
                if case == "blank":
                    return {"ok": True, "phase": "choices", "devices": []}
                return {"ok": False, "reason": "no_printer_menu"}
        if op == "slots":
            assert (
                kw["index"] == 1
                and kw["printer"] == bb.TARGET
                and kw["task"] == bb.STEM + ".gcode"
            )
            if case == "changed":
                p.frame["stamp"] = "new"
        return orig(rec, op, **kw)

    monkeypatch.setattr(p, "perform", port)
    if case in ("recovers", "blank"):
        assert r.call("send_print", args)["state"] == "official_success"
        assert trace.count("send") == 1
    else:
        with pytest.raises(api().Fault):
            r.call("send_print", args)
        assert "send" not in trace
    if case in ("duplicate", "stale", "unknown"):
        assert "slots" not in trace and trace.count("expand") == 1
    else:
        assert trace.count("slots") == 1 and trace.count("expand") <= 2
    assert not {"choose", "set_slot"}.intersection(trace)
