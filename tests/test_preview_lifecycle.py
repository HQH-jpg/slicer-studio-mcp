"""Offline only. Reopening must never grant permission to send."""

import time

import bb_fixture as bb
import bs_send as sd
import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401


def lost(ports_and_files, monkeypatch):
    ports, files = ports_and_files
    p = ports[B]
    router = api().Router(BOTH)
    send = preview(router, files, B, "lostwin-001")
    q = {"brand": B, "request_id": send["request_id"]}
    args = dict(**q, gcode_path=files[B])
    p.frame = {"ok": False, "reason": "not_running"}
    stale = router.call("get_print_status", q)
    assert stale["submitted"] is False and "review_id" not in stale
    assert stale["task_name"] == bb.STEM + ".gcode"
    assert router.call("prepare_print", args)["reason"] == "not_running"
    started = []

    def new(exe, file, background):
        assert background and file.name == bb.STEM + ".gcode.3mf"
        started.append(file.name)
        p.frame = bb.ready()
        return 6789

    monkeypatch.setattr(p, "start", new)
    return router, dict(**args, confirm_unsent_and_reopen=True), send, started, p


def test_same_request_reopens_once_and_revokes_previous_review(request, monkeypatch):
    r, args, send, started, p = lost(request.getfixturevalue("harness"), monkeypatch)
    new = r.call("prepare_print", args)
    assert new["request_id"] == args["request_id"]
    assert new["review_id"] != send["review_id"]
    assert new["state"] == "ready" and not new["submitted"]
    with pytest.raises(api().Fault):
        r.call("send_print", send)
    with pytest.raises(api().Fault):
        r.call("prepare_print", args)
    assert len(started) == 1 and "send" not in p.calls


@pytest.mark.parametrize(
    "case", ["attempted", "unknown", "new", "modified", "different_app", "busy", "live"]
)
def test_reopen_never_falls_back_on_ambiguous_evidence(request, monkeypatch, case):
    r, args, _, started, p = lost(request.getfixturevalue("harness"), monkeypatch)
    rec = sd.load_record(args["request_id"])
    if case == "unknown":
        sd.save_record(dict(rec, state="unknown", attempted_at=1))
        assert r.call("prepare_print", args)["submitted"] is None
    else:
        if case == "new":
            args["request_id"] = "new-not-allowed"
        elif case == "attempted":
            sd.save_record(dict(rec, attempted_at=1))
        elif case == "modified":
            sd.payload_file(rec).write_bytes(b"other")
        elif case == "live":
            p.frame = bb.ready()
        else:
            p.frame["reason"] = case
        with pytest.raises(api().Fault):
            r.call("prepare_print", args)
    assert not started and not p.sent


def test_refresh_short_review_is_explicit_and_not_a_send(request):
    ports, files = request.getfixturevalue("harness")
    r = api().Router(BOTH)
    send = preview(r, files, B, "refresh-001")
    q = {"brand": B, "request_id": send["request_id"]}
    assert r.call("get_print_status", q)["review_id"] == send["review_id"]
    rec = sd.load_record(q["request_id"])
    sd.save_record(dict(rec, expires=time.time() + 60))
    new = r.call("get_print_status", q)
    assert 120 < new["expires_in"] <= 180 and new["review_id"] != send["review_id"]
    with pytest.raises(api().Fault):
        r.call("send_print", send)
    assert not ports[B].sent
