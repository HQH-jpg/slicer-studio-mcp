"""Offline runs in fresh working directories. Never dispatches a print."""

from __future__ import annotations

from studio_common import serialized_launch

import ctypes
import hashlib
import json
import math
import mmap
import msvcrt
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from bs_catalog import bed_id, get_catalog, supported_bed
from bs_config import (
    Problem,
    file_info,
    find_slicer,
    home,
    jobs_root,
    local_path,
    write_json,
)
from bs_files import MIB, inspect_gcode, inspect_model, model_path

JOB_RE = re.compile(r"\d{8}-\d{6}-[a-f0-9]{10}")
MAX_SECONDS = 900


def restore_normals(file):
    """Fill missing vectors in a staged binary STL, preserving all coordinates."""
    if file.suffix.lower() != ".stl" or file.stat().st_size < 134:
        return 0
    count = 0
    with file.open("r+b") as handle, mmap.mmap(handle.fileno(), 0) as data:
        faces = struct.unpack_from("<I", data, 80)[0]
        if 84 + 50 * faces != len(data):
            return 0
        for start in range(84, len(data), 50):
            if data[start : start + 12] != bytes(12):
                continue
            a, b, c, d, e, f, g, h, i = struct.unpack_from("<9f", data, start + 12)
            u, v, w = d - a, e - b, f - c
            r, s, t = g - a, h - b, i - c
            x, y, z = v * t - w * s, w * r - u * t, u * s - v * r
            length = math.hypot(x, y, z)
            if length > 0 and math.isfinite(length):
                struct.pack_into("<3f", data, start, x / length, y / length, z / length)
                count += 1
    return count


def need_exe():
    exe = find_slicer()
    if not exe:
        raise Problem("未找到官方 Bambu Studio。请先安装，再从接入面板选择程序。")
    return exe


@contextmanager
def job_lock():
    home().mkdir(parents=True, exist_ok=True)
    with (home() / "active.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Problem(
                "已有接入任务运行中，请先调用 list_jobs 查看状态，勿重复提交。"
            ) from None
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _first_number(value, default):
    if not value:
        return default
    return float(value[0] if isinstance(value, list) else value)


def apply_settings(profiles, settings):
    machine = profiles["machine"]
    process = profiles["process"]
    if not isinstance(settings, dict):
        raise Problem("settings 需为对象。")
    for field, value in settings.items():
        if field == "layer_height":
            low = _first_number(machine.get("min_layer_height"), 0.04)
            high = _first_number(machine.get("max_layer_height"), 0.8)
            if type(value) not in (int, float) or not low <= value <= high:
                raise Problem(f"所选喷嘴层高需在 {low:g} 至 {high:g} 毫米之间。")
            process[field] = str(value)
        elif field == "infill_percent" and type(value) is int and 0 <= value <= 100:
            process["sparse_infill_density"] = f"{value}%"
        elif field == "wall_loops" and type(value) is int and 1 <= value <= 20:
            process[field] = str(value)
        elif field == "support" and type(value) is bool:
            process["enable_support"] = "1" if value else "0"
        else:
            raise Problem(
                "切片参数不支持或超出范围，仅可修改层高、填充百分比、墙层数与支撑开关。"
            )


@serialized_launch
def _start(args, cwd, env, gui=False):
    # PyInstaller adds the bundle directory to the DLL search path. Do not
    # pass its runtime DLLs to the installed, independent slicer process.
    frozen = getattr(sys, "frozen", False)
    if frozen:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(
            args,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            env=env,
            creationflags=0 if gui else subprocess.CREATE_NO_WINDOW,
        )
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)


def _env():
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "COMMONPROGRAMFILES",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "PUBLIC",
        "SYSTEMDRIVE",
        "COMSPEC",
        "PATH",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "ALLUSERSPROFILE",
        "USERNAME",
    }
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def _run(args, work, check):
    env = _env()
    for var, folder in [
        ("TEMP", "tmp"),
        ("TMP", "tmp"),
        ("APPDATA", "roaming"),
        ("LOCALAPPDATA", "local"),
    ]:
        (work / folder).mkdir(exist_ok=True)
        env[var] = str(work / folder)
    start = time.monotonic()
    child = _start(args, work, env)
    try:
        while True:
            try:
                rc = child.wait(timeout=0.4)
                break
            except subprocess.TimeoutExpired:
                if check:
                    check()
                if time.monotonic() - start > MAX_SECONDS:
                    raise Problem("离线切片超过 15 分钟，已终止本次切片进程。")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
    if rc:
        rc = ctypes.c_int32(rc).value
        raise Problem(
            f"官方切片器未完成任务（退出码 {rc}）。请核对模型尺寸、喷嘴、预设和盘面，或在软件里打开模型检查。"
        )


