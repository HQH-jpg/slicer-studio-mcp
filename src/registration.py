"""Atomic, reversible transition from two old, known TOML entries to one."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import tomllib
from datetime import datetime
from pathlib import Path

from studio_common import BASE, SERVER, VERSION, A, B, Fault, digest

NAMES = {A: "anycubic_slicer_next", B: "bambu_studio"}
LABELS = {A: "Anycubic Slicer Next", B: "Bambu Studio"}
LEGACY = {
    A: (
        "AnycubicSlicerNextMCP",
        "SlicerNextMCP.exe",
        "219ba081083f430a231088a912238f56e12b2d2a0d21f72ffcf23cea224b7078",
    ),
    B: (
        "BambuStudioMCP",
        "BambuStudioMCP.exe",
        "3fb8f75c8f3b812ca0fd1fe5bffe2905d7ad20ac23d5525ac396ea0111e227c2",
    ),
}
SETTINGS_KEYS = (
    "command",
    "args",
    "env_vars",
    "startup_timeout_sec",
    "tool_timeout_sec",
)
INTRO = "# Slicer Studio MCP v2"
# Historical releases used an unversioned engine folder. Only migrate the
# untouched local entry from a matching official build of our own bridge.
PRIOR_BRIDGES = {
    "1826299b2ded88b2df4d6d63480bc1ce9844b1e98ef855452c015d61fb57f2ce",
    "4e9653526f5dfd8ccb0e33a2bb8952e150a9fa9f7d11cd97cd3544eeaa06548c",
}
# Keep each known release tied to its exact location under the same engine.
VERSIONED_BRIDGES = {
    "2.1.0": {"92c4c2add4837875cb97bf0c41b779baee758f27809a9cb84de50dd3c060e7bc"},
}


class Conflict(Fault):
    pass


def _servers(data):
    try:
        value = tomllib.loads(data.decode("utf-8-sig"))
        if not isinstance(value.get("mcp_servers", {}), dict):
            raise TypeError
        return value
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise Conflict(
            "Codex 配置格式异常，已保留原文件。请先检查 config.toml。"
        ) from None


def _entry(exe):
    return {
        "command": str(exe),
        "args": ["--serve"],
        "env_vars": ["CODEX_HOME"],
        "startup_timeout_sec": 20,
        "tool_timeout_sec": 960,
    }


def _config_path():
    path = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if path.is_symlink():
        path = path.resolve(strict=True)
    return path


def _candidates(brand):
    folder, exe, sha = LEGACY[brand]
    programs = Path(os.environ["LOCALAPPDATA"]) / "Programs"
    for d in (programs / folder, programs / "SlicerMCPSuite", BASE):
        path = d / exe
        if path.is_file() and not path.is_symlink() and digest(path) == sha:
            yield path


def _write(path, before, after):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".slicer-studio-", delete=False
    ) as f:
        tmp = Path(f.name)
        f.write(after)
        f.flush()
        os.fsync(f.fileno())
    try:
        if path.exists():
            if path.read_bytes() != before:
                raise Conflict("配置刚刚被修改，已保留最新内容。")
            backup = path.with_name(
                "config.toml.before-slicer-studio-"
                + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                + ".bak"
            )
            if not ctypes.windll.kernel32.ReplaceFileW(
                str(path), str(tmp), str(backup), 0, None, None
            ):
                raise Conflict("无法安全写入 Codex 配置，请检查文件占用或权限。")
        elif before:
            raise Conflict("配置已移动，未重新创建。")
        else:
            tmp.rename(path)
    finally:
        tmp.unlink(missing_ok=True)


def _text_entry(exe, eol):
    rows = [INTRO, f"[mcp_servers.{SERVER}]"]
    rows += [
        k + " = " + json.dumps(v, ensure_ascii=False) for k, v in _entry(exe).items()
    ]
    return (eol + eol.join(rows) + eol).encode("utf-8")


def _prior(brand, lines, entry, permitted):
    # Other tools sometimes append unrelated tables INSIDE old BEGIN/END markers.
    # Only touch the exact table declaration and five recognized assignments.
    key = NAMES[brand]
    indices = [i for i, s in enumerate(lines) if s.strip() == f"[mcp_servers.{key}]"]
    if len(indices) != 1:
        raise Conflict("旧版服务的格式有变化，未覆盖现有配置。")
    index = indices[0]
    if index < 1 or lines[index - 1].strip() != f"# BEGIN {LABELS[brand]} MCP v1":
        raise Conflict(LABELS[brand] + " 已有自定义接入，未自动迁移。")
    if not any(
        x.strip() == f"# END {LABELS[brand]} MCP v1" for x in lines[index + 1 :]
    ):
        raise Conflict("旧版配置记录不完整。")
    if not any(_entry(p) == entry for p in permitted):
        raise Conflict(LABELS[brand] + " 的配置、路径或版本有变化，未自动迁移。")
    chunk = lines[index : index + 6]
    if len(chunk) != 6 or [i.partition("=")[0].strip() for i in chunk[1:]] != list(
        SETTINGS_KEYS
    ):
        raise Conflict("旧版服务曾被调整，请先核对。")
    if _servers("".join(chunk).encode()) != {"mcp_servers": {key: entry}}:
        raise Conflict("无法安全迁移旧服务。")
    return index


def _prefix(brand):
    return "# slicer-studio/v2/" + brand + " | "


def _legacy_values(brand, lines):
    prefix = _prefix(brand)
    hits = [i for i, s in enumerate(lines) if s.startswith(prefix)]
    if not hits:
        return None
    if len(hits) != 6 or hits != list(range(hits[0], hits[0] + 6)):
        raise Conflict("旧接入的恢复记录异常，已保留配置。")
    restored = [s.removeprefix(prefix) if s.startswith(prefix) else s for s in lines]
    part = "".join(restored[hits[0] : hits[-1] + 1])
    values = _servers(part.encode()).get("mcp_servers", {}).get(NAMES[brand], {})
    cmd = values.get("command") if isinstance(values, dict) else None
    if (
        not isinstance(cmd, str)
        or not Path(cmd).is_absolute()
        or Path(cmd).name != LEGACY[brand][1]
    ):
        raise Conflict("旧接入的路径已变更。")
    if _prior(brand, restored, values, [Path(cmd)]) != hits[0]:
        raise Conflict("旧接入的恢复范围不匹配。")
    return restored, values


def _upgrade(text, existing, new):
    """Return a new in-memory config. Never move or stop an active process."""
    refusal = Conflict("已有同名服务、手动设置或禁用记录，未改写。")
    folder = new.parent
    engine = folder.parent
    previous = engine / "SlicerBridge.exe"
    trusted = PRIOR_BRIDGES
    for version, hashes in VERSIONED_BRIDGES.items():
        candidate = engine / version / "SlicerBridge.exe"
        if existing == _entry(candidate):
            previous = candidate
            trusted = hashes
            break
    if (
        folder.name != VERSION
        or engine.name != "engine"
        or new.name != previous.name
        or existing != _entry(previous)
        or not previous.is_file()
        or not new.is_file()
        or any(
            p.is_symlink() or p.is_junction()
            for p in (new, folder, previous, previous.parent, engine)
        )
        or digest(previous) not in trusted
    ):
        raise refusal
    for eol in ("\r\n", "\n"):
        original = _text_entry(previous, eol)
        if text.count(original) == 1:
            return text.replace(original, _text_entry(new, eol), 1)
    raise refusal


class Settings:
    def __init__(self, path=None, exe=None, legacy=None):
        self.path = path or _config_path()
        self.exe = exe or (
            Path(sys.executable).resolve()
            if getattr(sys, "frozen", False)
            else BASE / "SlicerBridge.exe"
        )
        self.legacy = legacy

    def read(self):
        return self.path.read_bytes() if self.path.exists() else b""

    def status(self):
        try:
            current = _servers(self.read()).get("mcp_servers", {}).get(SERVER)
        except (OSError, Conflict):
            return "config_error"
        if current is None:
            return "absent"
        if (
            not isinstance(current, dict)
            or current.get("command") != str(self.exe)
            or current.get("args") != ["--serve"]
        ):
            return "conflict"
        return "disabled" if current.get("enabled") is False else "connected"

    def change(self, op, brands):
        if op not in ("add", "remove") or not brands or not set(brands) <= set(NAMES):
            raise Conflict("未知的配置操作。")
        before = self.read()
        doc = _servers(before)
        original_table = "mcp_servers" in doc
        table = doc.setdefault("mcp_servers", {})
        entry = _entry(self.exe)
        body = before
        if SERVER in table and table[SERVER] != entry:
            if op != "add":
                raise Conflict("已有同名服务、手动设置或禁用记录，未改写。")
            body = _upgrade(before, table[SERVER], self.exe)
            table[SERVER] = entry
        eol = "\r\n" if b"\r\n" in before else "\n"
        bom = b"\xef\xbb\xbf" if before.startswith(b"\xef\xbb\xbf") else b""
        lines = body.decode("utf-8-sig").splitlines(keepends=True)
        if op == "add":
            for brand in brands:
                key = NAMES[brand]
                if key not in table:
                    continue
                if any(s.startswith(_prefix(brand)) for s in lines):
                    raise Conflict("检测到重复品牌注册，未覆盖。")
                paths = (
                    tuple(_candidates(brand))
                    if self.legacy is None
                    else ([self.legacy[brand]] if brand in self.legacy else [])
                )
                index = _prior(brand, lines, table[key], paths)
                for i in range(index, index + 6):
                    lines[i] = _prefix(brand) + lines[i]
                del table[key]
            after = bom + "".join(lines).encode()
            if SERVER not in table:
                if INTRO.encode() in after:
                    raise Conflict("发现未完成的旧接入记录。")
                after += _text_entry(self.exe, eol)
                table[SERVER] = entry
            result = "connected"
        else:
            if SERVER not in table:
                return "absent"
            block = next(
                (
                    block
                    for block in (
                        _text_entry(self.exe, "\r\n"),
                        _text_entry(self.exe, "\n"),
                    )
                    if before.count(block) == 1
                ),
                None,
            )
            if not block:
                raise Conflict("服务内容曾经被修改，未自动删除。")
            lines = (
                before.replace(block, b"", 1)
                .decode("utf-8-sig")
                .splitlines(keepends=True)
            )
            del table[SERVER]
            for brand, key in NAMES.items():
                previous = _legacy_values(brand, lines)
                if previous:
                    if key in table:
                        raise Conflict("同名配置已存在，无法安全恢复。")
                    lines, table[key] = previous
            after = bom + "".join(lines).encode()
            result = "removed"
        actual = _servers(after)
        if not table and (not original_table or "mcp_servers" not in actual):
            doc.pop("mcp_servers", None)
        if actual != doc:
            raise Conflict("操作会影响其他配置，已停止。")
        if before != after:
            _write(self.path, before, after)
        return result
