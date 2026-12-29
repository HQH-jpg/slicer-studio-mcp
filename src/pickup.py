"""Deterministic, read-only project balance and backwards scheduling."""

import math
import re
from datetime import datetime, timedelta
from functools import lru_cache

from jsonschema import Draft202012Validator

from studio_common import Fault

NAME = "plan_pickup"
DESCRIPTION = (
    "按指定收菜或取件时间倒排打印项目。输入各零件需求、已验收、待核验数量和各机计划盘，"
    "每盘引用本品牌 job_id 与 plate，或给出估算秒数 seconds。按输入顺序安排同机盘次。"
    "返回各盘最晚启动、预计收件、缺件及超时，不会定时发机或创建自动化。所有时间须含日期和时区。"
)
LABEL = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "pattern": r"^\S(?:[^\r\n\t]*\S)?$",
}
POS = {"type": "integer", "minimum": 1, "maximum": 1000000}
COUNT = {"type": "integer", "minimum": 0, "maximum": 1000000}
TIME = {
    "type": "string",
    "maxLength": 40,
    "pattern": r"^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:[0-5]\d)$",
}
MINUTES = {"type": "integer", "minimum": 0, "maximum": 10080}


def obj(props, required):
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": props,
        "required": required,
    }


def rows(item, minimum=1):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": 256}


def schema(brands):
    part = obj(
        {
            "name": LABEL,
            "required": POS,
            "accepted": COUNT,
            "pending": {
                **COUNT,
                "description": "已在制、待验或回执未明，锁住数量，避免重复排盘。",
            },
        },
        ["name", "required", "accepted"],
    )
    run = obj(
        {
            "run": LABEL,
            "brand": {"type": "string", "enum": list(brands)},
            "printer": LABEL,
            "makes": {
                "type": "object",
                "minProperties": 1,
                "maxProperties": 128,
                "propertyNames": LABEL,
                "additionalProperties": POS,
            },
            "seconds": {"type": "integer", "minimum": 1, "maximum": 31622400},
            "job_id": {
                "type": "string",
                "pattern": r"^[0-9]{8}-[0-9]{6}-[A-Za-z0-9_-]{4,64}$",
            },
            "plate": {"type": "integer", "minimum": 1, "maximum": 999},
            "available_at": {
                **TIME,
                "description": "这一盘最早可开始的时刻。机器当前正忙时把预计可用时间填在该机第一盘。",
            },
        },
        ["run", "brand", "printer", "makes"],
    )
    run["oneOf"] = [
        {
            "required": ["seconds"],
            "not": {"anyOf": [{"required": ["job_id"]}, {"required": ["plate"]}]},
        },
        {"required": ["job_id", "plate"], "not": {"required": ["seconds"]}},
    ]
    return obj(
        {
            "project": LABEL,
            "pickup_at": {
                **TIME,
                "description": "收菜目标，例 2026-12-30T08:00:00+08:00。",
            },
            "as_of": {
                **TIME,
                "description": "仅用于指定计划基准或复演。省略使用当前时间。",
            },
            "margin_minutes": {
                **MINUTES,
                "default": 20,
                "description": "每盘预留波动时间。",
            },
            "cooldown_minutes": {
                **MINUTES,
                "default": 10,
                "description": "每盘预计冷却时间，按板材和实际情况调整。",
            },
            "turnover_minutes": {
                **MINUTES,
                "default": 10,
                "description": "同机两盘之间留给人工取件、清盘、复核的时间。",
            },
            "parts": rows(part),
            "runs": rows(run, 0),
        },
        ["project", "pickup_at", "parts", "runs"],
    )


@lru_cache(3)
def validator(brands):
    return Draft202012Validator(schema(brands))


