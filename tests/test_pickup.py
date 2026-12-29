"""Project planning never accesses a printer or schedules a background task."""

from copy import deepcopy
from datetime import datetime

import pytest

from studio import Fault, Router

BASE = {
    "project": "笔筒",
    "as_of": "2026-12-29T19:30:00+08:00",
    "pickup_at": "2026-12-30T08:00:00+08:00",
    "margin_minutes": 20,
    "cooldown_minutes": 10,
    "parts": [{"name": "笔筒", "required": 12, "accepted": 10}],
    "runs": [
        {
            "run": "A",
            "brand": "anycubic",
            "printer": "Kobra 4",
            "seconds": 13923,
            "makes": {"笔筒": 1},
        },
        {
            "run": "B",
            "brand": "bambu",
            "printer": "H2D",
            "seconds": 17904,
            "makes": {"笔筒": 1},
        },
    ],
}


def test_pickup_two_brands():
    router = Router()
    definition = router.tools["plan_pickup"]
    assert (
        definition.annotations.readOnlyHint and not definition.annotations.openWorldHint
    )
    value = router.call("plan_pickup", deepcopy(BASE))
    assert (
        value["feasible"] and not value["submitted"] and not value["automation_created"]
    )
    assert value["counts"][0]["remaining"] == 2 and value["counts"][0]["unplanned"] == 0
    assert value["counts"][0]["accepted"] == 10
    assert [(p["run"], p["start_at"][11:16]) for p in value["schedule"]] == [
        ("B", "02:31"),
        ("A", "03:37"),
    ]
    assert all(row["collect_by"] == BASE["pickup_at"] for row in value["schedule"])


def test_same_machine_requires_manual_turnover():
    plan = deepcopy(BASE)
    plan.update(turnover_minutes=15)
    plan["runs"][1].update(brand="anycubic", printer="Kobra 4")
    result = Router().call("plan_pickup", plan)
    a, b = result["schedule"]
    assert a["run"] == "A" and b["run"] == "B" and b["manual_change_required"]
    assert (
        datetime.fromisoformat(b["start_at"]) - datetime.fromisoformat(a["collect_by"])
    ).total_seconds() == 900
    assert a["start_at"].startswith("2026-12-29T21:53")


def test_holds_quantity_and_busy_printers():
    plan = deepcopy(BASE)
    plan["parts"][0].update(pending=1)
    with pytest.raises(Fault):
        Router().call("plan_pickup", plan)
    plan["runs"].pop()
    plan["runs"][0]["available_at"] = "2026-12-30T05:00:00+08:00"
    result = Router().call("plan_pickup", plan)
    assert not result["feasible"] and result["counts"][0]["remaining"] == 2
    assert result["schedule"][0]["late_minutes"] == 83


def test_checked_plate_time(monkeypatch):
    router = Router()
    original = deepcopy(BASE)
    run = original["runs"][1]
    run.pop("seconds")
    run.update(job_id="20261229-121011-0000000001", plate=2)

    def read(brand, op, args, check):
        assert (
            brand == "bambu" and op == "get_job" and args == {"job_id": run["job_id"]}
        )
        return {
            "state": "completed",
            "job_id": run["job_id"],
            "plates": [{"plate": 1, "seconds": 10}, {"plate": 2, "seconds": 17904}],
        }

    monkeypatch.setattr(router, "_route", read)
    assert (
        router.call("plan_pickup", original)["schedule"][0]["duration_source"]
        == "get_job"
    )
    run["plate"] = 3
    with pytest.raises(Fault):
        router.call("plan_pickup", original)


def test_late_pickup_and_first_run_delay_propagate():
    x = deepcopy(BASE)
    x["runs"][0]["available_at"] = "2026-12-30T05:00:00+08:00"
    value = Router().call("plan_pickup", x)
    assert (
        not value["feasible"] and value["latest_collection_forecast"][11:16] == "09:23"
    )
    slow, fast = value["schedule"]
    assert slow["late_minutes"] == 0 and fast["late_minutes"] == 83
    assert fast["expected_finish"][11:19] == "08:52:03"
    assert fast["forecast_collect_at"][11:16] == "09:23"
    x["runs"][1].update(brand="anycubic", printer="Kobra 4")
    result = Router().call("plan_pickup", x)
    a, b = result["schedule"]
    assert b["late_minutes"] == a["late_minutes"] > 0
    assert b["projected_start_at"][11:16] == "09:33"
    assert b["forecast_collect_at"][11:16] == "15:02"


def test_not_before_second_run_and_time_validation():
    x = deepcopy(BASE)
    x["runs"][1].update(
        brand="anycubic", printer="Kobra 4", available_at="2026-12-30T04:00:00+08:00"
    )
    a, b = Router().call("plan_pickup", x)["schedule"]
    assert a["late_minutes"] == 0 and b["late_minutes"] == 89
    x["pickup_at"] = "2026-12-30T08:00:00+08:75"
    with pytest.raises(Fault):
        Router().call("plan_pickup", x)


@pytest.mark.parametrize(
    "bad",
    [
        "duplicate",
        "naive",
        "zero",
        "missing",
        "repeat",
        "brand",
        "unsafe",
        "old",
        "name",
    ],
)
def test_bad_data(bad):
    x = deepcopy(BASE)
    if bad == "duplicate":
        x["runs"][1]["run"] = "A"
    if bad == "naive":
        x["pickup_at"] = "2026-12-30T08:00"
    if bad == "zero":
        x["runs"][0]["seconds"] = 0
    if bad == "missing":
        x["runs"][0]["makes"] = {"unknown": 1}
    if bad == "repeat":
        x["runs"][1]["printer"] = "Kobra 4"
    if bad == "brand":
        x["runs"][0]["brand"] = "auto"
    if bad == "unsafe":
        x["confirm_send"] = True
    if bad == "old":
        x["pickup_at"] = "2020-01-01T08:00:00+08:00"
    if bad == "name":
        x["parts"][0]["name"] = "  "
    with pytest.raises(Fault):
        Router().call("plan_pickup", x)
