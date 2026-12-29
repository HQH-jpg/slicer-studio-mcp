"""Stop only an exact submission observed in the Studio device page."""

from __future__ import annotations

import re
import shutil
import subprocess
import time

from bs_config import Problem
from bs_send import digest, need_exe, new_stem, payload_file, save_record

READ_ERRORS = (OSError, ValueError, Problem, TimeoutError, subprocess.SubprocessError)
WATCH_LIMIT = 145
BENCH_START = 180


def identity(r):
    view = r["review"]
    task = view["task_name"]
    if not re.fullmatch(r"BS[0-9A-F]{12}", r["stem"]) or task != r["stem"] + ".gcode":
        raise Problem("无法把任务名称关联到该单盘文件。")
    return {
        "task": task,
        "printer": view["printer_name"],
        "machine": r["machine"],
        "job_stem": r["stem"],
    }


def perform(port, watcher, r, op):
    fields = identity(r)
    if op in ("workbench_stop", "workbench_confirm"):
        fields["ack"] = "stop-only-this-task"
    try:
        return port.perform(watcher, op, **fields)
    except READ_ERRORS:
        return {"ok": False, "reason": "read_unavailable"}


def close_watcher(port, r):
    watcher = r.get("workbench")
    if not watcher:
        return
    try:
        a = port.perform(watcher, "close_preview")
        if a.get("ok") or a.get("reason") == "not_running":
            r.pop("workbench", None)
            save_record(r)
    except READ_ERRORS:
        pass


