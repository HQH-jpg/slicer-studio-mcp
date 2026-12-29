"""Build a single-plate preview for the official Bambu Studio viewer.

Keep plate G-code and the checksum sidecar byte-identical to the slicer output.
For releases that omit printer_model_id in CLI output, use the bundled model
descriptor of the already validated printer, never a guessed model identifier.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

from bs_config import Problem

XML_LIMIT = 16 * 1024 * 1024
PLATE_NAME = re.compile(
    r"Metadata/(plate_no_light_|plate_|top_|pick_)([0-9]+)(_small)?(\.(?:png|json|gcode(?:\.md5)?))$"
)


def read_xml(z, name):
    info = z.getinfo(name)
    if info.file_size > XML_LIMIT:
        raise Problem("单盘描述文件过大。")
    data = z.read(info)
    if re.search(rb"<!DOCTYPE|<!ENTITY", data, re.IGNORECASE):
        raise Problem("不接受包含外部实体的工程描述。")
    return ET.fromstring(data)


def field(plate, key):
    return next((n for n in plate.findall("metadata") if n.get("key") == key), None)


def metadata(plate, key):
    choices = [
        n.get("value", "") for n in plate.findall("metadata") if n.get("key") == key
    ]
    if len(choices) > 1:
        raise Problem("单盘描述存在重复项。")
    return choices[0] if choices else ""


def materials(details):
    keys = (
        "id",
        "type",
        "color",
        "nozzle_diameter",
        "volume_type",
        "used_g",
        "used_for_object",
        "used_for_support",
    )
    return {
        "used_materials": [
            {k: f.get(k, "") for k in keys} for f in details.findall("filament")
        ],
        "filament_map": [
            int(v) for v in re.findall(r"\d+", metadata(details, "filament_maps"))
        ],
        "extruders": sorted(
            {int(n.get("extruder_id", "0")) for n in details.findall("nozzle")}
        ),
    }


def inspect_package(path):
    """Accept only single-plate, sliced Bambu viewer packages, never a project."""
    from bs_catalog import bed_id, get_catalog
    from bs_files import inspect_gcode, inspect_model, model_path
    from bs_jobs import need_exe

    path = model_path(str(path))
    if not path.name.lower().endswith(".gcode.3mf"):
        raise Problem("请选择已切好的 Bambu Studio 单盘 .gcode.3mf。")
    manifest = inspect_model(str(path))
    if manifest.get("plates") != 1 or manifest.get("sliced_plates") != 1:
        raise Problem("仅可预览一盘已切片的 Bambu Studio 文件。")
    try:
        with zipfile.ZipFile(path) as z:
            expected = "Metadata/plate_1.gcode"
            if [n for n in z.namelist() if n.lower().endswith(".gcode")] != [
                expected
            ] or any(n.lower().startswith("3d/objects/") for n in z.namelist()):
                raise Problem("请提供单盘打印包，含模型的 3MF 工程需先切片。")
            main = read_xml(z, "3D/3dmodel.model")
            if any(
                n.tag.rsplit("}", 1)[-1]
                in ("object", "item", "mesh", "component", "triangles")
                for n in main.iter()
            ):
                raise Problem("文件含待切片的模型，请从 slice_model 选择单盘。")
            conf = read_xml(z, "Metadata/model_settings.config")
            if (
                len(conf.findall("plate")) != 1
                or metadata(conf.find("plate"), "gcode_file") != expected
            ):
                raise Problem("工程中的打印盘路径不唯一或异常。")
            meta = read_xml(z, "Metadata/slice_info.config")
            if len(meta.findall("plate")) != 1 or not any(
                n.get("key") == "X-BBL-Client-Type" and n.get("value") == "slicer"
                for n in meta.findall("header/header_item")
            ):
                raise Problem("缺少 Bambu Studio 单盘描述。")
            plate = meta.find("plate")
            if metadata(plate, "index") != "1" or metadata(plate, "outside") != "false":
                raise Problem("盘号或模型边界未通过验证。")
            with tempfile.TemporaryDirectory(prefix="bs-check-") as d:
                raw = Path(d) / "plate.gcode"
                with z.open(expected) as entry, raw.open("xb") as out:
                    shutil.copyfileobj(entry, out, 1024 * 1024)
                with raw.open("rb") as f:
                    checksum = hashlib.file_digest(
                        f, lambda: hashlib.md5(usedforsecurity=False)
                    ).hexdigest()
                if (
                    z.getinfo(expected + ".md5").file_size > 128
                    or z.read(expected + ".md5").decode("ascii").strip().lower()
                    != checksum
                ):
                    raise Problem("打印包中的 G-code 校验值不匹配。")
                with raw.open("rb") as f:
                    content_hash = hashlib.file_digest(f, "sha256").hexdigest()
                summary = inspect_gcode(str(raw))
            if (
                not summary.get("generator", "").startswith("BambuStudio ")
                or not summary.get("layers")
                or not summary.get("nozzles_mm")
            ):
                raise Problem("未识别出完整的官方 G-code。")
            catalog = get_catalog(need_exe())
            model = catalog.models.get(summary.get("model"))
            if (
                not model
                or not model.get("model_id")
                or model["model_id"] != metadata(plate, "printer_model_id")
            ):
                raise Problem("打印包中的机型和切片记录不匹配。")
            if not summary.get("bed_type") or catalog.bed(
                {"printer_model": summary["model"]}, summary["bed_type"]
            ) != bed_id(summary["bed_type"]):
                raise Problem("无法核实板材。")
            diameters = [
                float(x)
                for x in re.split(r"[,; ]+", metadata(plate, "nozzle_diameters"))
                if x
            ]
            if diameters != summary["nozzles_mm"]:
                raise Problem("单盘描述与 G-code 的喷嘴尺寸不一致。")
            summary.update(materials(plate))
            if not 1 <= len(summary["used_materials"]) <= 16 or not all(
                f["type"] and f["id"] for f in summary["used_materials"]
            ):
                raise Problem("无法核实单盘耗材。")
            summary.update(
                file=str(path),
                model_id=model["model_id"],
                gcode_sha256=content_hash,
                objects=len(plate.findall("object")),
            )
            return summary
    except (
        OSError,
        KeyError,
        ValueError,
        IndexError,
        ET.ParseError,
        zipfile.BadZipFile,
        RuntimeError,
    ) as exc:
        if isinstance(exc, Problem):
            raise
        raise Problem("打印包的单盘数据不完整或无法校验。") from exc


def select_plate(xml, key, index):
    choices = []
    for node in xml.findall("plate"):
        value = field(node, key)
        if value is not None and value.get("value") == str(index):
            choices.append(node)
        else:
            xml.remove(node)
    if len(choices) != 1:
        raise Problem("无法唯一匹配官方切片的源盘号。")
    active = choices[0]
    field(active, key).set("value", "1")
    return active


def map_name(name, index):
    m = PLATE_NAME.fullmatch(name)
    if not m:
        return name
    if int(m[2]) != index:
        return None
    return "Metadata/" + m[1] + "1" + (m[3] or "") + m[4]


def make_plate(project, plate, model, output):
    """Project is fresh, local CLI output. Do not repackage third-party external archives."""
    index = plate["plate"]
    try:
        with zipfile.ZipFile(project) as z:
            source = f"Metadata/plate_{index}.gcode"
            if z.getinfo(source).file_size != Path(plate["file"]).stat().st_size:
                raise Problem("工程与单盘 G-code 大小不一致。")
            with z.open(source) as packed, Path(plate["file"]).open("rb") as flat:
                while True:
                    chunk = flat.read(1024 * 1024)
                    if packed.read(1024 * 1024) != chunk:
                        raise Problem("单盘内容与工程不一致。")
                    if not chunk:
                        break
            meta = read_xml(z, "Metadata/slice_info.config")
            details = select_plate(meta, "index", index)
            key = field(details, "printer_model_id")
            if key is None or key.get("value", "") not in ("", model["model_id"]):
                raise Problem("工程中机型标识和目标机型不匹配。")
            key.set("value", model["model_id"])
            if (outside := field(details, "outside")) is not None and outside.get(
                "value"
            ) == "true":
                raise Problem("官方切片提示存在越界模型，该盘不能交付。")
            config = read_xml(z, "Metadata/model_settings.config")
            node = select_plate(config, "plater_id", index)
            for item in node.findall("metadata"):
                value = item.get("value", "")
                if PLATE_NAME.fullmatch(value):
                    changed = map_name(value, index)
                    if not changed:
                        raise Problem("该盘引用了另一盘的数据。")
                    item.set("value", changed)
            if (
                field(node, "gcode_file") is None
                or field(node, "gcode_file").get("value") != "Metadata/plate_1.gcode"
            ):
                raise Problem("没有可识别的单盘 G-code 引用。")
            plate.update(materials(details))
            plate["model_id"] = model["model_id"]
            if not plate.get("objects"):
                plate["objects"] = len(details.findall("object"))
            for child in list(config):
                if child is not node:
                    config.remove(child)
            for child in list(node):
                if child.tag != "metadata":
                    node.remove(child)
            replacements = {
                "Metadata/model_settings.config": config,
                "Metadata/slice_info.config": meta,
            }
            main = z.getinfo("3D/3dmodel.model")
            with z.open(main) as model_source:
                head = model_source.read(512 * 1024)
            marker = head.find(b"<resources")
            if (
                marker < 0
                or b"<model " not in head[:marker]
                or b"<!DOCTYPE" in head[:marker]
            ):
                raise Problem("无法生成只含切片的单盘包。")
            compact = (
                head[:marker] + b"<resources>\n </resources>\n <build/>\n</model>\n"
            )
            bare = {"3D/3dmodel.model": compact}
            if "Metadata/filament_sequence.json" in z.namelist():
                seq = json.loads(z.read("Metadata/filament_sequence.json"))
                if f"plate_{index}" in seq:
                    bare["Metadata/filament_sequence.json"] = json.dumps(
                        {"plate_1": seq[f"plate_{index}"]}
                    ).encode("utf8")
            static = {
                "[Content_Types].xml",
                "_rels/.rels",
                "Metadata/model_settings.config",
                "Metadata/_rels/model_settings.config.rels",
                "Metadata/slice_info.config",
                "Metadata/project_settings.config",
                "Metadata/cut_information.xml",
            }

            rels_name = "Metadata/_rels/model_settings.config.rels"
            if rels_name in z.namelist() and any(
                int(m[2]) != index
                for n in z.namelist()
                if (m := PLATE_NAME.fullmatch(n))
            ):
                rels = read_xml(z, rels_name)
                for rel in list(rels):
                    url = rel.get("Target", "")
                    changed = map_name(url.lstrip("/"), index)
                    if changed is None:
                        rels.remove(rel)
                    elif url.lstrip("/") != changed:
                        rel.set(
                            "Target", ("/" if url.startswith("/") else "") + changed
                        )
                replacements[rels_name] = rels
            with zipfile.ZipFile(
                output, "x", zipfile.ZIP_DEFLATED, compresslevel=3
            ) as out:
                for item in z.infolist():
                    new = map_name(item.filename, index)
                    if not new:
                        continue
                    if item.filename in bare:
                        out.writestr(new, bare[item.filename])
                    elif item.filename not in static and not PLATE_NAME.fullmatch(
                        item.filename
                    ):
                        continue
                    elif item.filename in replacements:
                        out.writestr(
                            new,
                            ET.tostring(
                                replacements[item.filename],
                                encoding="utf-8",
                                xml_declaration=True,
                            ),
                        )
                    else:
                        with z.open(item) as src, out.open(new, "w") as dst:
                            shutil.copyfileobj(src, dst, 1024 * 1024)
        with zipfile.ZipFile(output) as check:
            if check.testzip() or [
                n for n in check.namelist() if n.endswith(".gcode")
            ] != ["Metadata/plate_1.gcode"]:
                raise Problem("单盘打印文件未通过完整性检查。")
    except (KeyError, ValueError, ET.ParseError, zipfile.BadZipFile) as exc:
        raise Problem("官方工程中未找到完整的打印盘数据。") from exc
