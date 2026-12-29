"""Read local Slicer Next profiles. Only expose print-related fields."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

from sn_config import Problem

KINDS = ("machine", "process", "filament")
PUBLIC = {
    "machine": (
        "printer_model",
        "nozzle_diameter",
        "printable_area",
        "printable_height",
        "default_print_profile",
        "default_filament_profile",
        "min_layer_height",
        "max_layer_height",
    ),
    "process": (
        "layer_height",
        "initial_layer_print_height",
        "sparse_infill_density",
        "wall_loops",
        "enable_support",
        "compatible_printers",
    ),
    "filament": (
        "filament_type",
        "filament_vendor",
        "filament_diameter",
        "filament_density",
        "nozzle_temperature",
        "filament_max_volumetric_speed",
        "compatible_printers",
    ),
}
DETAIL = {
    "machine": (
        "printer_technology",
        "gcode_flavor",
        "machine_max_speed_x",
        "machine_max_speed_y",
        "extruder_clearance_radius",
        "extruder_clearance_height_to_rod",
        "bed_exclude_area",
    ),
    "process": (
        "top_shell_layers",
        "bottom_shell_layers",
        "sparse_infill_pattern",
        "wall_generator",
        "brim_type",
        "support_type",
        "initial_layer_speed",
        "outer_wall_speed",
        "inner_wall_speed",
    ),
    "filament": (
        "nozzle_temperature_initial_layer",
        "hot_plate_temp",
        "textured_plate_temp",
        "filament_flow_ratio",
        "filament_cost",
        "filament_start_speed",
    ),
}
PRIVATE = re.compile(
    r"password|api_?key|secret|token|print_host|printhost|host_type|webui|credential|certificate|"
    r"(^|_)(account|user_id|device_id|address|serial|path|auth|url|ip)($|_)|^bed_custom_|^physical_printer",
    re.IGNORECASE,
)
SETTING = {
    "machine": "printer_settings_id",
    "process": "print_settings_id",
    "filament": "filament_settings_id",
}


def read(path: Path) -> dict | None:
    try:
        if path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            return None
        if (
            not data["name"].strip()
            or len(data["name"]) > 220
            or any(ord(c) < 32 for c in data["name"])
        ):
            return None
        if not isinstance(data.get("inherits", ""), str):
            return None
        return data
    except (OSError, ValueError, RecursionError):
        return None


def has_script(data: dict) -> bool:
    for key, val in data.items():
        if key.lower() in (
            "post_process",
            "post_process_script",
            "post_processing_scripts",
            "post-process",
        ) and any(
            str(v).strip() for v in (val if isinstance(val, list) else [val]) if v
        ):
            return True
    return False


class Catalog:
    def __init__(self, exe: Path):
        self.exe = exe
        self.base = exe.parent / "resources/profiles/Anycubic"
        self.entries = {kind: {} for kind in KINDS}
        self.system = {kind: {} for kind in KINDS}
        self.corrected = set()
        self.custom_loaded = False
        for kind in KINDS:
            raw = {}
            for f in sorted((self.base / kind).glob("*.json")):
                v = read(f)
                if v and v.get("type") == kind:
                    raw[v["name"]] = v
            for name, data in raw.items():
                chain = []
                parent = name
                while (
                    parent and parent in raw and parent not in chain and len(chain) < 20
                ):
                    chain.append(parent)
                    parent = raw[parent].get("inherits")
                if parent:
                    continue
                merged = {}
                for key in reversed(chain):
                    merged.update(raw[key])
                if has_script(merged):
                    continue
                self.system[kind][name] = merged
                if str(data.get("instantiation", "true")).lower() == "true":
                    self.entries[kind][name] = ("system", merged)
        self._check_defaults()

    def _check_defaults(self):
        # Some bundled machines reference another printer. Keep the exact same
        # process/material label only when its native, compatible equivalent exists.
        for name, (_, machine) in self.entries["machine"].items():
            for kind, field in (
                ("process", "default_print_profile"),
                ("filament", "default_filament_profile"),
            ):
                value = machine.get(field)
                old = value[0] if isinstance(value, list) and value else value
                if not isinstance(old, str) or "@" not in old:
                    continue
                existing = self.entries[kind].get(old)
                if existing and self.compatible(machine, existing[1]):
                    continue
                key = old.rsplit("@", 1)[0] + "@" + name
                match = self.entries[kind].get(key)
                if not match or not self.compatible(machine, match[1]):
                    continue
                self.corrected.add(name)
                machine[field] = [key] if isinstance(value, list) else key

    def counts(self):
        return {
            k: sum(s == "system" for s, _ in values.values())
            for k, values in self.entries.items()
        }

    def load_custom(self):
        if self.custom_loaded:
            return
        parent = Path(os.environ["APPDATA"]) / "AnycubicSlicerNext/user"
        for kind in KINDS:
            users = []
            for f in parent.glob("*/" + kind + "/*.json"):
                if not f.resolve().is_relative_to(parent.resolve()):
                    continue
                v = read(f)
                if v and v.get("type", kind) == kind and not has_script(v):
                    users.append(v)
            counts = Counter(v["name"] for v in users)
            for v in users:
                name = v["name"]
                base = self.system[kind].get(v.get("inherits", ""))
                if not base or counts[name] > 1:
                    continue
                # User presets are deltas. Omit arbitrary new keys, secrets and device scripts.
                safe = {
                    k: value
                    for k, value in v.items()
                    if k in base
                    and not PRIVATE.search(k)
                    and "gcode" not in k
                    and k
                    not in (
                        "post_process",
                        "from",
                        "inherits",
                        "setting_id",
                        "printer_model",
                        "nozzle_diameter",
                        "printable_area",
                        "printable_height",
                        "printer_variant",
                    )
                }
                merged = {**base, **safe, "name": name}
                ident = (
                    "user:"
                    + hashlib.sha256((kind + "/" + name).encode()).hexdigest()[:16]
                )
                self.entries[kind][ident] = ("user", merged)
        self.custom_loaded = True

    def entry(self, kind, ident):
        if kind not in KINDS or not isinstance(ident, str):
            raise Problem("预设类型或编号错误。")
        if ident.startswith("user:"):
            self.load_custom()
        item = self.entries[kind].get(ident)
        if item is None:
            raise Problem(
                f"未找到 {kind} 预设，请先用 list_presets 查询并使用返回的 id。"
            )
        return item

    def summary(self, kind, ident, details=False):
        source, data = self.entry(kind, ident)
        fields = PUBLIC[kind] + (DETAIL[kind] if details else ())
        return {
            "id": ident,
            "name": data["name"],
            "source": source,
            **(
                {
                    "default_note": "已将跨机型的默认引用匹配到同名本机型预设，仅本次生效。"
                }
                if ident in self.corrected
                else {}
            ),
            **{k: data[k] for k in fields if k in data},
        }

    @staticmethod
    def compatible(printer: dict, profile: dict):
        accepted = profile.get("compatible_printers", [])
        if not accepted:
            return not profile.get("compatible_printers_condition")
        if isinstance(accepted, str):
            accepted = [accepted]
        return printer["name"] in accepted or printer.get("inherits") in accepted

    def search(self, kind, search="", printer="", source="system", offset=0, limit=20):
        if kind not in KINDS or source not in ("system", "user", "all"):
            raise Problem("请指定预设类型和来源。")
        if source != "system":
            self.load_custom()
        machine = self.entry("machine", printer)[1] if printer else None
        matches = []
        for key, (scope, v) in self.entries[kind].items():
            if source != "all" and scope != source:
                continue
            if search.casefold() not in v["name"].casefold():
                continue
            if printer:
                if kind == "machine" and key != printer:
                    continue
                if kind != "machine" and not self.compatible(machine, v):
                    continue
            matches.append(key)
        matches.sort(key=lambda key: self.entries[kind][key][1]["name"].casefold())
        return {
            "kind": kind,
            "total": len(matches),
            "offset": offset,
            "items": [self.summary(kind, k) for k in matches[offset : offset + limit]],
        }

    def select(self, printer, process="", filament=""):
        machine = self.entry("machine", printer)[1]
        pp = process or machine.get("default_print_profile", "")
        ff = filament or (machine.get("default_filament_profile") or [""])[0]
        profiles = {}
        for kind, key in zip(KINDS, (printer, pp, ff)):
            scope, data = self.entry(kind, key)
            if kind != "machine" and not self.compatible(machine, data):
                raise Problem(
                    "所选预设与打印机或喷嘴不匹配，请用 list_presets 按 printer 筛选。"
                )
            if has_script(data):
                raise Problem("切片预设包含后处理脚本，未执行。")
            name = data["name"]
            obj = {
                k: v
                for k, v in data.items()
                if not PRIVATE.search(k) and k != "post_process"
            }
            obj.update(
                {
                    "from": "system",
                    "inherits": "",
                    "type": kind,
                    "instantiation": "true",
                    "setting_id": name,
                    SETTING[kind]: [name] if kind == "filament" else name,
                }
            )
            if scope == "user" and kind == "machine":
                obj["is_custom_defined"] = "1"
            profiles[kind] = obj
        return profiles


@lru_cache(maxsize=2)
def _catalog(exe, window):
    return Catalog(exe)


def get_catalog(exe):
    return _catalog(exe, int(time.monotonic() // 120))
