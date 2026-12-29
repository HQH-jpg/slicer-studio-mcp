"""Distinguish official submit receipts from independent device evidence."""

import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401


@pytest.mark.parametrize("matches", [True, False])
def test_unknown_receipt_never_retried_and_can_be_verified_by_origin(request, matches):
    ports, files = request.getfixturevalue("harness")
    rx = api().Router(BOTH)
    p = ports[B]
    p.match = matches
    p.status = "unknown"
    args = preview(rx, files, B, "status-01")
    receipt = rx.call("send_print", args)
    assert receipt["submitted"] is None and receipt["state"] == "unknown"
    base = {"brand": B, "request_id": args["request_id"]}
    result = rx.call(
        "get_printer_status", {**base, "printer_name": args["printer_name"]}
    )
    assert result["task_matches"] is matches
    checked = rx.call("get_print_status", base)
    assert checked["state"] == "unknown"
    assert checked["device_verified"] is matches
    if matches:
        assert (
            checked["submitted"] is True
            and checked["device_evidence"]["matched_printing_at"] > 0
        )
        assert "禁止重发" in checked["next_step"]
    else:
        assert checked["submitted"] is None and "device_evidence" not in checked
    rx.call("send_print", args)
    assert p.calls.count("send") == 1
