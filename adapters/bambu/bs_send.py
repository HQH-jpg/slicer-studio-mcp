"""Prepare and submit a single, reviewed print through Bambu Studio's own desktop UI."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from bs_catalog import HIGH_TEMP, SMOOTH_LABEL, bed_id
from bs_config import Problem, home, jobs_root, local_path, write_json
from bs_files import MIB
from bs_jobs import _env, _start, get_job, job_lock, need_exe
from bs_plate import inspect_package

REVIEW_SECONDS = 180
IDLE_KEYS = frozenset(
    [
        "online",
        "pause_disabled",
        "stop_disabled",
        "root_enabled",
        "no_dialog",
        "no_active_label",
        "calibration_available",
        "no_problem_text",
        "empty_title",
        "multiple_placeholders",
        "distinct_previous",
        "finished_label",
        "progress_100",
        "split_progress",
        "combined_finish",
        "progress_number",
        "percent_unit",
        "other_percent",
        "zero_remaining",
        "no_remaining",
        "any_finished_in_section",
        "any_100_in_section",
        "other_finished_label",
        "other_100_label",
        "title_is_job",
        "title_is_status",
        "title_is_100",
        "condition_clear",
        "explicit_empty",
        "explicit_completed",
    ]
)
TERMINAL = {
    "cancelled",
    "official_success",
    "official_failure",
    "unknown",
    "sending",
    "operator_needed",
    "attempting",
}
RECEIPT_TEXT = {
    "official_success": "官方提示发送成功",
    "official_failure": "官方提示发送失败",
    "sending": "官方仍在发送",
    "operator_needed": "请查看官方客户端的后续确认",
    "unknown": "未读到确定回执",
}
REQ = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{5,63}")
STEM = re.compile(r"BS[0-9A-F]{12}")
BEDS = {
    "Textured PEI Plate": ["纹理PEI打印板"],
    "Cool Plate": ["低温打印板"],
    "Engineering Plate": ["工程材料打印板"],
    HIGH_TEMP: [
        "光面PEI打印板 / 高温打印板",
        "光面PEI打印板",
        "高温打印板",
    ],
    "Cool Plate SuperTack": ["增稳低温打印板"],
}
BEDS[SMOOTH_LABEL] = BEDS[HIGH_TEMP]
COLOR = ("颜色映射不一致", "颜色不一致", "颜色不同", "可能导致模型混色")
BEND_NOTICE = "PETG-CF在AMS-A中需谨慎使用，因为容易断在工具头上方的弯折铁氟龙料管里。"
BEND_ACK = "accept_petg_cf_ams_a_bend"
DOOR_NOTICE = "[ PPS-CF ] 需要在高温环境下打印。若门尚未关闭，请关上门。"
DOOR_ACK = "confirm_door_closed"
PA_DOOR = "[ PA ] 需要在高温环境下打印。若门尚未关闭，请关上门。"
PA_SOFT = "左挤出机中已存在的耗材可能会软化，请退料。"
PA_LOADED = "confirm_h2c_left_pa_loaded"
PA_ACK = "accept_h2c_pa_softening"
CHECK_SECONDS = 120


def new_stem():
    return "BS" + secrets.token_hex(6).upper()


def request_dir(request_id):
    if not isinstance(request_id, str) or not REQ.fullmatch(request_id):
        raise Problem(
            "request_id 需为 6 至 64 位字母、数字、下划线或短横线，首位为字母或数字。"
        )
    key = hashlib.sha256(request_id.encode()).hexdigest()[:32]
    root = home() / "Dispatch"
    folder = root / key
    if folder.is_symlink() or folder.resolve().parent != root.resolve():
        raise Problem("任务存储目录异常。")
    return folder


def payload_file(record):
    stem = record["stem"]
    if not STEM.fullmatch(stem):
        raise Problem("任务文件名无效。")
    return request_dir(record["request_id"]) / (stem + ".gcode.3mf")


def save_record(record):
    write_json(request_dir(record["request_id"]) / "receipt.json", record)


def load_record(request_id):
    path = request_dir(request_id) / "receipt.json"
    try:
        if path.is_symlink() or path.stat().st_size > MIB:
            raise ValueError
        record = json.loads(path.read_text("utf-8"))
        if not isinstance(record, dict) or record.get("request_id") != request_id:
            raise ValueError
        return record
    except (OSError, ValueError, RecursionError):
        raise Problem("找不到该请求的有效回执，不能据此推断打印状态。") from None


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise Problem("待发送文件不存在或已被替换。")
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def payload_digest(record):
    return digest(payload_file(record))


def input_file(job_id, gcode_path, plate):
    if (
        bool(job_id) == bool(gcode_path)
        or type(plate) is not int
        or not 1 <= plate <= 100
    ):
        raise Problem("只传一个已完成的 job_id 和盘号，或一个可信单盘文件。")
    if job_id:
        job = get_job(job_id)
        matches = [
            p
            for p in job.get("plates", [])
            if p.get("plate") == plate and p.get("package")
        ]
        if (
            job.get("action") != "slice"
            or job.get("state") != "completed"
            or len(matches) != 1
        ):
            raise Problem("找不到指定盘的完整切片。")
        file = jobs_root() / job_id / f"plate_{plate}.gcode.3mf"
        if (
            file.is_symlink()
            or file.resolve().parent != (jobs_root() / job_id).resolve()
            or Path(matches[0]["package"]) != file
        ):
            raise Problem("切片不在任务目录中。")
        if (
            matches[0].get("package_sha256")
            and digest(file) != matches[0]["package_sha256"]
        ):
            raise Problem("源单盘包已被修改，请重新切片。")
    else:
        if plate != 1:
            raise Problem("直接指定切片文件时请省略盘号。")
        file = local_path(gcode_path)
        if file.suffix.lower() == ".gcode":
            sibling = file.with_suffix(".gcode.3mf")
            if (
                not sibling.is_file()
                or sibling.is_symlink()
                or inspect_package(sibling)["gcode_sha256"] != digest(file)
            ):
                raise Problem(
                    "裸 G-code 需要同名且内容一致的官方单盘 .gcode.3mf，请先重新切片。"
                )
            file = sibling
    if (
        not file.is_file()
        or not file.name.lower().endswith(".gcode.3mf")
        or not 0 < file.stat().st_size <= 512 * MIB
    ):
        raise Problem("仅接受 512 MB 内的本地 Bambu Studio 单盘 .gcode.3mf。")
    return file


def source_summary(path):
    data = inspect_package(path)
    data.pop("file", None)
    return data, data["model"]


def helper_path():
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2] / "build/desktop"
    )
    return base / "BambuStudioDesktop.exe"


class DesktopPort:
    def start(self, exe, file, background):
        if background:
            from bs_background import start_preview

            return start_preview(exe, file)
        child = _start([str(exe), str(file)], exe.parent, _env(), gui=True)
        return child.pid

    def perform(self, record, op, **fields):
        helper = helper_path()
        if not helper.is_file():
            raise Problem("未找到本机发送组件，请重新安装接入包。")
        exe = need_exe()
        if str(exe) != record["exe"]:
            raise Problem("切片器路径已变化，请重新准备任务。")
        payload = {
            "exe": str(exe),
            "op": op,
            "pid": record["pid"],
            "stem": record["stem"],
            "background": "yes" if record.get("background") else "no",
            **fields,
        }
        if op == "close_preview":
            if not record.get("background"):
                raise Problem("仅允许关闭后台预览。")
            payload["scope"] = "release-own-preview"
        raw = json.dumps(payload, ensure_ascii=False).encode()
        timeout = 60 if op in ("send", "slots", "set_slot") else 30
        if record.get("background"):
            from bs_background import run_helper

            try:
                response = run_helper(helper, record["stem"], raw, timeout)
            except Problem as err:
                if getattr(err.__cause__, "winerror", None) == 2:
                    return {"ok": False, "reason": "not_running"}
                raise
            if op == "close_preview":
                from bs_background import collect

                collect()
        else:
            response = subprocess.run(
                [str(helper)],
                input=raw,
                capture_output=True,
                timeout=timeout,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                env=_env(),
            ).stdout
        if len(response) > 2 * MIB:
            raise Problem("无法获取官方窗口信息。")
        value = json.loads(response)
        if not isinstance(value, dict):
            raise Problem("未读到有效的客户端响应。")
        if (
            op == "close_preview"
            and record.get("background")
            and not record.get("attempted_at")
            and value.get("reason") == "waiting_for_preview"
        ):
            from bs_background import release_loading_preview

            if release_loading_preview(record["stem"], record["pid"]):
                return {"ok": True, "phase": "closed"}
        return value


def compact(s):
    return re.sub(r"\s+", "", str(s)).casefold()


def machine_matches(label, machine, nozzles):
    if not machine or not nozzles:
        return False
    pattern = re.escape(compact(machine).removeprefix("bambulab"))
    m = re.fullmatch(
        r"(?:bambulab)?" + pattern + r"([0-9.]+(?:/[0-9.]+)*)mm",
        compact(label).replace(",", "/"),
    )
    if not m:
        return False
    try:
        return [float(n) for n in m[1].split("/")] == nozzles
    except ValueError:
        return False


def annotate_slots(options, card):
    """Keep disabled/truncated entries intact. A complete, unambiguous card
    can describe an existing mapping but never authorize another click."""
    rows = [dict(row) for row in options]
    label = card.get("mapping", "")
    side = card.get("side", "")
    full = card.get("material", "")
    matches = [x for x in rows if x.get("label") == label and x.get("side") == side]
    if (
        len(matches) == 1
        and label
        and side in ("left", "right", "single")
        and full
        and not card.get("warning")
        and not any(c in full for c in ("?", "...", "…"))
    ):
        row = matches[0]
        raw = row.get("material", "")
        short = re.fullmatch(r"([A-Za-z0-9+_./-]{3,})(?:\.{3}|…)", raw)
        if raw == full or (
            short and full.startswith(short[1]) and len(full) > len(short[1])
        ):
            row.update(
                selected=True,
                mapped_material=full,
                mapped_material_source="review_card",
            )
    return rows


def require_bend_ack(review, accepted):
    if BEND_ACK in review.get("warning_ack_required", []) and accepted is not True:
        raise Problem(
            "本盘有 PETG-CF 在 AMS-A 弯管处易断的提示。仅经明确授权后可单独确认该项，未发送。"
        )


def fresh_check(value):
    return (
        type(value) is int
        and value > 0
        and 0 <= int(time.time()) - value <= CHECK_SECONDS
    )


def require_door(review, closed, checked_at):
    if DOOR_ACK not in review.get("warning_ack_required", []):
        return
    if closed is not True or not fresh_check(checked_at):
        raise Problem(
            "未获得目标机最近 120 秒内的实际关门核实。请查门传感器或现场确认，未发送。"
        )


def h2c_pa_checks(record, cards, warnings):
    """Only the verified H2C single PA route. A card never proves what is loaded."""
    if warnings not in ([PA_DOOR], [PA_DOOR, PA_SOFT], [PA_SOFT, PA_DOOR]):
        return []
    data = record["slice"]
    used = data.get("used_materials", [])
    if not (
        record["machine"] == data.get("model") == "Bambu Lab H2C"
        and data.get("bed_type") == "Textured PEI Plate"
        and data.get("nozzles_mm") == [0.4, 0.4]
        and data.get("filament_map") == data.get("extruders") == [1]
        and len(used) == 1
        and used[0].get("id") == "1"
        and used[0].get("type") == "PA"
        and len(cards) == 1
        and cards[0].get("material") == "PA"
        and cards[0].get("side") == "left"
        and cards[0].get("mapping") == "Ext"
        and cards[0].get("warning") is False
        and cards[0].get("color_mismatch") is False
    ):
        return []
    return [DOOR_ACK, PA_LOADED, PA_ACK] if PA_SOFT in warnings else [DOOR_ACK]


def require_left_pa(review, loaded, checked_at, accepted, stop_test):
    required = review.get("warning_ack_required", [])
    if PA_ACK not in required:
        if loaded or accepted or checked_at is not None:
            raise Problem("本单没有匹配的 H2C 左喷 PA 软化提示，不能复用其他盘的确认。")
        return
    if stop_test or required != [DOOR_ACK, PA_LOADED, PA_ACK]:
        raise Problem("H2C 左喷 PA 软化提示仅支持已核实的普通单盘打印。")
    if loaded is not True or not fresh_check(checked_at):
        raise Problem(
            "请在 120 秒内核实左挤出机已装入本盘所需的同一卷外挂 PA，且未处于换料中。未发送。"
        )
    if accepted is not True:
        raise Problem(
            "请先核实退料提示并取得用户对本盘 PA 软化风险的明确接受。未发送。"
        )


def normalize(frame, record):
    phase = frame.get("phase")
    if not frame.get("ok") or phase != "dialog":
        return {
            "state": "waiting_for_dialog",
            "reason": frame.get("reason") or phase or "not_ready",
            "hint": "官方发送页尚未就绪，先查询 get_print_status。若预览已退出，请检查登录和简体中文界面，切勿重复提交。",
        }
    data = record["slice"]
    target = frame.get("printer", "")
    task = frame.get("task", "")
    warnings = frame.get("warnings", [])
    cards = frame.get("cards", [])
    problems = []
    if not target or target in ("panel", "请选择打印机", "选择打印机"):
        problems.append("未选定打印机")
    if task != record["stem"] + ".gcode":
        problems.append("任务名不匹配")
    if not frame.get("enabled") or not frame.get("stamp") or not frame.get("dialog"):
        problems.append("官方发送按钮不可用或界面未能核实")
    if not machine_matches(
        frame.get("model_label", ""), record["machine"], data.get("nozzles_mm")
    ):
        problems.append("设备机型或喷嘴直径尚未匹配")
    if compact(frame.get("bed")) not in {
        compact(s) for s in BEDS.get(bed_id(data.get("bed_type")), [])
    }:
        problems.append("打印板类型未能对应")
    color = False
    required = h2c_pa_checks(record, cards, warnings)
    for w in warnings:
        if required and w in (PA_DOOR, PA_SOFT):
            continue
        if (
            warnings == [DOOR_NOTICE]
            and record["machine"] == "Bambu Lab H2D"
            and bed_id(data.get("bed_type")) == HIGH_TEMP
            and len(cards) == 1
            and cards[0].get("material") == "PPS-CF"
            and cards[0].get("side") == "left"
            and cards[0].get("mapping") == "Ext"
            and not cards[0].get("warning")
        ):
            required.append(DOOR_ACK)
            continue
        if w == "为保证打印质量，打印过程中会适当降低烘干温度。":
            continue
        if (
            warnings == [BEND_NOTICE]
            and record["machine"] == "Bambu Lab H2D"
            and len(cards) == 1
            and cards[0].get("material") == "PETG-CF"
            and cards[0].get("side") in ("left", "right")
            and re.fullmatch(r"A[1-4]", cards[0].get("mapping", ""))
            and not cards[0].get("warning")
        ):
            required.append(BEND_ACK)
            continue
        if any(c in w for c in COLOR):
            color = True
        else:
            problems.append(w)
    items = data.get("used_materials", [])
    material_labels = []
    if not cards or len(cards) != len(items):
        problems.append("耗材数量不符或材料卡不可读")
    for i, c in enumerate(cards):
        material = c.get("material", "")
        mapping = c.get("mapping", "")
        material_labels.append((material + " " + mapping).strip())
        if c.get("warning") or not re.fullmatch(
            r"(?:[A-Z][1-9]\d?|HT-[A-Z]|Ext|外置|外置料架)", mapping
        ):
            problems.append(f"第 {i + 1} 张材料卡未确认映射")
        if c.get("color_mismatch"):
            color = True
    expected = []
    for v in items:
        idx = int(v.get("id", "1")) - 1
        route = data.get("filament_map", [])
        if len(data.get("nozzles_mm", [])) == 2:
            side = {1: "left", 2: "right"}.get(
                route[idx] if 0 <= idx < len(route) else 0, "unknown"
            )
        else:
            side = "single"
        expected.append((side, compact(v["type"])))
    if sorted(expected) != sorted(
        (c.get("side", ""), compact(c.get("material", ""))) for c in cards
    ):
        problems.append("材料卡类型或喷嘴侧别与切片记录不符")
    info = {}
    if required and not problems:
        info["warning_ack_required"] = required
        info["review_hint"] = (
            "本盘仍需单独确认 PETG-CF 在 AMS-A 弯管处易断的提示。没有本项授权不可发送。"
        )
        if DOOR_ACK in required:
            info["review_hint"] = (
                "本盘需单独核实目标设备确实已关门。send_print 需传 confirm_door_closed=true 和 door_closed_checked_at（实际核实时的 Unix 秒，120 秒内有效）。这不是门传感器读数。"
            )
    if PA_ACK in required and not problems:
        info["review_hint"] = (
            "左喷嘴 Ext 主卡只显示 PA，不能证明已装入的是同一卷耗材。先按官方提示核查。"
            "仅在本盘实际装料一致、未换料、门已关且用户明确接受本盘软化提示后，"
            "才可传 confirm_h2c_left_pa_loaded、accept_h2c_pa_softening、confirm_door_closed 为 true，"
            "并分别传 left_pa_checked_at 和 door_closed_checked_at 两个 120 秒内的实际核验时间。"
            "异料、需退料或无法确认时先处理，禁止发送。"
        )
    elif any("可能会软化" in w and "请退料" in w for w in warnings):
        info["review_hint"] = (
            "官方发送页显示软化及退料提示，未提交。此行是固定文字，无独立关闭按钮。无需切前台，请先核实挤出机中的实际耗材并按官方提示处理，随后重新核对。"
        )
    return {
        **info,
        "state": "needs_review" if problems else "ready",
        "printer_name": target,
        "task_name": task,
        "machine": record["machine"],
        "model_label": frame.get("model_label", ""),
        "bed": frame.get("bed", ""),
        "materials": material_labels,
        "cards": cards,
        "options": frame.get("options", {}),
        "warnings": warnings,
        "blockers": list(dict.fromkeys(problems)),
        "color_mismatch": color,
        "slot_status": "available" if cards else "not_reported",
        "send_enabled": bool(frame.get("enabled")),
        "note": "官方窗口的槽位及颜色仅供核对。请查验真实装料和平台，预览不会提交。",
    }


def fingerprint(frame, review):
    data = json.dumps(
        [frame.get("stamp"), frame.get("dialog"), review],
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(data.encode()).hexdigest()


def result_for(record):
    status = record.get("state", "preparing")
    public = {
        k: record[k]
        for k in (
            "request_id",
            "job_id",
            "background",
            "preview_released",
            "cancellation",
            "acknowledged_warnings",
            "transport_state",
            "plate",
            "state",
            "created",
            "slice",
            "machine",
            "review",
            "error",
            "last_message",
        )
        if k in record
    }
    public.update(public.pop("review", {}))
    public["state"] = status
    public["submitted"] = (
        True
        if status in ("official_success", "cancelled")
        or record.get("cancellation", {}).get("task_matched")
        else (None if status in TERMINAL else False)
    )
    evidence = record.get("device_evidence", {})
    seen = (
        status in TERMINAL
        and bool(record.get("attempted_at"))
        and evidence.get("source") == "official_device_page"
        and type(evidence.get("matched_printing_at")) is int
        and evidence["matched_printing_at"] >= record["attempted_at"]
    )
    public["device_verified"] = seen
    if seen:
        public["device_evidence"] = evidence
        public["submitted"] = True
    if status == "ready" and time.time() < record.get("expires", 0):
        public["review_id"] = record["review_id"]
        public["expires_in"] = max(0, int(record["expires"] - time.time()))
    if status in TERMINAL:
        public["next_step"] = (
            "官方客户端提示任务发送成功。实际启动和完成需看打印机或官方设备页。"
            if status == "official_success"
            else "已记录提交尝试。请在官方设备页核对，勿换编号重复发送。"
        )
        if status == "cancelled":
            public["next_step"] = "已停止。官方设备页已回读空闲。请勿重复发送。"
        elif record.get("cancellation"):
            public["next_step"] = "未核实停止结果。请立即查看官方设备页，勿重复发送。"
        elif seen:
            public["next_step"] = (
                "官方设备页曾核实本机正在执行本单，禁止重发。发送回执和设备实况分开记录，当前进度请重新查设备页。"
            )
    return public


class PrintService:
    def __init__(self, port=None, check=None):
        self.port = port or DesktopPort()
        self.check = check or (lambda: None)

    def _review(self, record, frame, *, refresh=False):
        review = normalize(frame, record)
        if (
            review.get("reason") == "not_running"
            and not record.get("attempted_at")
            and record.get("background") is True
        ):
            review["task_name"] = record["stem"] + ".gcode"
            review["hint"] = (
                "原后台预览已退出。先查设备、历史和台账，确认没有前台提交或其他在途任务。"
                "只有确认未提交时，才能沿用原盘、原请求和原文件调用 prepare_print，"
                "传 confirm_unsent_and_reopen=true 恢复预览。恢复不会提交，每项都须重新核实。"
            )
        record.pop("last_message", None)
        key = fingerprint(frame, review)
        remaining = record.get("expires", 0) - time.time()
        if (
            key != record.get("key")
            or remaining <= 0
            or (refresh and remaining < CHECK_SECONDS)
        ):
            record.pop("review_id", None)
            record["expires"] = 0
            if review["state"] == "ready":
                record["review_id"] = secrets.token_hex(12)
                record["expires"] = time.time() + REVIEW_SECONDS
        record.update({"state": review["state"], "review": review, "key": key})
        save_record(record)
        return result_for(record)

    def _read(self, record, open_review=False, *, refresh=False):
        if record["state"] == "preview_closed":
            return result_for(record)
        if record["state"] in TERMINAL:
            if record["state"] not in (
                "official_success",
                "official_failure",
                "cancelled",
            ):
                try:
                    answer = self.port.perform(
                        record,
                        "receipt",
                        dialog=record.get("submitted_dialog", ""),
                        printer=record.get("review", {}).get("printer_name", ""),
                    )
                except (
                    OSError,
                    Problem,
                    TimeoutError,
                    subprocess.SubprocessError,
                    ValueError,
                ):
                    answer = {}
                receipt = answer.get("receipt")
                if answer.get("ok") and receipt == "operator_needed":
                    if record["state"] != receipt:
                        record.update(state=receipt, last_message=RECEIPT_TEXT[receipt])
                        save_record(record)
                    result = result_for(record)
                    if isinstance(answer.get("followup"), dict):
                        result["followup"] = answer["followup"]
                    return result
                if (
                    answer.get("ok")
                    and receipt in RECEIPT_TEXT
                    and receipt != "unknown"
                ):
                    record.update(state=receipt, last_message=RECEIPT_TEXT[receipt])
                    save_record(record)
            return result_for(record)
        if payload_digest(record) != record["digest"]:
            raise Problem("待发送文件已变化，请重新切片并准备任务。")
        if not open_review:
            return self._review(
                record, self.port.perform(record, "observe"), refresh=refresh
            )
        end = time.monotonic() + 180
        opened = False
        first_dialog = None
        while True:
            self.check()
            frame = self.port.perform(record, "observe")
            if frame.get("phase") == "dialog":
                if first_dialog is None:
                    first_dialog = time.monotonic()
                if frame.get("task") and (
                    (frame.get("printer") and frame.get("model_label"))
                    or time.monotonic() - first_dialog > 10
                ):
                    return self._review(record, frame)
            elif (
                frame.get("phase") == "preview" and frame.get("enabled") and not opened
            ):
                opened = bool(self.port.perform(record, "open_review").get("ok"))
            if time.monotonic() > end or frame.get("reason") in (
                "different_app",
                "not_running",
            ):
                return self._review(record, frame)
            time.sleep(1.10 if not opened else 0.5)

    def _restore_preview(self, record, original):
        if (
            record["state"] != "waiting_for_dialog"
            or record.get("review", {}).get("reason") != "not_running"
            or record.get("background") is not True
            or not record.get("pid")
            or any(
                k in record
                for k in (
                    "attempted_at",
                    "submitted_dialog",
                    "device_evidence",
                    "cancellation",
                    "return_attempted",
                    "workbench",
                )
            )
            or record.get("preview_released")
        ):
            raise Problem(
                "只可恢复已确认退出且从未尝试提交的原单预览。请先查询原请求。"
            )
        exe = need_exe()
        if str(exe) != record["exe"] or payload_digest(record) != record["digest"]:
            raise Problem("原切片或程序位置已变化，未恢复预览。")
        summary, machine = source_summary(original)
        if machine != record["machine"] or summary != record["slice"]:
            raise Problem("原单的切片核验信息已变化，未恢复预览。")
        frame = self.port.perform(record, "observe")
        if frame.get("ok") is not False or frame.get("reason") != "not_running":
            raise Problem("无法确认原预览已经退出，未另开窗口。")
        self.check()
        pid = self.port.start(exe, payload_file(record), True)
        for k in ("review", "review_id", "key", "expires", "last_message"):
            record.pop(k, None)
        record.update(state="preparing", pid=pid, reopened_at=int(time.time()))
        save_record(record)
        return self._read(record, open_review=True)

    def prepare_print(
        self,
        request_id,
        job_id="",
        plate=1,
        gcode_path="",
        background=True,
        confirm_unsent_and_reopen=False,
    ):
        if background is not True:
            raise Problem("仅允许后台准备，未打开前台窗口。")
        directory = request_dir(request_id)
        with job_lock():
            if directory.exists():
                record = load_record(request_id)
                if (
                    job_id != record.get("job_id", "")
                    or background != record.get("background", False)
                    or plate != record.get("plate")
                    or gcode_path != record.get("gcode_path", "")
                ):
                    raise Problem("此请求编号已绑定其他切片或盘面。")
                if record["state"] in TERMINAL:
                    return result_for(record)
                original = input_file(job_id, gcode_path, plate)
                if digest(original) != record["digest"].split(":")[0]:
                    raise Problem("请求编号已绑定不同的文件内容。")
                if confirm_unsent_and_reopen is True:
                    return self._restore_preview(record, original)
                return self._read(record, open_review=True)
            if confirm_unsent_and_reopen:
                raise Problem("没有对应的原单，不能使用恢复参数新建请求。")
            exe = need_exe()
            original = input_file(job_id, gcode_path, plate)
            original_hash = digest(original)
            summary, machine = source_summary(original)
            directory.mkdir(parents=True, exist_ok=False)
            record = {
                "state": "preparing",
                "request_id": request_id,
                "job_id": job_id,
                "gcode_path": gcode_path,
                "plate": plate,
                "stem": new_stem(),
                "background": background,
                "created": int(time.time()),
                "exe": str(exe),
                "machine": machine,
                "slice": summary,
            }
            staged = payload_file(record)
            shutil.copyfile(original, staged)
            if digest(staged) != original_hash:
                raise Problem("复制时切片发生变化，未打开官方界面。")
            record["digest"] = payload_digest(record)
            try:
                self.check()
                record["pid"] = self.port.start(exe, staged, background)
            except (Problem, OSError, ValueError, subprocess.SubprocessError):
                record.update(
                    state="preview_closed",
                    preview_released=True,
                    error="预览未能启动，未尝试提交。",
                )
                save_record(record)
                raise
            save_record(record)
            return self._read(record, open_review=True)

    def get_print_status(self, request_id):
        with job_lock():
            record = load_record(request_id)
            if record["state"] in ("preparing", "waiting_for_dialog") and record.get(
                "pid"
            ):
                frame = self.port.perform(record, "observe")
                if frame.get("phase") == "preview" and frame.get("enabled"):
                    return self._read(record, open_review=True)
            return self._read(record, refresh=True)

    def _pending(self, request_id):
        record = load_record(request_id)
        if record["state"] == "preview_closed":
            raise Problem("该预览已关闭。")
        if record["state"] in TERMINAL:
            raise Problem(
                "此请求已经记录发送尝试，不再允许更改。请查询 get_print_status。"
            )
        if record["digest"] != payload_digest(record):
            raise Problem("待发切片已变化。")
        return record

    def get_printer_status(self, request_id, printer_name):
        """Only this record's device. Never report another customer's job title."""
        from bs_control import close_watcher, connect

        with job_lock():
            record = load_record(request_id)
            if not printer_name or printer_name != record.get("review", {}).get(
                "printer_name"
            ):
                raise Problem("请先使用该请求在官方窗口选定的完整设备名。")
            if record["state"] not in TERMINAL:
                current = self._read(self._pending(request_id))
                if current.get("printer_name") != printer_name:
                    raise Problem("待发窗口中的设备已变化，请重新核对。")
            already_open = bool(record.get("workbench"))
            try:
                frame = connect(self, record, False)
                matched = bool(frame.get("task_matches") and frame.get("printing"))
                if (
                    matched
                    and record.get("attempted_at")
                    and record["state"] in TERMINAL
                    and frame.get("matched") is True
                    and not frame.get("idle")
                    and not record.get("device_evidence")
                ):
                    record["device_evidence"] = {
                        "source": "official_device_page",
                        "matched_printing_at": int(time.time()),
                    }
                    save_record(record)
                return {
                    "request_id": request_id,
                    "printer_name": printer_name,
                    "source": "official_device_page",
                    "checked_at": int(time.time()),
                    "printing": bool(frame.get("printing")),
                    "idle": bool(frame.get("idle")),
                    "idle_basis": frame.get("idle_basis", "unverified"),
                    "idle_checks": {
                        k: v
                        for k, v in frame.get("idle_checks", {}).items()
                        if k in IDLE_KEYS and type(v) is bool
                    },
                    "task_matches": matched,
                    "stop_dialog_open": bool(frame.get("stop_prompt")),
                    "can_cancel_this_request": bool(
                        record.get("attempted_at")
                        and matched
                        and frame.get("cancel_supported")
                    ),
                    "note": "仅显示当前官方设备页读数。空闲不能证明已清盘，其他活动任务的名称不会返回。",
                }
            finally:
                if not already_open:
                    close_watcher(self.port, record)

    def get_print_review(self, request_id, view="dialog", material_index=1):
        with job_lock():
            if (
                view not in ("dialog", "printers", "slots", "followup")
                or not 1 <= material_index <= 16
            ):
                raise Problem("仅可查看本单核对页、打印机菜单或指定耗材菜单。")
            if view == "followup":
                record = load_record(request_id)
                if (
                    record["state"] != "operator_needed"
                    or not record.get("attempted_at")
                    or not record.get("background")
                    or not record.get("submitted_dialog")
                    or not record.get("review", {}).get("printer_name")
                    or payload_digest(record) != record["digest"]
                ):
                    raise Problem("当前没有可归属原单的后续确认。请查原单，勿重发。")
                frame = self.port.perform(
                    record,
                    "followup_image",
                    dialog=record["submitted_dialog"],
                    printer=record["review"]["printer_name"],
                )
            else:
                record = self._pending(request_id)
                frame = self.port.perform(
                    record, "image", view=view, index=material_index
                )
            data = base64.b64decode(frame.get("png", ""), validate=True)
            if (
                not frame.get("ok")
                or not data.startswith(b"\x89PNG\r\n\x1a\n")
                or len(data) > 1536 * 1024
            ):
                raise Problem("未能取得本单官方窗口预览图。")
            return data

    def _printers(self, record):
        """One read-only menu refresh, never a retry of a selection or a send."""
        first = self.port.perform(record, "expand")
        stale = (not first.get("ok") and first.get("reason") == "no_printer_menu") or (
            first.get("ok")
            and first.get("phase") == "choices"
            and first.get("devices") == []
        )
        if not stale or record.get("state") in TERMINAL:
            return first
        prev = record.get("review", {})
        cards = prev.get("cards", [])
        if (
            len(cards) != 1
            or cards[0].get("warning")
            or not cards[0].get("mapping")
            or not prev.get("printer_name")
            or prev.get("task_name") != record["stem"] + ".gcode"
            or len(prev.get("materials", [])) != 1
        ):
            return first
        fresh = self.port.perform(record, "observe")
        if fresh.get("phase") != "dialog" or fingerprint(
            fresh, normalize(fresh, record)
        ) != record.get("key"):
            return first
        self.check()
        read = self.port.perform(
            record,
            "slots",
            index=1,
            printer=prev["printer_name"],
            task=prev["task_name"],
            machine=prev["machine"],
            label=prev["materials"][0],
        )
        if not read.get("ok") or read.get("phase") != "slots" or not read.get("slots"):
            return first
        self.check()
        return self.port.perform(record, "expand")

    def list_printers(self, request_id):
        with job_lock():
            record = self._pending(request_id)
            reply = self._printers(record)
            if not reply.get("ok") or reply.get("phase") != "choices":
                raise Problem(
                    "官方设备列表尚未就绪，请检查登录状态、网络和远程打印窗口。"
                )
            return {
                "request_id": request_id,
                "devices": reply["devices"],
                "source": "official_desktop",
                "note": "官方选择器可见名称来自 Windows 本地文字识别。以选中后的完整回读为准，名称不能证明在线或可打印。",
            }

    def select_printer(self, request_id, printer_name):
        with job_lock():
            record = self._pending(request_id)
            choices = self._printers(record)
            if (
                not choices.get("ok")
                or choices.get("phase") != "choices"
                or choices.get("devices", []).count(printer_name) != 1
            ):
                raise Problem(
                    "请使用列表中唯一、完整的打印机名称；同名设备请在官方软件中区分。"
                )
            reply = self.port.perform(record, "choose", printer=printer_name)
            if not reply.get("ok"):
                raise Problem("无法在官方窗口唯一选中目标，未发送。")
            result = self._read(record)
            if result.get("printer_name") != printer_name:
                raise Problem("官方设备选择尚未同步，未发送。请查询 get_print_status。")
            return result

    def _slot_fields(self, record, material_index, printer_name=None):
        view = self._read(record)
        labels = view.get("materials", [])
        if (
            not view.get("printer_name")
            or not view.get("task_name")
            or not 1 <= material_index <= len(labels)
            or view["state"] not in ("ready", "needs_review")
        ):
            raise Problem("请先选择设备并核对官方页面显示的耗材序号。")
        if printer_name is not None and view["printer_name"] != printer_name:
            raise Problem("设备已改变，未更改槽位。")
        return {
            "index": material_index,
            "printer": view["printer_name"],
            "label": labels[material_index - 1],
            "task": view["task_name"],
            "machine": view["machine"],
        }

    def _slot_menu(self, record, fields):
        if record.get("review", {}).get("slot_status") == "not_reported":
            return []
        result = self.port.perform(record, "slots", **fields)
        if (
            not result.get("ok")
            or result.get("phase") != "slots"
            or not result.get("slots")
        ):
            raise Problem(
                "官方窗口未提供可识别的 AMS 槽位菜单，请检查设备、耗材和窗口状态。"
            )
        return result["slots"]

    def list_filament_slots(self, request_id, material_index=1):
        with job_lock():
            record = self._pending(request_id)
            fields = self._slot_fields(record, material_index)
            options = annotate_slots(
                self._slot_menu(record, fields),
                record["review"]["cards"][material_index - 1],
            )
            return {
                "request_id": request_id,
                "material_index": material_index,
                "printer_name": fields["printer"],
                "mapping": fields["label"],
                "slots": options,
                "slot_status": "available" if options else "not_reported",
                "note": "selected 表示主卡已有映射。mapped_material 来自主卡，enabled 仅表示菜单可重新选择。颜色、实际装料仍需核对。"
                if options
                else "未读到可用的料槽。请核对实际进料，不能按材料编号推断 AMS 或装料状态。",
            }

    def set_filament_slot(
        self, request_id, printer_name, material_index, slot, material
    ):
        with job_lock():
            record = self._pending(request_id)
            fields = self._slot_fields(record, material_index, printer_name)
            options = self._slot_menu(record, fields)
            chosen = [
                x
                for x in options
                if (type(slot) is int and x["slot"] == slot)
                or (type(slot) is str and x["label"] == slot and x["enabled"])
            ]
            if (
                len(chosen) != 1
                or not chosen[0]["enabled"]
                or chosen[0]["material"] != material
                or material in ("", "-", "?")
                or compact(material)
                != compact(
                    record["review"]["cards"][material_index - 1].get("material")
                )
            ):
                raise Problem("目标槽位未启用或材料名称不一致，未更改映射。")
            record.update(key="", expires=0, state="needs_review")
            record.pop("review_id", None)
            save_record(record)
            self.check()
            result = self.port.perform(
                record,
                "set_slot",
                slot=chosen[0]["slot"],
                slot_label=chosen[0]["label"],
                material=material,
                **fields,
            )
            if not result.get("ok") or result.get("phase") != "mapped":
                raise Problem(
                    "官方窗口没有确认本次选择，请查询 get_print_status，未发送。"
                )
            view = self._read(record)
            mappings = view.get("materials", [])
            if (
                view.get("printer_name") != printer_name
                or len(mappings) < material_index
                or view["cards"][material_index - 1].get("mapping")
                != chosen[0]["label"]
            ):
                raise Problem("未能回读目标槽位，请核对官方状态，未发送。")
            return view

    def list_print_requests(self, limit=10):
        folder = home() / "Dispatch"
        results = []
        if folder.is_dir():
            for file in sorted(
                folder.glob("*/receipt.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            ):
                if (
                    file.is_symlink()
                    or file.stat().st_size > MIB
                    or file.resolve().parent.parent != folder.resolve()
                ):
                    continue
                try:
                    record = json.loads(file.read_text("utf-8"))
                    if (
                        not isinstance(record, dict)
                        or request_dir(record.get("request_id")) != file.parent
                    ):
                        continue
                    item = result_for(record)
                    results.append(
                        {
                            k: item.get(k)
                            for k in (
                                "request_id",
                                "job_id",
                                "plate",
                                "created",
                                "background",
                                "state",
                                "submitted",
                                "machine",
                                "printer_name",
                                "task_name",
                                "preview_released",
                            )
                        }
                    )
                    if len(results) >= limit:
                        break
                except (
                    ValueError,
                    OSError,
                    RecursionError,
                    Problem,
                    KeyError,
                    TypeError,
                ):
                    continue
        return {
            "items": results,
            "note": "显示本地最近记录。使用 get_print_status 刷新单个请求，不能由此推断实机状态。",
        }

    def close_print_preview(self, request_id):
        with job_lock():
            record = load_record(request_id)
            if not record.get("background"):
                raise Problem("只能关闭本接入包创建的后台预览，不会关闭前台窗口。")
            if (
                record.get("preview_released")
                or record.get("state") == "preview_closed"
            ):
                return result_for(record)
            if record["state"] in TERMINAL - {
                "official_success",
                "official_failure",
                "cancelled",
            }:
                raise Problem(
                    "该任务已经尝试发送，结果未确定。为避免中断，不关闭预览。"
                )
            from bs_control import close_watcher

            close_watcher(self.port, record)
            answer = self.port.perform(record, "close_preview")
            if not answer.get("ok") and answer.get("reason") != "not_running":
                raise Problem("未能确认后台预览已关闭。未向打印机发送任何取消操作。")
            record["preview_released"] = True
            if record["state"] not in TERMINAL:
                record.update(state="preview_closed", key="", expires=0)
                record.pop("review_id", None)
                record.pop("review", None)
            save_record(record)
            return result_for(record)

    def cancel_print(self, request_id, printer_name, confirm_cancel):
        from bs_control import cancel_record

        with job_lock():
            record = load_record(request_id)
            if (
                confirm_cancel is not True
                or record.get("review", {}).get("printer_name") != printer_name
            ):
                raise Problem(
                    "需要用户确认停止这台打印机上的本次任务，并指定完整设备名。"
                )
            if record["state"] == "cancelled":
                return result_for(record)
            if (
                record["state"] not in TERMINAL
                or not record.get("attempted_at")
                or record["state"] == "official_failure"
            ):
                raise Problem("没有可核对的已提交任务，未向设备发送停止请求。")
            cancel_record(self, record)
            return result_for(record)

    def send_print(
        self,
        request_id,
        review_id,
        printer_name,
        confirm_send,
        bed_clear,
        material_checked,
        accept_color_difference=False,
        cancel_after_send=False,
        accept_petg_cf_ams_a_bend=False,
        confirm_door_closed=False,
        door_closed_checked_at=None,
        confirm_h2c_left_pa_loaded=False,
        left_pa_checked_at=None,
        accept_h2c_pa_softening=False,
    ):
        with job_lock():
            record = load_record(request_id)
            if record["state"] in TERMINAL:
                return result_for(record)
            if any(v is not True for v in (confirm_send, bed_clear, material_checked)):
                raise Problem("请明确确认发送意图、目标机器已清盘和实际材料映射。")
            if (
                record["state"] != "ready"
                or not review_id
                or review_id != record.get("review_id")
                or time.time() >= record.get("expires", 0)
            ):
                raise Problem("当前核对编号已失效，请重新查询 get_print_status。")
            if payload_digest(record) != record["digest"]:
                raise Problem("核对后切片文件发生变化，禁止发送。")
            self.check()
            previous = record.get("review", {})
            if previous.get("printer_name") != printer_name:
                raise Problem("输入设备名与核对的目标不一致。")

            def verify_notices(review):
                require_bend_ack(review, accept_petg_cf_ams_a_bend)
                require_door(review, confirm_door_closed, door_closed_checked_at)
                require_left_pa(
                    review,
                    confirm_h2c_left_pa_loaded,
                    left_pa_checked_at,
                    accept_h2c_pa_softening,
                    cancel_after_send,
                )

            verify_notices(previous)
            if previous.get("color_mismatch") and accept_color_difference is not True:
                raise Problem("官方提示颜色不一致，请先核对并明确是否接受。")
            if record.get("background") is not True:
                raise Problem("本单不属于后台预览，未发送。")
            from bs_control import close_watcher, connect

            # The official device view has to identify this exact, idle printer.
            # Only the explicitly requested stop test keeps its watcher armed.
            try:
                connect(self, record, True)
            finally:
                if not cancel_after_send:
                    close_watcher(self.port, record)
            choices = self._printers(record)
            if (
                not choices.get("ok")
                or choices.get("phase") != "choices"
                or choices.get("devices", []).count(printer_name) != 1
            ):
                raise Problem(
                    "官方列表中无法唯一识别这台设备，未发送。请核对设备全名。"
                )
            frame = self.port.perform(record, "observe")
            current = normalize(frame, record)
            if (
                current["state"] != "ready"
                or current.get("printer_name") != printer_name
                or fingerprint(frame, current) != record.get("key")
            ):
                raise Problem(
                    "设备、窗口、材料或打印选项发生变化，未发送。请重新核对。"
                )
            verify_notices(current)
            if current.get("color_mismatch") and accept_color_difference is not True:
                raise Problem("官方提示颜色不一致，需单独核对并接受此差异。")
            if (
                time.time() >= record.get("expires", 0)
                or payload_digest(record) != record["digest"]
            ):
                raise Problem("最终核对已过期或文件有变化，未发送。")
            self.check()
            record["state"] = "attempting"
            checks = current.get("warning_ack_required", [])
            if checks:
                record["acknowledged_warnings"] = list(checks)
            if DOOR_ACK in checks:
                record["door_closed_checked_at"] = door_closed_checked_at
            if PA_LOADED in checks:
                record["left_pa_checked_at"] = left_pa_checked_at
            record["cancel_after_send"] = bool(cancel_after_send)
            record["submitted_dialog"] = frame["dialog"]
            record["attempted_at"] = int(time.time())
            record.pop("review_id", None)
            save_record(record)
            self.check()
            try:
                answer = self.port.perform(
                    record,
                    "send",
                    stamp=frame["stamp"],
                    printer=printer_name,
                    task=current["task_name"],
                    machine=current["machine"],
                    ack="confirmed-single-plate",
                    ack_bend="same-single-notice"
                    if (
                        accept_petg_cf_ams_a_bend is True
                        and not cancel_after_send
                        and current.get("warning_ack_required") == [BEND_ACK]
                        and not current.get("color_mismatch")
                    )
                    else "",
                    stop_test="yes" if cancel_after_send else "no",
                )
            except (
                OSError,
                Problem,
                TimeoutError,
                subprocess.SubprocessError,
                ValueError,
            ):
                answer = {}
            if (
                answer.get("invoked") is False
                and answer.get("reason") == "precondition_changed"
            ):
                record["state"] = "needs_review"
                record["key"] = ""
                record["last_message"] = (
                    "最终复核时界面有变化，未触发发送。请重新核对。"
                )
            else:
                receipt = answer.get("receipt")
                record["state"] = (
                    receipt
                    if receipt
                    in (
                        "official_success",
                        "official_failure",
                        "sending",
                        "operator_needed",
                    )
                    else "unknown"
                )
                record["last_message"] = RECEIPT_TEXT[record["state"]]
            save_record(record)
            if cancel_after_send and record["state"] in TERMINAL - {"official_failure"}:
                from bs_control import cancel_record

                cancel_record(self, record, armed=True)
            return result_for(record)
