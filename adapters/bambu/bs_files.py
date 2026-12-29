"""Read-only validation of local print artifacts. No archive is extracted."""

from __future__ import annotations

import json
import math
import re
import struct
import zipfile
from pathlib import PurePosixPath

from bs_catalog import has_script
from bs_config import Problem, local_path

MIB = 1024 * 1024
MODEL_TYPES = (".stl", ".3mf", ".step", ".stp", ".obj")
MAX_INPUT = 512 * MIB


def model_path(value):
    p = local_path(value)
    if p.suffix.lower() not in MODEL_TYPES or not 0 < p.stat().st_size <= MAX_INPUT:
        raise Problem(
            "支持本地 STL、OBJ、STEP、STP、3MF，单个模型须大于 0 且不超过 512 MB。"
        )
    return p


def _extents(points):
    low = [math.inf] * 3
    high = [-math.inf] * 3
    n = 0
    for coords in points:
        if len(coords) != 3:
            raise Problem("模型坐标不完整。")
        for axis, x in enumerate(coords):
            if not math.isfinite(x) or abs(x) > 1e7:
                raise Problem("模型含异常坐标。")
            low[axis] = min(low[axis], x)
            high[axis] = max(high[axis], x)
        n += 1
    if n < 3:
        raise Problem("没有读到有效的模型顶点。")
    return {
        "size_mm": [round(big - small, 5) for big, small in zip(high, low)],
        "vertices_read": n,
    }


def _text_vertices(handle, obj):
    faces = 0
    for line in handle:
        if len(line) > MIB:
            raise Problem("模型单行过长。")
        line = line.strip()
        if obj and line.startswith((b"f ", b"f\t")):
            faces += 1
        if line.startswith((b"v ", b"v\t") if obj else (b"vertex ", b"vertex\t")):
            yield tuple(float(v) for v in line.split()[1:4])
    if obj and not faces:
        raise Problem("OBJ 文件缺少面。")


def _binary_vertices(handle, count):
    while count:
        take = min(16384, count)
        data = handle.read(take * 50)
        if len(data) != take * 50:
            raise Problem("STL 文件被截断。")
        for v in struct.iter_unpack("<12x9f2x", data):
            yield v[:3]
            yield v[3:6]
            yield v[6:]
        count -= take


def _archive_summary(p):
    summary = {"plates": 0, "sliced_plates": 0}
    with zipfile.ZipFile(p) as z:
        items = z.infolist()
        if len(items) > 12000 or sum(v.file_size for v in items) > 4 * 1024 * MIB:
            raise Problem("3MF 包含过多文件或解压后体积过大。")
        names = set()
        for item in items:
            key = item.filename.lower().replace("\\", "/")
            if (
                key.startswith("/")
                or ".." in PurePosixPath(key).parts
                or ":" in key
                or key in names
                or item.flag_bits & 1
                or item.external_attr >> 16 & 0o170000 == 0o120000
            ):
                raise Problem("3MF 中存在异常路径、重复文件或加密内容。")
            names.add(key)
            if re.fullmatch(r"metadata/plate_\d+\.png", key):
                summary["plates"] += 1
            if re.fullmatch(r"metadata/plate_\d+\.gcode", key):
                summary["sliced_plates"] += 1
            if not key.endswith((".config", ".rels", ".ini", ".json")):
                continue
            if item.file_size > 16 * MIB:
                raise Problem("3MF 中的单个配置文件过大。")
            body = z.read(item)
            if re.search(
                rb"""<!DOCTYPE|<!ENTITY|TargetMode\s*=\s*["']external|Target\s*=\s*["'](?:https?:|file:|//)""",
                body,
                re.IGNORECASE,
            ):
                raise Problem("3MF 引用了外部资源，未打开或执行。")
            if key == "metadata/project_settings.config" and body.lstrip().startswith(
                b"{"
            ):
                settings = json.loads(body)
                if not isinstance(settings, dict) or has_script(settings):
                    raise Problem("3MF 含后处理脚本或配置格式异常。")
                for source, label in (
                    ("printer_settings_id", "printer"),
                    ("print_settings_id", "process"),
                    ("filament_settings_id", "filaments"),
                ):
                    val = settings.get(source)
                    if isinstance(val, str):
                        summary[label] = val[:220]
                    elif isinstance(val, list):
                        summary[label] = [
                            s[:220] for s in val[:32] if isinstance(s, str)
                        ]
            elif re.search(rb"post[ _-]process", body, re.IGNORECASE):
                raise Problem("3MF 含额外的后处理配置，已拒绝。")
        if "3d/3dmodel.model" not in names:
            raise Problem("3MF 中缺少 3D 模型数据。")
        summary["plates"] = max(1, summary["plates"], summary["sliced_plates"])
    return summary


