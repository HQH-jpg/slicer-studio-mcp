"""Local brand adapter, called only through the unified MCP router."""

from __future__ import annotations

from bs_catalog import BED_TYPES, KINDS, get_catalog
from bs_config import (
    VERSION,
    Problem,
    file_info,
    find_slicer,
    jobs_root,
)
from bs_jobs import (
    get_job,
    inspect_gcode,
    inspect_model,
    list_jobs,
    need_exe,
    open_in_slicer,
    plate_image,
    run_job,
)
from bs_send import PrintService, helper_path


def text(help_text, size=240):
    return {
        "type": "string",
        "minLength": 1,
        "maxLength": size,
        "description": help_text,
    }


def obj(props, required=()):
    return {
        "type": "object",
        "properties": props,
        "required": list(required),
        "additionalProperties": False,
    }


def number(a, b):
    return {"type": "integer", "minimum": a, "maximum": b}


KIND = {
    "type": "string",
    "enum": list(KINDS),
    "description": "machine 是机型和喷嘴，process 是工艺，filament 是耗材。",
}
PRINTER = text(
    "list_presets 返回的 machine id，含喷嘴规格。除保留 3MF 工程参数外必填。"
)
PATH = text("本机绝对路径。请选择用户提供或本次任务生成的可信文件。", 2048)
JOB = text("本接入包生成的 job_id。", 64)
REQUEST = {
    **text("本次发送的唯一编号，由客户端生成并保留，同一请求使用相同编号。", 64),
    "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$",
    "minLength": 6,
}
TARGET = text("从本次官方打印窗口读取的完整且唯一设备名，不能用机型代替。", 180)
REVIEW = text("最新核对结果中的 review_id，有效期 180 秒。", 64)
PRINT_TOOLS = {
    "prepare_print": (
        "仅在用户希望准备发送时使用。传入切片 job_id 和盘号，或指定一个可信的官方单盘 .gcode.3mf。启动独立的官方打印预览，读取任务、设备、材料和选项，不发送。保留 request_id。",
        obj(
            {
                "request_id": REQUEST,
                "job_id": JOB,
                "plate": number(1, 100),
                "gcode_path": PATH,
                "background": {
                    "type": "boolean",
                    "default": True,
                    "description": "只在隔离的后台桌面准备预览。",
                },
                "confirm_unsent_and_reopen": {
                    "type": "boolean",
                    "default": False,
                    "description": "仅拓竹原请求明确未提交且预览已退出时使用。先查设备、历史和台账确认未在前台或其他渠道派发。沿用原请求、原切片和盘号恢复后台预览，不会发送。回执不明时禁止使用。",
                },
            },
            ["request_id"],
        ),
    ),
    "get_print_review": (
        "仅经用户允许时调用。返回本单官方发送页、打印机菜单或耗材菜单的局部 PNG。原单 operator_needed 可用 followup 只看唯一确认子窗。可能包含设备名和模型图。不会截取桌面、摄像头或设备页。",
        obj(
            {
                "request_id": REQUEST,
                "view": {
                    "type": "string",
                    "enum": ["dialog", "printers", "slots", "followup"],
                    "default": "dialog",
                },
                "material_index": number(1, 16),
            },
            ["request_id"],
        ),
    ),
    "list_printers": (
        "临时展开本次任务在官方远程打印页的设备列表，返回可见名称。显示名称不能证明设备在线、空闲或已清盘。",
        obj({"request_id": REQUEST}, ["request_id"]),
    ),
    "select_printer": (
        "在本次官方窗口选中完整名称唯一的打印机，重新读取设备与槽位。不会提交打印。",
        obj(
            {"request_id": REQUEST, "printer_name": TARGET},
            ["request_id", "printer_name"],
        ),
    ),
    "list_filament_slots": (
        "打开官方耗材菜单，列出当前设备的 AMS 槽位、材料与可选状态。material_index 为界面上的材料卡序号，先左后右，按行从 1 起。slot 为本次菜单中的返回序号，须同时核对 label、side 和 material。",
        obj({"request_id": REQUEST, "material_index": number(1, 16)}, ["request_id"]),
    ),
    "set_filament_slot": (
        "按用户指定调整本盘映射。填写官方窗口中从左到右的材料卡序号、list_filament_slots 的 slot 序号和准确材料标签。操作后读回，不启动打印或进退料。",
        obj(
            {
                "request_id": REQUEST,
                "printer_name": TARGET,
                "material_index": number(1, 16),
                "slot": {
                    "anyOf": [
                        {
                            "type": "string",
                            "pattern": "^(?:[A-Z][1-9][0-9]?|HT-[A-Z]|Ext)$",
                        },
                        number(1, 99),
                    ],
                    "description": "优先用唯一可选的官方标签，如 A2 或 Ext。数字则指本次菜单返回的 slot 序号。",
                },
                "material": text("list_filament_slots 返回的确切材料名。", 48),
            },
            ["request_id", "printer_name", "material_index", "slot", "material"],
        ),
    ),
    "list_print_requests": (
        "列出接入包保存的最近发送请求，找回 request_id。只显示本地快照，请再用 get_print_status 核实。",
        obj({"limit": number(1, 50)}),
    ),
    "close_print_preview": (
        "释放本接入包创建的独立后台预览。不会关闭前台项目，不向设备发送取消。正在发送或结果不明时拒绝关闭。",
        obj({"request_id": REQUEST}, ["request_id"]),
    ),
    "get_print_status": (
        "发送前重新核对官方页面。发送后查询本地回执和仍可见的官方发送结果，不重复提交，不证明实机已开打。",
        obj({"request_id": REQUEST}, ["request_id"]),
    ),
    "get_printer_status": (
        "只读核对本单目标在官方设备页的状态。仅在使用完整设备名且该设备与后台设备页一致时返回空闲、打印中和是否本单。不会操作打印机，首次启动可能需数分钟。",
        obj(
            {"request_id": REQUEST, "printer_name": TARGET},
            ["request_id", "printer_name"],
        ),
    ),
    "cancel_print": (
        "在官方设备页停止用本接入包提交的指定任务。仅经用户明确要求取消才可用。核对设备、机型和本次任务名后确认停止，读回空闲状态。不得停止其他任务。",
        obj(
            {
                "request_id": REQUEST,
                "printer_name": TARGET,
                "confirm_cancel": {
                    "type": "boolean",
                    "description": "用户已明确授权停止本次任务。",
                },
            },
            ["request_id", "printer_name", "confirm_cancel"],
        ),
    ),
    "send_print": (
        "会通过官方客户端真实发送这一盘，可能直接启动打印。仅在用户明确指定设备与任务、确认已清盘并核对耗材后使用。按最新核对信息填写。结果不明时保留原编号并查询状态，禁止换编号补发。",
        obj(
            {
                "request_id": REQUEST,
                "review_id": REVIEW,
                "printer_name": TARGET,
                "confirm_send": {
                    "type": "boolean",
                    "description": "用户已授权立即发送这一盘到这台设备。",
                },
                "bed_clear": {
                    "type": "boolean",
                    "description": "用户已确认目标打印机平台清空且可安全开打。",
                },
                "material_checked": {
                    "type": "boolean",
                    "description": "用户已核对实际耗材、料架或槽位和打印选项。料槽栏未连接时，切片标签不能证明实际装料。",
                },
                "cancel_after_send": {
                    "type": "boolean",
                    "default": False,
                    "description": "只用于用户明确要求的真实发送后立即取消测试。先核对后台设备页空闲，再提交并只停止同名任务。仍可能短暂预热或运动。普通打印请省略。",
                },
                "confirm_door_closed": {
                    "type": "boolean",
                    "default": False,
                    "description": "仅用于回执要求关门核验的 H2D 外挂 PPS-CF 高温板或 H2C 左外挂 PA 纹理板。必须从传感器或现场核实本机已关门，不能代替其他提示的确认。",
                },
                "confirm_h2c_left_pa_loaded": {
                    "type": "boolean",
                    "default": False,
                    "description": "仅限本盘明确要求此项时。已核实 H2C 左挤出机已装入本盘所用的同一卷外挂 PA 且不在换料。仅有 PA 卡片或颜色相同不足以确认。",
                },
                "left_pa_checked_at": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "实际核实本机左喷已装入目标外挂 PA 的 Unix 秒，120 秒内有效。不得用提交时间替代。",
                },
                "accept_h2c_pa_softening": {
                    "type": "boolean",
                    "default": False,
                    "description": "仅在用户明确接受本盘左喷 PA 软化提示，且已核实实际耗材与料路后设为 true。不可代替退料、关门核实或接受其他警告。",
                },
                "door_closed_checked_at": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "实际核实目标打印机已关门的 Unix 秒。仅当本盘需要关门确认时传入，120 秒内有效，不得用当前时间伪造核验时间。",
                },
                "accept_petg_cf_ams_a_bend": {
                    "type": "boolean",
                    "default": False,
                    "description": "仅限本盘 H2D 单料 PETG-CF 精确映射 AMS-A 且回执要求此项。用户明确接受弯管易断提示才传 true。普通发送时可继续一次相同原文的打印前检查，不勾选不再显示，不能豁免退料、色差或其他告警。",
                },
                "accept_color_difference": {
                    "type": "boolean",
                    "description": "仅在用户明确接受本次颜色差异时设为 true。",
                },
            },
            [
                "request_id",
                "review_id",
                "printer_name",
                "confirm_send",
                "bed_clear",
                "material_checked",
            ],
        ),
    ),
}
COMMON = {
    "models": {
        "type": "array",
        "items": PATH,
        "minItems": 1,
        "maxItems": 16,
        "description": "最多 16 个 STL、OBJ，或单个 3MF。按原尺寸处理。STEP 请先在官方界面另存为 3MF。",
    },
    "printer": PRINTER,
    "process": text("兼容该喷嘴的工艺 id，省略则用所选机型默认项。"),
    "filament": text("兼容该喷嘴的耗材 id，省略则用所选机型默认项。"),
    "bed_type": {
        "type": "string",
        "enum": list(BED_TYPES),
        "description": "实际打印板材，未指定时采用该机型的官方默认值。保留工程时请省略。",
    },
    "keep_project": {
        "type": "boolean",
        "description": "仅单个 3MF。保留原工程的多色、机型和参数，此时省略 printer、process、filament 和 settings。",
    },
    "settings": obj(
        {
            "layer_height": {
                "type": "number",
                "minimum": 0.02,
                "maximum": 1,
                "description": "毫米，受喷嘴预设范围限制。",
            },
            "infill_percent": number(0, 100),
            "wall_loops": number(1, 20),
            "support": {"type": "boolean"},
        }
    ),
}
TOOLS = {
    "slicer_status": (
        "检查本机官方 Bambu Studio 版本、接入状态、预设数量和任务目录。不连接打印机。",
        obj({}),
    ),
    "list_presets": (
        "按名称、机型和喷嘴筛选本地预设。默认仅官方预设，指定 source=user 可查兼容的个人预设。",
        obj(
            {
                "kind": KIND,
                "search": text("名称中的关键词。"),
                "printer": PRINTER,
                "source": {"type": "string", "enum": ["system", "user", "all"]},
                "offset": number(0, 100000),
                "limit": number(1, 100),
            },
            ["kind"],
        ),
    ),
    "get_preset": (
        "读取指定预设的常用参数、默认项与兼容关系。",
        obj({"kind": KIND, "id": text("预设 id。")}, ["kind", "id"]),
    ),
    "inspect_model": (
        "检查本地模型。STL 和 OBJ 返回外形尺寸，3MF 返回盘数及可读的预设信息，STEP 检查文件头。",
        obj({"path": PATH}, ["path"]),
    ),
    "inspect_gcode": (
        "从本地 G-code 读取机型、层数、用料与预计时间，不执行任何指令。",
        obj({"path": PATH}, ["path"]),
    ),
    "arrange_models": (
        "使用官方切片器排版，在独立目录生成新的 3MF 工程。不会提交打印。",
        obj(COMMON, ["models"]),
    ),
    "slice_model": (
        "调用官方切片器离线切片，返回新的 3MF、各盘 G-code、预计时间和用料。现有 3MF 推荐 keep_project=true。不会提交打印。",
        obj(
            {
                **COMMON,
                "nozzle_side": {
                    "type": "string",
                    "enum": ["auto", "left", "right"],
                    "default": "auto",
                    "description": "双喷嘴单耗材切片可指定左或右喷嘴。保留工程时不覆盖原分配。",
                },
                "arrange": {
                    "type": "boolean",
                    "description": "默认对普通模型排版，3MF 默认保留盘面。",
                },
            },
            ["models"],
        ),
    ),
    "list_jobs": (
        "列出本接入包近期的本地排版和切片记录。",
        obj({"limit": number(1, 50)}),
    ),
    "get_job": (
        "按 job_id 查看本地任务状态和已生成文件。",
        obj({"job_id": JOB}, ["job_id"]),
    ),
    "preview_plate": (
        "读取已完成工程内的官方盘面预览 PNG，盘号从 1 起。",
        obj({"job_id": JOB, "plate": number(1, 100)}, ["job_id"]),
    ),
    "open_in_slicer": (
        "在用户要求查看时启动官方桌面程序，可打开本地模型、3MF 或 G-code。仅请求打开，不点击发送。",
        obj({"path": PATH}),
    ),
    **PRINT_TOOLS,
}
MUTATING = {"open_in_slicer", "slice_model", "arrange_models"} | (
    set(PRINT_TOOLS) - {"get_print_status", "list_print_requests"}
)


