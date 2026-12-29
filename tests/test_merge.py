"""Offline acceptance. Every actual send/stop boundary is replaced by a synthetic port."""

import json
from copy import deepcopy
import pytest
import ac_fixture as ac
import bb_fixture as bb

A = "anycubic"
B = "bambu"
BOTH = (A, B)


def api():
    import studio

    return studio


def test_one_session_22_shared_and_two_unique():
    studio = api()
    import sn_server, bs_server

    assert studio.SERVER == "slicer_studio"
    merged = studio.Router(BOTH)
    assert set(merged.tools) == set(sn_server.TOOLS) | set(bs_server.TOOLS) | {
        "plan_pickup"
    }
    assert len(merged.tools) == 24
    assert len(studio.Router((A,)).tools) == 22
    assert len(studio.Router((B,)).tools) == 24
    for name, tool in merged.tools.items():
        schema = tool.inputSchema
        assert not schema["additionalProperties"]
        assert ("brand" in schema["required"]) == (
            name
            not in ("slicer_status", "list_jobs", "list_print_requests", "plan_pickup")
        )
        if name in ("send_print", "cancel_print"):
            assert (
                tool.annotations.destructiveHint and not tool.annotations.readOnlyHint
            )
    assert (
        merged.tools["prepare_print"].inputSchema["properties"]["background"]["default"]
        is True
    )
    assert merged.tools["get_print_review"].inputSchema["properties"]["brand"][
        "enum"
    ] == [B]
    assert (
        "nozzle_side"
        not in studio.Router((A,)).tools["slice_model"].inputSchema["properties"]
    )


@pytest.mark.parametrize(
    "name,data",
    [
        ("get_job", {"job_id": "abc-abc"}),
        ("list_printers", {"request_id": "abc-abc"}),
        ("prepare_print", {"request_id": "abc-abc", "brand": A, "background": False}),
        ("send_print", {"brand": "auto", "request_id": "abc-abc"}),
        ("get_print_review", {"brand": A, "request_id": "abc-abc"}),
        ("list_jobs", {"brand": "farm"}),
        ("list_jobs", {"limit": True}),
        ("slice_model", {"brand": A, "nozzle_side": "left", "models": ["x.stl"]}),
        (
            "set_filament_slot",
            {
                "brand": A,
                "request_id": "test-abc",
                "printer_name": "fixture",
                "material_index": 1,
                "material": "PLA",
                "slot": "A2",
            },
        ),
        ("unknown_tool", {"brand": A}),
    ],
)
def test_invalid_before_dispatch(name, data, monkeypatch):
    mod = api()
    import sn_server, bs_server

    def forbidden(*args, **kwargs):
        pytest.fail("invalid call crossed adapter boundary")

    monkeypatch.setattr(sn_server, "dispatch", forbidden)
    monkeypatch.setattr(bs_server, "dispatch", forbidden)
    with pytest.raises(mod.Fault):
        mod.Router(BOTH).call(name, data)


def test_merged_history_limit_brand_and_unchanged_job_ids(tmp_path):
    mod = api()
    for d, past in [
        ("ac", "20261220-121011-0000000001"),
        ("bb", "20261223-121011-0000000001"),
    ]:
        folder = tmp_path / d / "Jobs" / past
        folder.mkdir(parents=True)
        (folder / "result.json").write_text(
            json.dumps(
                {"job_id": past, "state": "completed", "created": 1 if d == "ac" else 2}
            )
        )
    route = mod.Router(BOTH)
    assert [r["brand"] for r in route.call("list_jobs", {})["items"]] == [B, A]
    assert len(route.call("list_jobs", {"limit": 1})["items"]) == 1
    assert route.call("list_jobs", {"brand": A})["items"][0]["job_id"].startswith(
        "20261220"
    )
    assert (
        route.call("get_job", {"brand": B, "job_id": "20261223-121011-0000000001"})[
            "brand"
        ]
        == B
    )


def test_workbench_lists_real_nonconsecutive_plate_numbers_without_raw_toolpaths(
    tmp_path,
):
    mod = api()
    code = "20261220-121011-0000000001"
    for d in ["ac", "bb"]:
        folder = tmp_path / d / "Jobs" / code
        folder.mkdir(parents=True)
        (folder / "result.json").write_text(
            json.dumps(
                {
                    "job_id": code,
                    "state": "completed",
                    "presets": {"machine": "K test", "filament": "PLA"},
                    "settings": {"layer_height": 0.2},
                    "plates": [
                        {"plate": 3, "file": "hidden"},
                        {"plate": 7, "file": "hidden"},
                    ],
                }
            )
        )
    rows = mod.Router(BOTH).call("list_jobs", {})["items"]
    assert len(rows) == 2
    for item in rows:
        assert item["plate_numbers"] == [3, 7]
        assert item["presets"]["machine"] == "K test"
        assert item["settings"]["layer_height"] == 0.2
        assert "hidden" not in str(item)


