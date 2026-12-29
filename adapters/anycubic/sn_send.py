"""Prepare and submit a single, reviewed print through Slicer Next's own desktop UI."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from sn_config import Problem, home, jobs_root, local_path, write_json
from sn_files import MIB, inspect_gcode
from sn_jobs import _env, _start, get_job, job_lock, need_exe

REVIEW_SECONDS = 180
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
STEM = re.compile(r"SN[A-Z0-9]{12}")
BLOCKERS = (
    "未找到可用打印机",
    "打印机已离线",
    "打印机当前离线",
    "打印机忙碌",
    "机型不匹配",
    "不支持发起打印",
    "未连接,无法",
    "无法多色打印",
    "未检测到ACE",
    "无法打印多色",
    "外置料架耗材不可用",
    "无法识别模型",
    "与外置料架耗材不匹配",
    "未知耗材",
    "设备列表加载失败",
    "请在发送打印前",
    "待清盘",
    "确认清盘",
    "全部清盘",
    "请先完成耗材配置",
    "未选择打印机",
    "任务名不能为空",
    "未登录",
    "打印机断开",
    "设备离线",
    "正在打印",
    "已断开",
    "无法发起打印",
)
COLOR = ("材料颜色映射不一致", "颜色不一致", "可能导致模型混色")


def new_stem():
    return "SN" + secrets.token_hex(6).upper()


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
    return request_dir(record["request_id"]) / (stem + ".gcode")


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
    path = payload_file(record)
    meta = path.with_suffix(".gcode.metadata")
    return digest(path) + (":" + digest(meta) if meta.exists() else "")


def input_file(job_id, gcode_path, plate):
    if bool(job_id) == bool(gcode_path):
        raise Problem("请只传一个已完成的 job_id 或一个官方单盘 gcode_path。")
    if not isinstance(plate, int) or not 1 <= plate <= 100:
        raise Problem("盘号应为 1 到 100。")
    if job_id:
        job = get_job(job_id)
        if (
            job.get("action") != "slice"
            or job.get("state") != "completed"
            or not any(item.get("plate") == plate for item in job.get("plates", []))
        ):
            raise Problem("找不到指定盘的完整切片。")
        file = jobs_root() / job_id / f"plate_{plate}.gcode"
        if (
            file.resolve().parent != (jobs_root() / job_id).resolve()
            or file.is_symlink()
        ):
            raise Problem("切片不在任务目录中。")
    else:
        if plate != 1:
            raise Problem("直接指定 G-code 时仅能发送这一份文件，不要另传盘号。")
        file = local_path(gcode_path)
    if file.suffix.lower() != ".gcode" or not 0 < file.stat().st_size <= 1024 * MIB:
        raise Problem("只允许 1 GB 以内的本机单盘 G-code。")
    return file


def source_summary(path):
    data = inspect_gcode(str(path))
    if (
        not data.get("generator", "").startswith("AnycubicSlicerNext ")
        or not data.get("printer", "").startswith("Anycubic ")
        or not data.get("layers")
        or not data.get("nozzle_mm")
    ):
        raise Problem("未识别到官方 Slicer Next 的机型、喷嘴或层数，请先重新切片。")
    match = re.fullmatch(r"(Anycubic .+?) ([0-9.]+) nozzle", data["printer"])
    if not match or abs(float(match[2]) - float(data["nozzle_mm"])) > 1e-6:
        raise Problem("无法可靠识别该机型和喷嘴，未生成发送任务。")
    data.pop("file", None)
    return data, match[1]


def helper_path():
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2] / "build/desktop"
    )
    return base / "SlicerNextDesktop.exe"


class DesktopPort:
    def start(self, exe, file, background):
        if background:
            from sn_background import start_preview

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
        timeout = 48 if op == "send" else 18
        if record.get("background"):
            from sn_background import run_helper

            try:
                response = run_helper(helper, record["stem"], raw, timeout)
            except Problem as err:
                if getattr(err.__cause__, "winerror", None) == 2:
                    return {"ok": False, "reason": "not_running"}
                raise
            if op == "close_preview":
                from sn_background import collect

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
        return value


def normalize(frame, record):
    """Map only known roles and text inside the current, origin-checked remote-print WebView."""
    if frame.get("reason") in ("not_running", "different_app"):
        return {
            "state": "preview_closed",
            "warnings": [
                "原预览进程已经退出或变化。请先在官方工作台确认没有提交，再使用新编号准备。"
            ],
        }
    if not frame.get("ok") or frame.get("phase") != "dialog":
        if record.get("background"):
            return {
                "state": "waiting_for_dialog",
                "warnings": [
                    "官方后台打印页尚未就绪。请先查询同一编号。若需手动登录或处理弹窗，请关闭未提交的后台预览，检查官方客户端后用前台模式重新准备。"
                ],
            }
        return {
            "state": "waiting_for_dialog",
            "warnings": [
                "请在本次打开的单盘预览中点击“远程打印”，等候官方窗口加载后重新查询。"
            ],
        }
    rows = [r for r in frame["rows"] if not r.get("off")]
    names = [r["name"].strip() for r in rows]
    warnings = [s for s in names if any(x in s for x in BLOCKERS + COLOR)]
    danger = any(any(word in s for word in BLOCKERS) for s in names)
    color = any(any(word in s for word in COLOR) for s in names)
    dialogs = [r for r in rows if r["kind"] == "Window"]
    send = [r for r in rows if r["kind"] == "Button" and r["name"] == "发送打印"]
    selectors = [i for i, r in enumerate(rows) if r["kind"] == "ComboBox"]
    if (
        len(dialogs) != 1
        or dialogs[0]["name"] != "开始打印"
        or len(send) != 1
        or len(selectors) != 1
        or names.count("请选择打印机") != 1
        or names.count("打印任务：") != 1
        or names.count("for") != 1
    ):
        return {
            "state": "needs_review",
            "warnings": warnings
            or ["官方窗口结构变化或有额外确认弹窗，请在官方客户端核对。"],
        }
    label = names.index("打印任务：")
    machine_at = names.index("for") + 1
    printer_at = selectors[0] + 1
    heading = names.index("请选择打印机")
    if (
        not label + 1 < machine_at < heading < printer_at < len(rows)
        or rows[printer_at]["kind"] != "Text"
        or rows[machine_at]["kind"] != "Text"
    ):
        raise Problem("无法可靠识别任务、机型或设备。")
    task = names[label + 1]
    printer = names[printer_at]
    machine = names[machine_at]
    if not re.fullmatch(re.escape(record["stem"]) + r"(?:-\d{6,14})?", task):
        raise Problem("官方窗口当前任务名与本次待发文件不同，已停止。")
    if machine != record["machine"]:
        raise Problem("官方窗口显示的机型与切片不一致，已停止。")
    materials = [
        r["name"].strip()
        for r in rows[machine_at + 1 : heading]
        if r["kind"] == "Button" and r["name"].strip()
    ]
    choices = {
        r["name"]: r["toggle"] == "On" for r in rows if r.get("toggle") in ("On", "Off")
    }
    missing_slots = any(
        r["kind"] == "Text" and r["name"].strip() == "未连接"
        for r in rows[printer_at + 1 :]
    )
    if missing_slots:
        warnings.append(
            "官方料槽栏显示未连接。任务材料编号不是实际槽号，请确认机器的实际进料和材料类型。"
        )
        if len(materials) != 1:
            warnings.append("没有可核对的槽位信息，已阻止多耗材发送。")
            danger = True
    if not printer or printer in ("-", "选择打印机", "未连接", "请选择打印机"):
        warnings.append("请先在官方界面指定目标打印机。")
        danger = True
    if not materials or any(s.endswith(" -") for s in materials):
        warnings.append(
            "请用 list_filament_slots 查询可选槽位，核对材料后按需用 set_filament_slot 指定本盘映射。"
        )
        danger = True
    if len(materials) > 1 and any("查看全部" in s for s in materials):
        warnings.append("耗材列表被折叠，请在官方窗口展开后核对。")
        danger = True
    if not send[0].get("enabled") or not send[0].get("invoke"):
        warnings.append("官方“发送打印”按钮暂不可用。")
        danger = True
    if (
        any(r["kind"] in ("ListItem", "List", "MenuItem", "Edit") for r in rows)
        or rows[-1] != send[0]
    ):
        warnings.append("请先完成并关闭正在编辑的列表。")
        danger = True
    if not frame.get("stamp"):
        danger = True
    return {
        "state": "needs_review" if danger else "ready",
        "machine": machine,
        "printer_name": printer,
        "task_name": task,
        "materials": materials,
        "slot_status": "not_reported" if missing_slots else "check_menu",
        "options": choices,
        "warnings": list(dict.fromkeys(warnings)),
        "color_mismatch": color,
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
    public["device_verified"] = False
    if status == "ready" and time.time() < record.get("expires", 0):
        public["review_id"] = record["review_id"]
        public["expires_in"] = max(0, int(record["expires"] - time.time()))
    if status in TERMINAL:
        public["next_step"] = (
            "官方客户端提示任务发送成功。实际启动和完成需看打印机或官方工作台。"
            if status == "official_success"
            else "已记录提交尝试。请在官方工作台核对，勿换编号重复发送。"
        )
        if status == "cancelled":
            public["next_step"] = "已停止。官方工作台已回读空闲。请勿重复发送。"
        elif record.get("cancellation"):
            public["next_step"] = "未核实停止结果。请立即查看官方工作台，勿重复发送。"
    return public


class PrintService:
    def __init__(self, port=None, check=None):
        self.port = port or DesktopPort()
        self.check = check or (lambda: None)

    def _review(self, record, frame):
        review = normalize(frame, record)
        record.pop("last_message", None)
        key = fingerprint(frame, review)
        if key != record.get("key") or time.time() >= record.get("expires", 0):
            record.pop("review_id", None)
            record["expires"] = 0
            if review["state"] == "ready":
                record["review_id"] = secrets.token_hex(12)
                record["expires"] = time.time() + REVIEW_SECONDS
        record.update({"state": review["state"], "review": review, "key": key})
        save_record(record)
        return result_for(record)

    def _read(self, record, open_review=False):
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
            return self._review(record, self.port.perform(record, "observe"))
        end = time.monotonic() + 50
        opened = False
        while True:
            self.check()
            frame = self.port.perform(record, "observe")
            if frame.get("phase") == "dialog":
                if any(r["name"] == "发送打印" for r in frame["rows"]):
                    return self._review(record, frame)
            elif (
                frame.get("phase") == "preview" and frame.get("enabled") and not opened
            ):
                opened = True
                self.port.perform(record, "open_review")
            if time.monotonic() > end or frame.get("reason") in (
                "different_app",
                "not_running",
            ):
                return self._review(record, frame)
            time.sleep(0.65)

    def prepare_print(
        self, request_id, job_id="", plate=1, gcode_path="", background=True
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
                return self._read(record, open_review=True)
            exe = need_exe()
            original = input_file(job_id, gcode_path, plate)
            summary, machine = source_summary(original)
            original_hash = digest(original)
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
            meta = original.with_suffix(".gcode.metadata")
            if (
                meta.is_file()
                and not meta.is_symlink()
                and 0 < meta.stat().st_size <= 8 * MIB
            ):
                shutil.copyfile(meta, staged.with_suffix(".gcode.metadata"))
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
            return self._read(load_record(request_id))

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

    def list_printers(self, request_id):
        with job_lock():
            record = self._pending(request_id)
            reply = self.port.perform(record, "expand")
            if not reply.get("ok") or reply.get("phase") != "choices":
                raise Problem(
                    "官方设备列表尚未就绪，请检查登录状态、网络和远程打印窗口。"
                )
            return {
                "request_id": request_id,
                "devices": reply["devices"],
                "source": "official_desktop",
                "note": "仅列出官方选择器返回的设备，名称不代表在线或可打印。",
            }

    def select_printer(self, request_id, printer_name):
        with job_lock():
            record = self._pending(request_id)
            choices = self.port.perform(record, "expand")
            if choices.get("devices", []).count(printer_name) != 1:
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
                "官方窗口未提供可识别的 ACE 槽位菜单，请检查设备、耗材和窗口状态。"
            )
        return result["slots"]

    def list_filament_slots(self, request_id, material_index=1):
        with job_lock():
            record = self._pending(request_id)
            fields = self._slot_fields(record, material_index)
            options = self._slot_menu(record, fields)
            return {
                "request_id": request_id,
                "material_index": material_index,
                "printer_name": fields["printer"],
                "mapping": fields["label"],
                "slots": options,
                "slot_status": "available" if options else "not_reported",
                "note": "仅列出官方窗口中的槽位、材料名称和可选状态。颜色、实际装料仍需核对。"
                if options
                else "官方料槽栏显示未连接。单色任务请核对实际进料，不能按任务材料编号推断 ACE 或装料状态。",
            }

    def set_filament_slot(
        self, request_id, printer_name, material_index, slot, material
    ):
        with job_lock():
            record = self._pending(request_id)
            fields = self._slot_fields(record, material_index, printer_name)
            options = self._slot_menu(record, fields)
            chosen = [x for x in options if x["slot"] == slot]
            if (
                len(chosen) != 1
                or not chosen[0]["enabled"]
                or chosen[0]["material"] != material
                or material in ("", "-")
            ):
                raise Problem("目标槽位未启用或材料名称不一致，未更改映射。")
            record.update(key="", expires=0, state="needs_review")
            record.pop("review_id", None)
            save_record(record)
            self.check()
            result = self.port.perform(
                record, "set_slot", slot=slot, material=material, **fields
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
                or not mappings[material_index - 1].endswith(" " + str(slot))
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
            from sn_control import close_watcher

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
        from sn_control import cancel_record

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
            if previous.get("color_mismatch") and accept_color_difference is not True:
                raise Problem("官方提示颜色不一致，请先核对并明确是否接受。")
            if record.get("background") is not True:
                raise Problem("本单不属于后台预览，未发送。")
            from sn_control import connect, close_watcher

            # The official device view has to identify this exact, idle printer.
            # Only the explicitly requested stop test keeps its watcher armed.
            try:
                connect(self, record, True)
            finally:
                if not cancel_after_send:
                    close_watcher(self.port, record)
            choices = self.port.perform(record, "expand")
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
            if current.get("color_mismatch") and accept_color_difference is not True:
                raise Problem("官方提示颜色不一致，需单独核对并接受此差异。")
            if (
                time.time() >= record.get("expires", 0)
                or payload_digest(record) != record["digest"]
            ):
                raise Problem("最终核对已过期或文件有变化，未发送。")
            self.check()
            record["state"] = "attempting"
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
                from sn_control import cancel_record

                cancel_record(self, record, armed=True)
            return result_for(record)