def inspect_model(path, *, geometry=True):
    p = model_path(path)
    ext = p.suffix.lower()
    size = p.stat().st_size
    result = {"file": str(p), "format": ext[1:], "bytes": size}
    try:
        if ext == ".3mf":
            result.update(_archive_summary(p))
        elif ext in (".step", ".stp"):
            with p.open("rb") as f:
                if b"ISO-10303-21" not in f.read(2048).upper():
                    raise Problem("STEP 文件头无效。")
        else:
            with p.open("rb") as f:
                head = f.read(84)
                n = struct.unpack_from("<I", head, 80)[0] if len(head) == 84 else 0
                if ext == ".stl" and n and size == 84 + 50 * n:
                    result["triangles"] = n
                    if geometry:
                        result.update(_extents(_binary_vertices(f, n)))
                else:
                    if ext == ".stl" and not head.lstrip().lower().startswith(b"solid"):
                        raise Problem("STL 头部、大小或三角面数量异常。")
                    f.seek(0)
                    result.update(_extents(_text_vertices(f, ext == ".obj")))
                    if ext == ".stl":
                        if result["vertices_read"] % 3:
                            raise Problem("STL 面数据不完整。")
                        result["triangles"] = result["vertices_read"] // 3
            if geometry:
                result["unit_note"] = "STL 和 OBJ 按毫米解读。"
    except (
        ValueError,
        RecursionError,
        struct.error,
        zipfile.BadZipFile,
        NotImplementedError,
        RuntimeError,
        EOFError,
        OSError,
    ):
        raise Problem("无法读取模型，请核对文件格式和完整性。") from None
    return result


def duration(s):
    matches = re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", s)
    if not matches:
        return None
    return round(
        sum(
            float(x) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
            for x, u in matches
            if len(x) < 20
        )
    )


def inspect_gcode(path):
    p = local_path(path)
    if (
        p.suffix.lower() not in (".gcode", ".gco", ".g")
        or not 0 < p.stat().st_size <= 4 * 1024 * MIB
    ):
        raise Problem("请选择 4 GB 以内的本地 G-code 文件。")
    with p.open("rb") as f:
        head = f.read(256 * 1024)
        if p.stat().st_size > len(head):
            f.seek(max(len(head), p.stat().st_size - 512 * 1024))
            head += b"\n" + f.read(512 * 1024)
    if not re.search(rb"(?im)^\s*(?:G[0123]|M[178]\d+)\s+", head):
        raise Problem("未读到可识别的 G-code 指令。")
    result = {"file": str(p), "bytes": p.stat().st_size}
    strings = {
        "printer_settings_id": "printer",
        "printer_model": "model",
        "curr_bed_type": "bed_type",
        "filament_type": "material_types",
        "filament_colour": "colors",
        "print_settings_id": "process",
        "filament_settings_id": "filament",
        "estimated printing time (normal mode)": "estimate",
        "sparse_infill_density": "infill",
        "enable_support": "support",
    }
    numbers = {
        "total layer number": "layers",
        "total layers count": "layers",
        "model_instances": "objects",
        "total filament used [g]": "weight_g",
        "max_z_height": "height_mm",
        "layer_height": "layer_height",
        "wall_loops": "wall_loops",
        "nozzle_diameter": "nozzle_mm",
    }
    for raw in head.splitlines():
        if not raw.startswith(b";") or len(raw) > 1024:
            continue
        line = raw[1:].decode("utf-8", errors="replace").strip()
        if re.fullmatch(r"BambuStudio [0-9.]{4,28}(?:[-+_A-Za-z0-9. ]{0,36})?", line):
            result["generator"] = line
        timing = re.fullmatch(
            r"model printing time:\s*([^;]+);\s*total estimated time:\s*([^;]+)", line
        )
        if timing:
            result["model_seconds"] = duration(timing[1])
            result["estimate"] = timing[2]
        if line.startswith("generated by "):
            result["generator"] = line[13:].split(" on ")[0][:80]
        m = re.match(r"^([^=:]{1,90})\s*[:=]\s*(.*)$", line)
        if not m:
            continue
        k, v = m[1].strip().lower(), m[2].strip()
        if k in strings:
            result[strings[k]] = v.strip('"')[:480]
        if k in numbers and re.fullmatch(r"\d{1,12}(?:\.\d{1,8})?", v):
            result[numbers[k]] = float(v) if "." in v else int(v)
        if (
            k == "nozzle_diameter"
            and re.fullmatch(r"\d+(?:\.\d+)?(?:\s*[,;]\s*\d+(?:\.\d+)?){0,15}", v)
            and len(v) < 140
        ):
            sizes = [float(x) for x in re.split(r"[,;]", v)]
            result["nozzles_mm"] = sizes
            if len(set(sizes)) == 1:
                result["nozzle_mm"] = sizes[0]
        if k in (
            "filament used [g]",
            "filament used [mm]",
            "total filament weight [g]",
            "total filament length [mm]",
        ) and re.fullmatch(r"[\d.,;\s]{1,390}", v):
            vals = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v) if len(x) < 20]
            if vals:
                result["filament_g" if k.endswith("[g]") else "filament_mm"] = vals
    if "estimate" in result:
        result["seconds"] = duration(result["estimate"])
    if "weight_g" not in result and "filament_g" in result:
        result["weight_g"] = round(sum(result["filament_g"]), 3)
    return result