@pytest.fixture
def harness(tmp_path, monkeypatch):
    import sn_send, sn_control, bs_send, bs_control

    any_port = ac.TestDesktopPort()
    bam_port = bb.Fake()
    ac.mock_monitor(any_port, monkeypatch)
    for module in [sn_send, sn_control, bs_send, bs_control]:
        monkeypatch.setattr(module, "need_exe", lambda: tmp_path / "dummy.exe")
    monkeypatch.setattr(sn_send, "new_stem", lambda: ac.STEM)
    monkeypatch.setattr(bs_send, "new_stem", lambda: bb.STEM)
    monkeypatch.setattr(
        bs_send, "source_summary", lambda path: (deepcopy(bb.SLICE), bb.MACHINE)
    )
    monkeypatch.setattr(sn_send, "DesktopPort", lambda: any_port)
    monkeypatch.setattr(bs_send, "DesktopPort", lambda: bam_port)

    def no_native(*args, **kwargs):
        pytest.fail("No native calls in simulations")

    import sn_background, bs_background

    for m in [sn_background, bs_background]:
        monkeypatch.setattr(m, "start_preview", no_native)
        monkeypatch.setattr(m, "run_helper", no_native)
    gcode = ac.gcode.__wrapped__(tmp_path)
    package = tmp_path / "test.gcode.3mf"
    package.write_bytes(b"fixture")
    return {A: any_port, B: bam_port}, {A: str(gcode), B: str(package)}


def preview(router, files, brand, request_id):
    receipt = router.call(
        "prepare_print",
        dict(brand=brand, request_id=request_id, gcode_path=files[brand]),
    )
    assert (
        receipt["state"] == "ready"
        and receipt["brand"] == brand
        and receipt["background"] is True
    )
    return dict(
        brand=brand,
        request_id=request_id,
        review_id=receipt["review_id"],
        printer_name=receipt["printer_name"],
        confirm_send=True,
        bed_clear=True,
        material_checked=True,
    )


@pytest.mark.parametrize("brand", BOTH)
@pytest.mark.parametrize("autostop", [False, True])
def test_silent_cycle_exactly_one_and_separate_cancel(harness, brand, autostop):
    services, files = harness
    route = api().Router(BOTH)
    args = preview(route, files, brand, "job-00002")
    for flag in ("bed_clear", "material_checked", "confirm_send"):
        with pytest.raises(api().Fault):
            route.call("send_print", {**args, flag: False})
    args["cancel_after_send"] = autostop
    first = route.call("send_print", args)
    assert first["submitted"] and first["brand"] == brand
    if not autostop:
        assert first["state"] == "official_success"
        with pytest.raises(api().Fault):
            route.call(
                "cancel_print",
                dict(
                    brand=brand,
                    request_id=args["request_id"],
                    printer_name="wrong",
                    confirm_cancel=True,
                ),
            )
        first = route.call(
            "cancel_print",
            dict(
                brand=brand,
                request_id=args["request_id"],
                printer_name=args["printer_name"],
                confirm_cancel=True,
            ),
        )
    assert first["state"] == "cancelled" and first["cancellation"]["verified"] is True
    assert route.call("send_print", args)["state"] == "cancelled"
    assert services[A].submits == (1 if brand == A else 0)
    assert services[B].calls.count("send") == (1 if brand == B else 0)
    if brand == A:
        assert services[A].stop_clicks == 1 and services[A].background
    else:
        assert services[B].calls.count("workbench_stop") == 1
    row = route.call("list_print_requests", {})["items"][0]
    assert row["brand"] == brand and row["state"] == "cancelled"


@pytest.mark.parametrize("brand", BOTH)
def test_busy_even_for_normal_send_never_invokes(harness, brand, monkeypatch):
    mod = api()
    route = mod.Router(BOTH)
    services, files = harness
    args = preview(route, files, brand, "test-busy-001")
    if brand == A:
        ac.mock_monitor(services[A], monkeypatch, busy=True)
    else:
        services[B].busy = True
    with pytest.raises(mod.Fault, match="空闲"):
        route.call("send_print", args)
    assert not services[A].submits and not services[B].sent


def test_cross_brand_request_does_not_fall_through(harness):
    services, files = harness
    mod = api()
    route = mod.Router(BOTH)
    args = preview(route, files, A, "test-unique")
    with pytest.raises(mod.Fault, match="另一品牌|其他品牌"):
        route.call(
            "prepare_print",
            dict(brand=B, request_id="test-unique", gcode_path=files[B]),
        )
    with pytest.raises(mod.Fault):
        route.call("send_print", {**args, "brand": B})
    assert not services[A].submits and not services[B].sent
