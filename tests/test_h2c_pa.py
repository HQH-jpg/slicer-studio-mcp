"""Local H2C PA preflight regressions. All I/O uses a temporary synthetic port."""

from copy import deepcopy
from types import SimpleNamespace

import bs_send as sd
import pytest
from test_merge import BOTH, B, api, harness, preview  # noqa: F401
from test_studio_h2 import HOT, UNLOAD, review

H2C = "Bambu Lab H2C"
DOOR = "confirm_door_closed"
LOADED = "confirm_h2c_left_pa_loaded"
ACCEPT = "accept_h2c_pa_softening"
CHECKS = [DOOR, LOADED, ACCEPT]
TIMES = ["door_closed_checked_at", "left_pa_checked_at"]
NOW = 1_800_000_000


def pa_review():
    frame, record = review("PA", "left", "Ext")
    record["machine"] = H2C
    record["slice"].update(model=H2C, extruders=[1])
    frame.update(model_label=H2C + " 0.4/0.4mm", warnings=[HOT, UNLOAD])
    frame["cards"][0]["color_mismatch"] = False
    return frame, record


def test_exact_h2c_messages_only():
    frame, record = pa_review()
    for notices, required in (
        ([HOT, UNLOAD], CHECKS),
        ([UNLOAD, HOT], CHECKS),
        ([HOT], [DOOR]),
    ):
        result = sd.normalize(dict(frame, warnings=notices), record)
        assert result["state"] == "ready" and not result["blockers"]
        assert result["warning_ack_required"] == required
        assert result["warnings"] == notices
    for notices in (
        [UNLOAD],
        [HOT, HOT],
        [HOT, UNLOAD, UNLOAD],
        [HOT, UNLOAD, "其他提示"],
        [HOT, UNLOAD + "请注意"],
        [HOT, UNLOAD.replace("左", "右")],
        [HOT.replace("PA", "PPS-CF"), UNLOAD],
    ):
        result = sd.normalize(dict(frame, warnings=notices), record)
        assert result["state"] == "needs_review" and result["blockers"]
        assert not result.get("warning_ack_required")


def test_other_slice_or_mapping_is_not_authorized():
    for changes in (
        {"model": "Bambu Lab H2D"},
        {"bed_type": "High Temp Plate"},
        {"nozzles_mm": [0.6, 0.4]},
        {"filament_map": [2]},
        {"extruders": [2]},
        {"extruders": []},
        {"used_materials": [{"type": "PA", "id": "1"}, {"type": "PA", "id": "2"}]},
        {"used_materials": [{"type": "PA-CF", "id": "1"}]},
    ):
        frame, record = pa_review()
        record["slice"].update(changes)
        if "bed_type" in changes:
            frame["bed"] = "高温打印板"
        if "nozzles_mm" in changes:
            frame["model_label"] = H2C + " 0.6/0.4mm"
        assert sd.normalize(frame, record)["state"] == "needs_review"
    for field, value in (
        ("material", "PA-CF"),
        ("side", "right"),
        ("mapping", "A1"),
        ("warning", True),
        ("color_mismatch", True),
        ("color_mismatch", None),
    ):
        frame, record = pa_review()
        frame["cards"][0][field] = value
        assert sd.normalize(frame, record)["state"] == "needs_review"


@pytest.fixture
def pa_setup(request, monkeypatch):
    ports, files = request.getfixturevalue("harness")
    port = ports[B]
    port.frame, record = pa_review()
    monkeypatch.setattr(
        sd, "source_summary", lambda path: (deepcopy(record["slice"]), H2C)
    )
    monkeypatch.setattr(
        sd, "time", SimpleNamespace(**{**vars(sd.time), "time": lambda: NOW})
    )
    return api().Router(BOTH), port, files


def confirmed(router, files):
    args = preview(router, files, B, "pa-check-01")
    args.update(dict.fromkeys(CHECKS, True))
    args.update(dict.fromkeys(TIMES, NOW))
    return args


def test_pa_requires_complete_fresh_evidence_before_preflight(pa_setup):
    router, port, files = pa_setup
    args = confirmed(router, files)
    for key in CHECKS + TIMES:
        with pytest.raises(api().Fault):
            router.call("send_print", {k: v for k, v in args.items() if k != key})
        for value in (
            [False] if key in CHECKS else [NOW - 121, NOW + 1, True, NOW - 0.5]
        ):
            with pytest.raises(api().Fault):
                router.call("send_print", {**args, key: value})
    with pytest.raises(api().Fault):
        router.call("send_print", dict(args, cancel_after_send=True))
    assert "workbench_open" not in port.calls and not port.sent


def test_pa_confirmations_are_per_request_and_send_once(pa_setup):
    router, port, files = pa_setup
    args = confirmed(router, files)
    args.update(dict.fromkeys(TIMES, NOW - 120))
    result = router.call("send_print", args)
    assert result["state"] == "official_success"
    assert result["acknowledged_warnings"] == CHECKS
    assert not result["device_verified"]
    assert router.call("send_print", args)["submitted"]
    other = preview(router, files, B, "pa-check-02")
    with pytest.raises(api().Fault):
        router.call("send_print", other)
    assert port.calls.count("send") == 1 and "workbench_stop" not in port.calls


@pytest.mark.parametrize("key", TIMES)
def test_recheck_both_timestamps_after_device_preflight(pa_setup, monkeypatch, key):
    router, port, files = pa_setup
    args = confirmed(router, files)
    args[key] = NOW - 120
    monkeypatch.setattr(sd.time, "time", lambda: NOW + int("expand" in port.calls))
    with pytest.raises(api().Fault):
        router.call("send_print", args)
    assert "expand" in port.calls and not port.sent


def test_recheck_original_material_and_color_before_sending(pa_setup):
    router, port, files = pa_setup
    args = confirmed(router, files)
    port.frame["cards"][0]["color_mismatch"] = True
    with pytest.raises(api().Fault):
        router.call("send_print", dict(args, accept_color_difference=True))
    assert "expand" in port.calls and not port.sent


def test_pa_door_only_does_not_grant_softening_ack(pa_setup):
    router, port, files = pa_setup
    port.frame["warnings"] = [HOT]
    args = confirmed(router, files)
    with pytest.raises(api().Fault):
        router.call("send_print", args)
    assert not port.sent
    for key in (LOADED, ACCEPT, "left_pa_checked_at"):
        args.pop(key)
    assert router.call("send_print", args)["acknowledged_warnings"] == [DOOR]
    assert port.calls.count("send") == 1
