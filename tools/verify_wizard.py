"""Exercise only the setup UI on a private test desktop. No installation here."""

import ctypes
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import win32con as C
import win32gui as W
import win32job as J
import win32process as P
import win32service as S
import win32ui

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist/Slicer-Studio-MCP-Setup-2.1.1-x64.exe"
USER = ctypes.windll.user32


def ui_text(hwnd):
    data = ctypes.create_unicode_buffer(400)
    W.SendMessage(hwnd, C.WM_GETTEXT, len(data), ctypes.addressof(data))
    return data.value


def capture(hwnd, name):
    x, y, r, b = W.GetWindowRect(hwnd)
    dc = W.GetWindowDC(hwnd)
    real = win32ui.CreateDCFromHandle(dc)
    mem = real.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(real, r - x, b - y)
    old = mem.SelectObject(bmp)
    try:
        assert USER.PrintWindow(hwnd, mem.GetSafeHdc(), 2)
        bmp.SaveBitmapFile(mem, str(ROOT / "build" / (name + ".bmp")))
    finally:
        mem.SelectObject(old)
        W.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        real.DeleteDC()
        W.ReleaseDC(hwnd, dc)


def children(hwnd):
    data = []

    def add(ch, unused):
        if W.IsWindowVisible(ch):
            data.append((ch, W.GetClassName(ch), ui_text(ch)))
        return True

    W.EnumChildWindows(hwnd, add, None)
    return data


def check_window(desk, process):
    def tops():
        data = []

        def add(hwnd, unused):
            if W.IsWindowVisible(hwnd):
                data.append((hwnd, W.GetClassName(hwnd)))
            return True

        W.EnumDesktopWindows(desk, add, None)
        return data

    start = time.monotonic()
    while time.monotonic() - start < 28:
        windows = tops()
        wizard = next((h for h, c in windows if c == "TWizardForm"), None)
        if wizard:
            break
        assert P.GetExitCodeProcess(process) == 259
        time.sleep(0.15)
    else:
        raise RuntimeError(str(windows))
    time.sleep(0.5)
    elements = children(wizard)
    print(
        "wizard",
        W.GetWindowRect(wizard),
        [(c, txt[:60]) for h, c, txt in elements if txt or "Check" in c],
    )
    capture(wizard, "wizard-full")
    options = next(h for h, c, txt in elements if "CheckList" in c)
    assert W.SendMessage(options, C.LB_GETCOUNT, 0, 0) == 2
    h = W.SendMessage(options, C.LB_GETITEMHEIGHT, 0, 0)
    assert 10 <= h <= 110

    def flip(row):
        # Click the built-in checkbox of a list item on this invisible test desktop.
        focus = (int((row + 0.5) * h) << 16) | 10
        W.SendMessage(options, C.WM_LBUTTONDOWN, C.MK_LBUTTON, focus)
        W.SendMessage(options, C.WM_LBUTTONUP, 0, focus)
        time.sleep(0.15)

    flip(1)
    capture(wizard, "wizard-anycubic")
    flip(0)
    flip(1)
    capture(wizard, "wizard-bambu")
    for suffix in ("anycubic", "bambu"):
        assert (ROOT / f"build/wizard-{suffix}.bmp").read_bytes() != (
            ROOT / "build/wizard-full.bmp"
        ).read_bytes()
    # Only go as far as the summary. Never click the install button.
    for step in ("tasks", "review"):
        buttons = [
            handle
            for handle, widget, label in children(wizard)
            if widget == "TNewButton" and label.startswith("下一步")
        ]
        assert len(buttons) == 1 and W.IsWindowEnabled(buttons[0])
        W.PostMessage(buttons[0], C.BM_CLICK, 0, 0)
        time.sleep(0.5)
        visible = children(wizard)
        capture(wizard, "wizard-" + step)
        if step == "tasks":
            assert any(label == "接入与快捷方式" for _, _, label in visible)
        else:
            assert any(
                widget == "TNewButton" and label.startswith("安装")
                for _, widget, label in visible
            )
            summary = " ".join(
                label for _, widget, label in visible if "Memo" in widget
            )
            assert "Bambu Studio" in summary and "Anycubic Slicer Next" not in summary
            print("The summary confirms only Bambu Studio was selected.")
    # Exit through the setup window. Do not interact with other desktop windows.
    W.PostMessage(wizard, C.WM_CLOSE, 0, 0)
    for _ in range(20):
        time.sleep(0.1)
        if P.GetExitCodeProcess(process) != 259:
            break
        for handle, cl in tops():
            if cl not in ("#32770", "TTaskDialogForm"):
                continue
            yes = W.GetDlgItem(handle, C.IDYES)
            if yes:
                W.PostMessage(yes, C.BM_CLICK, 0, 0)
    print("Private setup window captured.")


def run():
    assert EXE.is_file() and not EXE.is_symlink()
    USER.SetProcessDPIAware()
    name = "SlicerMCP_QA_" + uuid.uuid4().hex
    desktop = S.CreateDesktop(
        name,
        0,
        C.DESKTOP_READOBJECTS
        | C.DESKTOP_CREATEWINDOW
        | C.DESKTOP_CREATEMENU
        | C.DESKTOP_ENUMERATE
        | C.DESKTOP_WRITEOBJECTS,
        None,
    )
    job = J.CreateJobObject(None, "SlicerSuite_" + uuid.uuid4().hex)
    params = J.QueryInformationJobObject(job, J.JobObjectExtendedLimitInformation)
    params["BasicLimitInformation"]["LimitFlags"] |= (
        J.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    J.SetInformationJobObject(job, J.JobObjectExtendedLimitInformation, params)
    wd = Path(tempfile.mkdtemp(prefix="wizard-", dir=ROOT / "build"))
    env = dict(
        os.environ,
        CODEX_HOME=str(wd / "codex"),
        ASN_MCP_HOME=str(wd / "ac"),
        BS_MCP_HOME=str(wd / "bb"),
        TMP=str(wd),
        TEMP=str(wd),
    )
    info = P.STARTUPINFO()
    info.lpDesktop = "WinSta0\\" + name
    proc = None
    try:
        args = [str(EXE), "/NOICONS", "/NORESTART", "/DIR=" + str(wd / "app")]
        proc, thread, _, _ = P.CreateProcess(
            str(EXE),
            subprocess.list2cmdline(args),
            None,
            None,
            False,
            C.CREATE_SUSPENDED
            | C.CREATE_UNICODE_ENVIRONMENT
            | subprocess.CREATE_NO_WINDOW,
            env,
            str(wd),
            info,
        )
        try:
            J.AssignProcessToJobObject(job, proc)
            P.ResumeThread(thread)
        finally:
            thread.Close()
        check_window(desktop, proc)
        assert not (wd / "app").exists()
    finally:
        job.Close()
        if proc is not None:
            proc.Close()
        desktop.CloseDesktop()


if __name__ == "__main__":
    run()