def _files(stage, mode, profiles, catalog, bed_type, unit=None):
    project = stage / "project.3mf"
    if not project.is_file():
        raise Problem("官方切片器未生成 3MF 工程，请检查模型、盘面和预设。")
    info = inspect_model(str(project))
    plates = []
    files = [project]
    if mode == "slice":
        from bs_plate import make_plate

        report_path = stage / "result.json"
        stats = {}
        if report_path.is_file() and report_path.stat().st_size < 32 * MIB:
            report = json.loads(report_path.read_bytes())
            if report.get("return_code", 0) != 0:
                raise Problem("官方报告有切片错误。")
            stats = {p["id"]: p for p in report.get("sliced_plates", []) if p.get("id")}

        found = []
        for p in stage.glob("plate_*.gcode"):
            m = re.fullmatch(r"plate_(\d+)\.gcode", p.name)
            if m:
                found.append((int(m[1]), p))
        if not found:
            raise Problem("切片器没有生成可识别的 G-code，未标记成功。")
        for index, p in sorted(found):
            data = inspect_gcode(str(p))
            if not data.get("layers") or not data.get(
                "generator", ""
            ).lower().startswith("bambustudio"):
                raise Problem("G-code 未通过层数或切片器来源核对。")
            if profiles and any(
                data.get(k) != profiles[v]["name"]
                for k, v in (
                    ("printer", "machine"),
                    ("process", "process"),
                    ("filament", "filament"),
                )
            ):
                raise Problem(
                    "实际 G-code 的机型、工艺或耗材与所选不符，已停止交付。多色工程请保留原工程参数。"
                )
            if bed_type and bed_id(data.get("bed_type")) != bed_id(bed_type):
                raise Problem("官方返回的板材类型与请求不一致，未生成可打印文件。")
            data["plate"] = index
            stat = stats.get(index, {})
            data["objects"] = len(stat.get("objects", []))
            if stat.get("filaments") and not data.get("filament_g"):
                data["filament_g"] = [v["total_used_g"] for v in stat["filaments"]]
                data["weight_g"] = round(sum(data["filament_g"]), 3)
            if stat.get("warning_message"):
                data["warnings"] = str(stat["warning_message"])[:350]
            data["file"] = str(p)
            model = catalog.models.get(data.get("model", ""))
            if model and supported_bed(
                data.get("bed_type"), model.get("not_support_bed_type", "").split(";")
            ):
                packaged = stage / f"plate_{index}.gcode.3mf"
                make_plate(project, data, model, packaged)
                if unit and (
                    data["filament_map"] != [unit] or data["extruders"] != [unit]
                ):
                    raise Problem("切片结果使用的喷嘴与所选侧别不一致，已停止交付。")
                files.append(packaged)
                with packaged.open("rb") as stream:
                    data["package_sha256"] = hashlib.file_digest(
                        stream, "sha256"
                    ).hexdigest()
                data["package"] = str(stage.parent / packaged.name)
            else:
                if unit:
                    raise Problem("无法核实该盘的喷嘴，已停止交付。")
                data["dispatch_note"] = (
                    "机型或板材无法按本机官方预设核实，仅提供离线结果。"
                )

            data["file"] = str(stage.parent / p.name)
            plates.append(data)
            files.append(p)
            meta = p.with_suffix(".gcode.metadata")
            if meta.is_file():
                files.append(meta)
    for p in files:
        if p.is_symlink() or (stage.parent / p.name).exists():
            raise Problem("任务输出路径冲突。")
        p.rename(stage.parent / p.name)
    return info, plates


