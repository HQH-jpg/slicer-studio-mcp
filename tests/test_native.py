import json
from conftest import ROOT


def test_local_wpf_fixture_exercises_native_submit_and_receipt():
    """The only target is an inert WPF button in this test's isolated desktop."""
    import secrets

    from sn_background import run_helper

    fixture = ROOT / "build/local-fixture/SlicerNextDesktop.exe"
    assert fixture.is_file()
    raw = run_helper(
        fixture, "SN" + secrets.token_hex(6).upper(), b"{}", timeout=45, create=True
    )
    info = json.loads(raw)
    assert "error" not in info, info
    assert info["before"] == 0 and info["total"] == 1
    assert info["wrong_target"] and info["stale"] and info["bad_ack"]
    assert info["receipt"] == "official_success"
    assert info["dialog_changed"] and info["failure"] == "official_failure"
    assert info["waiting"] == "operator_needed" and info["progress"] == "sending"
    assert info["wrong_task_blocked"] and info["correct_task"]
    assert (
        info["end_count"] == 1
        and info["confirm_count"] == 1
        and info["cancel_result"] == "stop_confirmed"
    )
