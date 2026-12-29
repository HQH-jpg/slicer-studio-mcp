"""Run one official review on a stock Windows desktop that is never made active."""

from __future__ import annotations

from studio_common import serialized_launch

import ctypes
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pywintypes
import win32api
import win32con
import win32event
import win32job
import win32process
import win32service

from bs_config import Problem, home
from bs_jobs import _env

ACCESS = (
    win32con.DESKTOP_READOBJECTS
    | win32con.DESKTOP_CREATEWINDOW
    | win32con.DESKTOP_CREATEMENU
    | win32con.DESKTOP_ENUMERATE
    | win32con.DESKTOP_WRITEOBJECTS
)

# Keep the isolated desktop alive for the review. Exiting the server releases
# the private job handle. Interactive launches never join these job objects.
_sessions = {}


def desktop_name(stem):
    if not re.fullmatch(r"BS[0-9A-F]{12}", stem):
        raise Problem("任务标识无效，未创建后台桌面。")
    return "BambuStudioMCP_" + stem


@contextmanager
def desktop(stem, create=False):
    name = desktop_name(stem)
    try:
        h = (
            win32service.CreateDesktop(name, 0, ACCESS, None)
            if create
            else win32service.OpenDesktop(name, 0, False, ACCESS)
        )
        try:
            yield name, h
        finally:
            h.CloseDesktop()
    except pywintypes.error as e:
        raise Problem(
            "官方后台预览不可用，未切换到前台。请检查当前 Windows 登录会话。"
        ) from e


def reserve_profile():
    """A WebView2 data directory can only be open on a single desktop."""
    profiles = home() / "WebViews"
    profiles.mkdir(parents=True, exist_ok=True)
    if profiles.is_symlink() or profiles.resolve().parent != home().resolve():
        raise Problem("后台缓存目录不可用。")
    used = {p.name for p in profiles.glob("view-*") if p.name[5:].isdigit()}
    for i in range(1, len(used) + 2):
        profile = profiles / f"view-{i}"
        profile.mkdir(exist_ok=True)
        marker = profile / "busy.lock"
        if (
            profile.is_symlink()
            or profile.resolve().parent != profiles.resolve()
            or marker.is_symlink()
        ):
            raise Problem("后台缓存路径异常。")
        lease = marker.open("a+b")
        try:
            lease.seek(0)
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            lease.close()
            continue
        return profile, lease
    raise Problem("后台窗口缓存正在使用，请关闭不再需要的待发预览。")


@serialized_launch
def _spawn(exe, arglist, name, inherited, flags, info, profile=None):
    info.lpDesktop = "WinSta0\\" + name
    args = subprocess.list2cmdline([str(exe), *arglist])
    env = _env()
    if profile is not None:
        env["WEBVIEW2_USER_DATA_FOLDER"] = str(profile)
    frozen = getattr(sys, "frozen", False)
    if frozen:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return win32process.CreateProcess(
            str(exe),
            args,
            None,
            None,
            inherited,
            flags | win32con.CREATE_UNICODE_ENVIRONMENT | subprocess.CREATE_NO_WINDOW,
            env,
            str(exe.parent),
            info,
        )
    finally:
        if frozen:
            ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)


def collect():
    for stem, (job, process, _, keep, lease) in list(_sessions.items()):
        if win32event.WaitForSingleObject(process, 0) == win32event.WAIT_OBJECT_0:
            _sessions.pop(stem)
            process.Close()
            job.Close()
            keep.CloseDesktop()
            lease.close()


def release_loading_preview(stem, pid):
    """Only a process started on this private desktop in this server can be released."""
    item = _sessions.get(stem)
    if not item or item[2] != pid:
        return False
    job, process, _, _, _ = item
    if win32event.WaitForSingleObject(process, 0) != win32event.WAIT_OBJECT_0:
        win32job.TerminateJobObject(job, 0)
        if win32event.WaitForSingleObject(process, 5000) != win32event.WAIT_OBJECT_0:
            return False
    collect()
    return True


def start_preview(exe, gcode):
    collect()
    stem = gcode.name.split(".")[0]
    if stem in _sessions:
        raise Problem("已有后台预览。请先核对或关闭之前的待发任务，再准备下一盘。")
    if exe.name.lower() != "bambu-studio.exe" or not gcode.name.endswith(
        (".gcode.3mf", ".gcode")
    ):
        raise Problem("仅允许在后台打开官方单盘预览。")
    with desktop(stem, create=True) as (name, _):
        keep = win32service.OpenDesktop(name, 0, False, ACCESS)
        job = win32job.CreateJobObject(None, "")
        params = win32job.QueryInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation
        )
        params["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        win32job.SetInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation, params
        )
        profile, lease = reserve_profile()
        process, thread, pid, _tid = _spawn(
            exe,
            [str(gcode)],
            name,
            False,
            win32con.CREATE_SUSPENDED,
            win32process.STARTUPINFO(),
            profile,
        )
        try:
            win32job.AssignProcessToJobObject(job, process)
            win32process.ResumeThread(thread)
        except pywintypes.error:
            win32api.TerminateProcess(process, 1)
            process.Close()
            job.Close()
            raise
        finally:
            thread.Close()
        _sessions[stem] = (job, process, pid, keep, lease)
        return pid


def run_helper(helper: Path, stem: str, payload: bytes, timeout: int, *, create=False):
    if helper.name != "BambuStudioDesktop.exe":
        raise Problem("后台组件不正确。")
    # Delete-on-close handles avoid blocking the UI on large control trees.
    with (
        desktop(stem, create=create) as (name, _),
        tempfile.TemporaryFile() as incoming,
        tempfile.TemporaryFile() as outgoing,
        tempfile.TemporaryFile() as errors,
    ):
        incoming.write(payload)
        incoming.seek(0)
        handles = [
            msvcrt.get_osfhandle(file.fileno()) for file in [incoming, outgoing, errors]
        ]
        info = win32process.STARTUPINFO()
        info.dwFlags = win32con.STARTF_USESTDHANDLES
        info.hStdInput, info.hStdOutput, info.hStdError = handles
        try:
            for h in handles:
                os.set_handle_inheritable(h, True)
            p, t, _, _ = _spawn(helper, [], name, True, 0, info)
        finally:
            for h in handles:
                os.set_handle_inheritable(h, False)
        t.Close()
        try:
            if (
                win32event.WaitForSingleObject(p, timeout * 1000)
                != win32event.WAIT_OBJECT_0
            ):
                win32api.TerminateProcess(p, 1)
                raise TimeoutError("官方窗口读取超时。")
            if win32process.GetExitCodeProcess(p) != 0:
                raise Problem("后台发送组件未能完成。")
        finally:
            p.Close()
        outgoing.seek(0)
        return outgoing.read(2 * 1024 * 1024 + 1)