def launch(service, r):
    exe = need_exe()
    if str(exe) != r["exe"]:
        raise Problem("官方程序位置已改变，请先检查设备页。")
    original = payload_file(r)
    if digest(original) != r["digest"].split(":")[0]:
        raise Problem("任务副本已变化，不在后台重新打开。")
    dest = original.parent / "Workbench"
    if dest.is_symlink() or dest.resolve().parent != original.parent.resolve():
        raise Problem("设备预览目录不可用。")
    dest.mkdir(exist_ok=True)
    stem = new_stem()
    out = dest / (stem + ".gcode.3mf")
    with original.open("rb") as src, out.open("xb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    if digest(out) != r["digest"].split(":")[0]:
        raise Problem("设备预览文件校验失败。")
    pid = service.port.start(exe, out, True)
    r["workbench"] = {"background": True, "stem": stem, "pid": pid, "exe": str(exe)}
    save_record(r)
    return r["workbench"]


def connect(service, r, preflight):
    try:
        return _connect(service, r, preflight)
    except BaseException:
        if preflight:
            close_watcher(service.port, r)
        raise


def _connect(service, r, preflight):
    identity(r)
    current = r.get("workbench")
    if current and perform(service.port, current, r, "workbench_read").get(
        "reason"
    ) in ("not_running", "different_app"):
        current = None
    if not current:
        current = launch(service, r)
    deadline = time.monotonic() + BENCH_START
    opened = False
    selected = False
    mismatches = 0
    idle_samples = 0
    idle_basis = ""
    while time.monotonic() < deadline:
        service.check()
        op = (
            "workbench_read"
            if selected
            else ("workbench_choose" if opened else "workbench_open")
        )
        v = perform(service.port, current, r, op)
        if v.get("ok") and v.get("matched") and v.get("phase") == "workbench":
            if preflight and (
                not v.get("idle") or v.get("printing") or v.get("stop_prompt")
            ):
                raise Problem("后台设备页未确认目标打印机空闲，本次没有提交。")
            if (preflight or v.get("idle_basis") == "previous_completed") and (
                idle_samples < 1 or idle_basis != v.get("idle_basis", "")
            ):
                idle_basis = v.get("idle_basis", "")
                idle_samples += 1
                selected = True
                time.sleep(0.6)
                continue
            return v
        idle_samples = 0
        mismatches = mismatches + 1 if v.get("reason") == "different_printer" else 0
        if mismatches >= 4:
            raise Problem(
                "官方设备页当前选择与本单设备不同，未操作设备。请在 Bambu Studio 选择本单目标后再核实。"
            )
        if v.get("phase") == "opening" or v.get("reason") == "not_selected":
            opened = True
        if v.get("phase") == "selecting":
            selected = True
        if v.get("reason") in {
            "wrong_machine",
            "different_app",
            "not_running",
            "not_background",
        }:
            break
        time.sleep(0.8)
    raise Problem("未能在官方设备页核对到唯一设备和机型。请在官方软件中核实任务。")


def cancel_record(service, r, *, armed=False):
    port = service.port
    data = r.setdefault(
        "cancellation",
        {"source": "official_workbench", "state": "checking", "verified": False},
    )
    if data.get("verified"):
        return
    identity(r)
    data["requested_at"] = data.get("requested_at", int(time.time()))
    save_record(r)
    if not armed:
        initial = connect(service, r, False)
    else:
        initial = None
    watcher = r["workbench"]
    deadline = time.monotonic() + WATCH_LIMIT
    free_count = 0
    other_count = 0
    while time.monotonic() < deadline:
        frame = initial or perform(port, watcher, r, "workbench_read")
        initial = None
        if not frame.get("ok") or not frame.get("matched"):
            free_count = 0
            other_count = 0
            time.sleep(0.35)
            continue
        data["idle"] = bool(frame.get("idle"))
        if frame.get("printing") and not frame.get("task_matches"):
            other_count += 1
            if other_count >= 3:
                data.update(state="different_task", verified=False)
                r["last_message"] = "官方设备页中的活动任务不匹配，未停止其他任务。"
                save_record(r)
                close_watcher(port, r)
                return
        else:
            other_count = 0
        if frame.get("task_matches") and frame.get("printing"):
            data["task_matched"] = True
            data.setdefault("observed_at", int(time.time()))
            # The end control opens a confirmation dialog. It is not a cancellation receipt.
            if (
                not data.get("end_requested")
                and frame.get("cancel_supported")
                and not frame.get("stop_prompt")
            ):
                data.update(end_requested=True, state="opening_stop_dialog")
                save_record(r)
                answer = perform(port, watcher, r, "workbench_stop")
            elif (
                frame.get("stop_prompt")
                and data.get("end_requested")
                and not data.get("confirmation_attempted")
                and not data.get("confirmed_at")
            ):
                # The WebView may replace an element as the prompt appears.
                # A confirmation-only call rechecks the task and the exact prompt, never clicks End again.
                answer = perform(port, watcher, r, "workbench_confirm")
            else:
                answer = {}
            if (
                answer.get("ok")
                and answer.get("phase") == "stop_confirmed"
                and answer.get("task_matches")
                and answer.get("invoked")
            ):
                data.update(
                    state="stopping",
                    confirmed_at=int(time.time()),
                    confirmation_attempted=True,
                )
            elif answer.get("phase") == "confirmation_unknown" or (
                answer.get("reason") == "read_unavailable" and data.get("end_requested")
            ):
                data.update(state="unknown", confirmation_attempted=True)
            elif answer.get("reason") in (
                "task_changed",
                "unmatched_job",
                "stop_identity_changed",
            ):
                data.update(state="different_task")
                r["last_message"] = "官方设备页正在显示其他任务，本次未确认停止。"
                save_record(r)
                close_watcher(port, r)
                return
            save_record(r)
        if (
            data.get("task_matched")
            and data.get("confirmed_at")
            and frame.get("idle")
            and frame.get("idle_basis") != "previous_completed"
            and not frame.get("printing")
            and not frame.get("stop_prompt")
        ):
            free_count += 1
            if free_count >= 2:
                data.update(
                    state="cancelled",
                    verified=True,
                    idle=True,
                    idle_observations=free_count,
                    verified_at=int(time.time()),
                    temperatures=frame.get("temperatures", []),
                )
                r.setdefault("transport_state", r["state"])
                r["state"] = "cancelled"
                r["last_message"] = (
                    "已匹配本次任务，官方设备页停止确认后连续两次回读为空闲。"
                )
                save_record(r)
                close_watcher(port, r)
                return
        else:
            free_count = 0
        time.sleep(0.35)
    data["state"] = "unknown"
    r["last_message"] = (
        "未取得本次任务的完整停止回执。请立即查看官方设备页，勿重复提交。"
    )
    save_record(r)