def run_job(
    mode,
    models,
    printer="",
    process="",
    filament="",
    arrange=None,
    settings=None,
    keep_project=False,
    bed_type="",
    nozzle_side="auto",
    check=None,
):
    if (
        mode not in ("slice", "arrange")
        or not isinstance(models, list)
        or not 1 <= len(models) <= 16
    ):
        raise Problem("每次可传入 1 到 16 个模型。")
    exe = need_exe()
    paths = [model_path(v) for v in models]
    if any(p.suffix.lower() in (".step", ".stp") for p in paths):
        raise Problem(
            "当前官方命令行无法直接切 STEP。请用 open_in_slicer 打开文件，另存为 3MF 或 STL 后再切片。"
        )
    size = sum(p.stat().st_size for p in paths)
    if size > 1024 * MIB:
        raise Problem("本次模型总大小超过 1 GB。")
    is_project = any(p.suffix.lower() == ".3mf" for p in paths)
    if is_project and len(paths) != 1:
        raise Problem("3MF 工程请单独处理。")
    if settings is None:
        settings = {}
    catalog = get_catalog(exe)
    if nozzle_side not in ("auto", "left", "right"):
        raise Problem("喷嘴只能设为 auto、left 或 right。")
    unit = {"left": 1, "right": 2}.get(nozzle_side)
    if keep_project:
        if (
            not is_project
            or printer
            or process
            or filament
            or settings
            or bed_type
            or unit
        ):
            raise Problem(
                "保留工程设置仅适用于单个 3MF，不能同时指定其他机型、耗材或参数。"
            )
        profiles = None
    else:
        if not printer:
            raise Problem(
                "请用 list_presets 选择机型和喷嘴。已有 3MF 工程可选择 keep_project。"
            )
        profiles = catalog.select(printer, process, filament)
        if unit and (
            mode != "slice" or len(profiles["machine"].get("nozzle_diameter", [])) != 2
        ):
            raise Problem("指定左、右喷嘴仅适用于双喷嘴机型的单耗材切片。")
        apply_settings(profiles, settings)
        bed_type = catalog.bed(profiles["machine"], bed_type)
    if arrange is None:
        arrange = not is_project
    if mode == "arrange":
        arrange = True
    if type(arrange) is not bool:
        raise Problem("arrange 必须为布尔值。")
    for p in paths:
        info = inspect_model(str(p), geometry=False)
        if is_project and not keep_project and len(info.get("filaments", [])) > 1:
            raise Problem("检测到多耗材工程，请启用 keep_project 保留原工程参数。")
    with job_lock():
        now = datetime.now().astimezone()
        ident = now.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10]
        folder = jobs_root() / ident
        if shutil.disk_usage(home()).free < max(350 * MIB, size * 3):
            raise Problem("任务磁盘剩余空间不足。")
        folder.mkdir(parents=True, exist_ok=False)
        record = folder / "result.json"
        result = {
            "job_id": ident,
            "action": mode,
            "state": "running",
            "created": now.isoformat(timespec="seconds"),
            "slicer_version": file_info(exe)[0],
            "sent_to_printer": False,
            "arranged": arrange,
            "inputs": [p.name for p in paths],
            "keep_project": keep_project,
            "nozzle_side": nozzle_side,
            "settings": settings,
        }
        if profiles:
            result["bed_type"] = bed_type
            result["presets"] = {k: v["name"] for k, v in profiles.items()}
            if printer in catalog.corrected:
                result["default_note"] = (
                    "官方默认项指向其他机型，已选同名本机型预设，未修改原配置。"
                )
        write_json(record, result)
        try:
            with tempfile.TemporaryDirectory(
                prefix="work-", dir=folder, ignore_cleanup_errors=True
            ) as tmp:
                stage = Path(tmp)
                args = [str(exe)]
                if profiles:
                    args.extend(["--curr-bed-type", bed_type])
                    for kind, obj in profiles.items():
                        write_json(stage / (kind + ".json"), obj)
                    args += [
                        "--load-settings",
                        "machine.json;process.json",
                        "--load-filaments",
                        "filament.json",
                    ]
                staged = []
                for i, p in enumerate(paths, 1):
                    label = re.sub(r"[^\w. ()-]", "_", p.stem)[:50].rstrip(". ")
                    file = stage / f"{i:02d}_{label}{p.suffix.lower()}"
                    shutil.copyfile(p, file)
                    inspect_model(str(file), geometry=False)
                    repaired = restore_normals(file)
                    if repaired:
                        result["restored_stl_normals"] = (
                            result.get("restored_stl_normals", 0) + repaired
                        )
                    staged.append(str(file))
                args += ["--arrange", str(int(arrange))]
                if unit:
                    args += [
                        "--filament-map-mode",
                        "Manual",
                        "--filament-map",
                        str(unit),
                    ]
                if mode == "slice":
                    args += ["--slice", "0"]
                args += [
                    "--export-3mf",
                    "project.3mf",
                    "--outputdir",
                    str(stage),
                    *staged,
                ]
                _run(args, stage, check)
                info, plates = _files(stage, mode, profiles, catalog, bed_type, unit)
                result.update(
                    {
                        "state": "completed",
                        "project": str(folder / "project.3mf"),
                        "plates": plates,
                        "plate_count": info["plates"],
                        "total_weight_g": None,
                        "total_seconds": None,
                    }
                )
                if plates and all(v.get("weight_g") is not None for v in plates):
                    result["total_weight_g"] = round(
                        sum(v["weight_g"] for v in plates), 3
                    )
                if plates and all(v.get("seconds") is not None for v in plates):
                    result["total_seconds"] = sum(v["seconds"] for v in plates)
            write_json(record, result)
            return result
        except BaseException as exc:
            result["state"] = "failed"
            result["error"] = (
                str(exc) if isinstance(exc, Problem) else "任务中断或文件读取失败。"
            )
            write_json(record, result)
            if isinstance(exc, Problem):
                raise Problem(f"{exc} 任务编号 {ident}") from None
            raise


