"""Shared process invariants. No connection to a network or physical device."""

from __future__ import annotations

import hashlib
import os
import sys
import threading
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
import msvcrt

VERSION = "2.1.1"
SERVER = "slicer_studio"
A, B = "anycubic", "bambu"
PREFIX = {A: "sn", B: "bs"}
LABELS = {A: "Anycubic Slicer Next", B: "Bambu Studio"}
NATIVE = {A: "SlicerNextDesktop.exe", B: "BambuStudioDesktop.exe"}
BASE = (
    Path(sys.executable).parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
_launch = threading.RLock()


class Fault(Exception):
    """Only explicitly user-safe errors cross the stdio boundary."""


def serialized_launch(func):
    # The DLL search directory is process-wide. Never hold the lock while slicing.
    @wraps(func)
    def guarded(*args, **kw):
        with _launch:
            return func(*args, **kw)

    return guarded


def home():
    return Path(
        os.environ.get("SLICER_STUDIO_HOME")
        or Path(os.environ["LOCALAPPDATA"]) / "SlicerStudioMCP"
    )


@contextmanager
def request_guard(request_id):
    # A filesystem lock coordinates separate Codex sessions, not just asyncio tasks.
    parent = home() / "Locks"
    parent.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(request_id.encode("utf8")).hexdigest()[:32]
    path = parent / (key + ".lck")
    if path.is_symlink() or parent.is_symlink() or parent.is_junction():
        raise Fault("本地请求目录异常，未执行。")
    with path.open("a+b") as h:
        h.seek(0)
        try:
            msvcrt.locking(h.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Fault("这个请求正在处理，请使用原编号核对，勿重复提交。") from None
        try:
            yield
        finally:
            h.seek(0)
            msvcrt.locking(h.fileno(), msvcrt.LK_UNLCK, 1)


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def installed():
    if not getattr(sys, "frozen", False):
        for brand in PREFIX:
            loc = str(BASE / "adapters" / brand)
            if loc not in sys.path:
                sys.path.insert(0, loc)
        return tuple(PREFIX)
    from frozen_manifest import EXPECTED

    found = []
    for brand in PREFIX:
        plugin = BASE / "modules" / (brand + ".zip")
        helper = BASE / NATIVE[brand]
        if not plugin.exists() and not helper.exists():
            continue
        if plugin.parent.is_junction() or plugin.parent.is_symlink():
            raise Fault("组件目录发生变更，请修复安装。")
        for f in (plugin, helper):
            if not f.is_file() or f.is_symlink() or digest(f) != EXPECTED[f.name]:
                raise Fault(
                    LABELS[brand] + " 组件缺失或内容已变更，请重新运行安装程序。"
                )
        if str(plugin) not in sys.path:
            sys.path.insert(0, str(plugin))
        found.append(brand)
    if not found:
        raise Fault("请安装至少一个品牌。")
    return tuple(found)