def status():
    exe = find_slicer()
    result = {
        "available": bool(exe),
        "executable": str(exe) if exe else None,
        "version": file_info(exe)[0] if exe else None,
        "bridge_version": VERSION,
        "transport": "stdio",
        "adapter_tools": len(TOOLS),
        "physical_print": True,
        "print_transport": "official_desktop",
        "sender_available": bool(exe and helper_path().is_file()),
        "background_print": True,
        "cancel_print_supported": True,
        "physical_tested": False,
        "send_requirements": "官方简体中文界面、简体中文与英文 Windows OCR、可远程打印的设备、已登录的桌面会话、核对并确认单盘。请按每盘实际设备回读核实结果。",
        "jobs_folder": str(jobs_root()),
        "profiles": get_catalog(exe).counts() if exe else {},
    }
    if not exe:
        result["hint"] = "在工作台的设置中选择官方 bambu-studio.exe。"
    return result


def dispatch(name, params, check=None):
    if name == "slicer_status":
        return status()
    if name in PRINT_TOOLS:
        return getattr(PrintService(check=check), name)(**params)
    if name == "list_presets":
        return get_catalog(need_exe()).search(**params)
    if name == "get_preset":
        return get_catalog(need_exe()).summary(
            params["kind"], params["id"], details=True
        )
    if name in ("slice_model", "arrange_models"):
        return run_job(
            "slice" if name == "slice_model" else "arrange", check=check, **params
        )
    if name == "preview_plate":
        return plate_image(**params)
    funcs = {
        "inspect_model": inspect_model,
        "inspect_gcode": inspect_gcode,
        "list_jobs": list_jobs,
        "get_job": get_job,
        "open_in_slicer": open_in_slicer,
    }
    if name in funcs:
        return funcs[name](**params)
    raise Problem("没有这个工具。")