def _job_folder(job_id):
    if not isinstance(job_id, str) or not JOB_RE.fullmatch(job_id):
        raise Problem("无效的任务编号。")
    directory = jobs_root() / job_id
    if not directory.is_dir() or directory.resolve().parent != jobs_root().resolve():
        raise Problem("任务不存在。")
    return directory


def get_job(job_id):
    record = _job_folder(job_id) / "result.json"
    try:
        if record.is_symlink() or record.stat().st_size > MIB:
            raise ValueError
        obj = json.loads(record.read_text(encoding="utf-8"))
        if not isinstance(obj, dict) or obj.get("job_id") != job_id:
            raise ValueError
        return obj
    except (OSError, ValueError, RecursionError):
        raise Problem("找不到有效的任务记录。") from None


def list_jobs(limit=10):
    items = []
    for d in sorted(jobs_root().glob("*"), reverse=True):
        if len(items) >= limit:
            break
        try:
            info = get_job(d.name)
        except Problem:
            continue
        plates = info.get("plates")
        info["plate_numbers"] = (
            sorted(
                {
                    p["plate"]
                    for p in plates[:100]
                    if isinstance(p, dict)
                    and type(p.get("plate")) is int
                    and 1 <= p["plate"] <= 100
                }
            )
            if isinstance(plates, list)
            else []
        )
        items.append(
            {
                k: v
                for k, v in info.items()
                if k
                in (
                    "job_id",
                    "action",
                    "created",
                    "state",
                    "inputs",
                    "project",
                    "plate_numbers",
                    "plate_count",
                    "presets",
                    "settings",
                    "total_weight_g",
                    "total_seconds",
                    "error",
                )
            }
        )
    return {"items": items}


def plate_image(job_id, plate=1):
    folder = _job_folder(job_id)
    if get_job(job_id).get("state") != "completed" or not 1 <= plate <= 100:
        raise Problem("请指定已完成的任务与有效盘号。")
    project = folder / "project.3mf"
    try:
        if project.is_symlink():
            raise ValueError
        with zipfile.ZipFile(project) as z:
            item = z.getinfo(f"Metadata/plate_{plate}.png")
            if item.file_size > 4 * MIB:
                raise ValueError
            data = z.read(item)
            if (
                not data.startswith(b"\x89PNG\r\n\x1a\n")
                or len(data) < 32
                or max(struct.unpack(">II", data[16:24])) > 4096
            ):
                raise ValueError
            return data
    except (KeyError, ValueError, OSError, zipfile.BadZipFile):
        raise Problem("工程未提供该盘的 PNG 预览，请核对盘号。") from None


def open_in_slicer(path=""):
    exe = need_exe()
    args = [str(exe)]
    if path:
        real = local_path(path)
        if real.suffix.lower() == ".gcode":
            inspect_gcode(str(real))
        else:
            inspect_model(str(real), geometry=False)
        args.append(str(real))
    _start(args, exe.parent, _env(), gui=True)
    return {"launch_requested": True, "file": path, "sent_to_printer": False}