def as_time(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None or abs(stamp.utcoffset()) > timedelta(hours=14):
            raise ValueError
        return stamp
    except (ValueError, OverflowError):
        raise Fault("收菜、计划基准和可用时间须含有效日期与时区。") from None


def duration(router, row, check):
    if "seconds" in row:
        return int(row["seconds"])
    request = {"job_id": row["job_id"]}
    if not router.validators[row["brand"], "get_job"].is_valid(request):
        raise Fault("切片编号格式无效。")
    job = router._route(row["brand"], "get_job", request, check)
    plates = [p for p in job.get("plates", []) if p.get("plate") == row["plate"]]
    if (
        job.get("job_id") != row["job_id"]
        or job.get("state") != "completed"
        or len(plates) != 1
    ):
        raise Fault("无法核实指定品牌、切片记录与源盘。")
    seconds = plates[0].get("seconds")
    if type(seconds) not in (float, int) or not 0 < seconds <= 31622400:
        raise Fault("原盘缺少有效时长，不能按层数或文件大小推算。")
    return math.ceil(seconds)


def plan(router, params, check=None):
    if not validator(router.brands).is_valid(params):
        raise Fault(
            "请核对项目、带时区的收菜时间、件数和盘次。每盘只能使用秒数或本品牌切片编号加源盘号。"
        )
    try:
        return _plan(router, params, check)
    except (ValueError, OverflowError):
        raise Fault("日期或排期超出可计算范围。") from None


def _plan(router, x, check):
    deadline = as_time(x["pickup_at"])
    base = as_time(x["as_of"]) if "as_of" in x else datetime.now(deadline.tzinfo)
    if deadline <= base:
        raise Fault("收菜目标已经过期，请指定下一次取件日期。")
    margin = int(x.get("margin_minutes", 20))
    cool = int(x.get("cooldown_minutes", 10))
    switch = int(x.get("turnover_minutes", 10))
    counts = {}
    for p in x["parts"]:
        k = p["name"].casefold()
        if k in counts:
            raise Fault("零件名称重复，请合并或明确区分版本。")
        good = int(p["accepted"])
        pending = int(p.get("pending", 0))
        need = max(0, int(p["required"]) - good)
        counts[k] = {
            **p,
            "accepted": good,
            "pending": pending,
            "remaining": need,
            "planned": 0,
            "unplanned": max(0, need - pending),
        }
    groups = {}
    runs = set()
    for row in x["runs"]:
        if check:
            check()
        run = row["run"].casefold()
        if run in runs:
            raise Fault("盘次重复，禁止重复计件。")
        runs.add(run)
        for name, n in row["makes"].items():
            p = counts.get(name.casefold())
            if not p or n > p["unplanned"]:
                raise Fault(
                    "盘次含未登记零件或超过待排数量，请先核实在制、待验和回执未明的数量。"
                )
            p["planned"] += int(n)
            p["unplanned"] -= int(n)
        key = re.sub(r"\s+", "", row["printer"]).casefold()
        batch = groups.setdefault(key, [])
        if batch and batch[0]["brand"] != row["brand"]:
            raise Fault("设备名称对应多个品牌，请使用唯一全名。")
        batch.append(
            {
                **row,
                "seconds": duration(router, row, check),
                "duration_source": "get_job" if "job_id" in row else "estimate",
            }
        )
    rows_out = []
    for batch in groups.values():
        target = deadline
        targets = []
        for i in reversed(range(len(batch))):
            row = batch[i]
            mins = math.ceil(row["seconds"] / 60)
            start = target.replace(second=0, microsecond=0) - timedelta(
                minutes=mins + margin + cool
            )
            targets.append((i, row, mins, start, target))
            target = start - timedelta(minutes=switch)
        # Propagate delays forward on this machine only. Never assume a second
        # plate can start before the first has cooled and been removed.
        available = base
        for i, row, mins, start, target in reversed(targets):
            if "available_at" in row:
                available = max(available, as_time(row["available_at"]))
            late = max(0, math.ceil((available - start).total_seconds() / 60))
            projected = start + timedelta(minutes=late)
            expected = projected + timedelta(seconds=row["seconds"])
            forecast = projected + timedelta(minutes=mins + margin + cool)
            rows_out.append(
                {
                    **row,
                    "start_at": start.isoformat(),
                    "projected_start_at": projected.isoformat(),
                    "expected_finish": expected.isoformat(),
                    "collect_by": target.isoformat(),
                    "forecast_collect_at": forecast.isoformat(),
                    "rounded_print_minutes": mins,
                    "manual_change_required": i > 0,
                    "late_minutes": late,
                }
            )
            available = forecast + timedelta(minutes=switch)
    rows_out.sort(key=lambda a: a["start_at"])
    outstanding = any(p["unplanned"] for p in counts.values())
    pending = any(p["pending"] for p in counts.values())
    time_ok = not any(r["late_minutes"] for r in rows_out)
    return {
        "project": x["project"],
        "pickup_at": deadline.isoformat(),
        "as_of": base.isoformat(timespec="seconds"),
        "margin_minutes": margin,
        "cooldown_minutes": cool,
        "turnover_minutes": switch,
        "counts": list(counts.values()),
        "schedule": rows_out,
        "latest_collection_forecast": max(
            (r["forecast_collect_at"] for r in rows_out), default=None
        ),
        "timing_possible": time_ok,
        "needs_recheck": pending,
        "feasible": time_ok and not outstanding and not pending,
        "submitted": False,
        "automation_created": False,
        "note": "按盘向上取整到分钟，时间为计划值。实际开打前仍需核实设备、进料、清盘与授权。同机换盘须人工清盘。待验件不计入合格数。",
    }
