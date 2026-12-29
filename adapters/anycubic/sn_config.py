"""Windows discovery and reversible client registration. No network access."""

from __future__ import annotations

import ctypes as c
import json
import os
import re
import sys
import tempfile
import winreg
from datetime import datetime
from pathlib import Path

VERSION = "1.2.0"
SLICER = "AnycubicSlicerNext.exe"
PRODUCT = "AnycubicSlicerNextMCP"


class Problem(Exception):
    """Expected error safe to show to a user, without stack traces or credentials."""


def home() -> Path:
    return Path(
        os.environ.get("ASN_MCP_HOME") or Path(os.environ["LOCALAPPDATA"]) / PRODUCT
    )


def jobs_root() -> Path:
    return home() / "Jobs"


def codex_file() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"


def write_bytes(file: Path, body: bytes, before: bytes | None = None) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=file.parent, prefix=".acn-", delete=False
    ) as temp:
        name = Path(temp.name)
        temp.write(body)
        temp.flush()
        os.fsync(temp.fileno())
    try:
        if before is None:
            os.replace(name, file)
        elif file.exists():
            if file.read_bytes() != before:
                raise Problem("配置刚被其他程序修改，已保留最新内容，请重新尝试。")
            backup = file.with_name(
                "config.toml.before-anycubic-"
                + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                + ".bak"
            )
            if not c.windll.kernel32.ReplaceFileW(
                str(file), str(name), str(backup), 0, None, None
            ):
                raise Problem("无法安全更新配置，请检查写入权限和文件占用。")
        else:
            if before:
                raise Problem("配置已被移动，操作已停止。")
            name.rename(file)
    finally:
        name.unlink(missing_ok=True)


def write_json(file: Path, obj: dict) -> None:
    write_bytes(
        file,
        (
            json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def local_path(value: str, *, file=True) -> Path:
    if not isinstance(value, str) or not value or any(ord(t) < 32 for t in value):
        raise Problem("需要完整的本地文件路径。")
    raw = Path(value)
    if (
        not raw.is_absolute()
        or not re.fullmatch("[A-Za-z]:", raw.drive)
        or ":" in str(raw)[2:]
    ):
        raise Problem("只允许本地磁盘上的绝对路径，不能使用网址、共享路径或设备路径。")
    if c.windll.kernel32.GetDriveTypeW(raw.anchor) not in (2, 3, 6):
        raise Problem("请选择本机磁盘上的文件。")
    try:
        real = raw.resolve(strict=True)
        if (
            not re.fullmatch("[A-Za-z]:", real.drive)
            or c.windll.kernel32.GetDriveTypeW(real.anchor) not in (2, 3, 6)
            or (file and not real.is_file())
        ):
            raise Problem("请选择本机磁盘上的普通文件。")
        return real
    except (OSError, ValueError, RuntimeError):
        raise Problem("找不到本地文件或没有读取权限，请核对路径。") from None


def file_info(exe: Path) -> tuple[str, str]:
    api = c.windll.version
    size = api.GetFileVersionInfoSizeW(str(exe), None)
    if not size or size > 4 * 1024 * 1024:
        return "", ""
    buf = c.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(exe), 0, size, buf):
        return "", ""
    pointer, length = c.c_void_p(), c.c_uint()

    def query(sub: str):
        return api.VerQueryValueW(buf, sub, c.byref(pointer), c.byref(length))

    ver, name = "", ""
    if query("\\") and length.value >= 16:
        nums = c.cast(pointer, c.POINTER(c.c_uint32))
        ver = ".".join(
            str(v)
            for v in (nums[2] >> 16, nums[2] & 65535, nums[3] >> 16, nums[3] & 65535)
        )
    if query("\\VarFileInfo\\Translation") and length.value >= 4:
        ids = c.cast(pointer, c.POINTER(c.c_uint16))
        prefix = f"\\StringFileInfo\\{ids[0]:04x}{ids[1]:04x}\\"
        if query(prefix + "ProductName") and 0 < length.value < 256:
            name = c.wstring_at(pointer.value, length.value - 1)
        if query(prefix + "FileVersion") and 0 < length.value < 80:
            display = c.wstring_at(pointer.value, length.value - 1).strip()
            if re.fullmatch(r"\d+(\.\d+){1,4}", display):
                ver = display
    return ver, name


def validated_slicer(value: str) -> Path:
    exe = local_path(value)
    if (
        exe.name.lower() != SLICER.lower()
        or not (exe.parent / "OrcaSlicer.dll").is_file()
        or not (exe.parent / "resources/profiles/Anycubic/machine").is_dir()
    ):
        raise Problem(
            "请选择官方 AnycubicSlicerNext.exe，保留安装目录中的 DLL 和预设。"
        )
    version, product = file_info(exe)
    if not version or product.lower().replace(" ", "") != "anycubicslicernext":
        raise Problem("文件版本信息与 Anycubic Slicer Next 不匹配。")
    return exe


def candidates():
    path = home() / "settings.json"
    if path.is_file():
        try:
            yield json.loads(path.read_text("utf-8"))["executable"]
        except (KeyError, TypeError, ValueError, OSError):
            pass
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for key_name, prop in [
                (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\AnycubicSlicerNext",
                    "InstallLocation",
                ),
                (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\AnycubicSlicerNext",
                    "UninstallString",
                ),
                (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\AnycubicSlicerNext.exe",
                    "",
                ),
            ]:
                try:
                    with winreg.OpenKey(
                        hive, key_name, 0, winreg.KEY_READ | view
                    ) as key:
                        value = winreg.QueryValueEx(key, prop)[0]
                    if prop == "UninstallString":
                        match = re.match(r'(?i)^"?(.+?\.exe)(?:"|\s|$)', value)
                        if match:
                            yield str(Path(match[1]).parent / SLICER)
                    elif prop:
                        yield str(Path(value.strip('"')) / SLICER)
                    else:
                        yield value.strip('"')
                except (OSError, TypeError, AttributeError):
                    continue
    for d in ["ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"]:
        if d in os.environ:
            for name in (
                "AnycubicSlicerNext",
                "Anycubic Slicer Next",
                "Programs/AnycubicSlicerNext",
            ):
                yield str(Path(os.environ[d]) / name / SLICER)


def find_slicer() -> Path | None:
    given = os.environ.get("ANYCUBIC_SLICER_NEXT_EXE")
    for v in [given] if given else candidates():
        try:
            return validated_slicer(v)
        except Problem:
            continue
    return None


def select_slicer(value: str) -> Path:
    exe = validated_slicer(value)
    write_json(home() / "settings.json", {"executable": str(exe)})
    return exe
