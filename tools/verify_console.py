"""Start the installed desktop entry on a private desktop, without altering the interactive session."""

from pathlib import Path
import sys, os, ctypes, time, uuid, subprocess
from win32com.client import Dispatch
import win32service as S, win32process as P, win32gui as W, win32con as C, win32event as E, win32api

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from verify_wizard import capture
from verify_install import sha
from verify_mcp import profile

assert len(sys.argv) == 2
link = Path(sys.argv[1])
assert link.is_file()
entry = Dispatch("WScript.Shell").CreateShortcut(str(link))
path = Path(entry.TargetPath)
app = Path(os.environ["LOCALAPPDATA"]) / "Programs/SlicerMCPSuite"
assert (
    path == app / "SlicerMCP.exe"
    and not entry.Arguments
    and sha(path) == sha(ROOT / "build/SlicerMCP.exe")
)
env = profile(ROOT / "film/demo")
env.pop("CODEX_HOME")
env["PYTHONUTF8"] = "1"
ctypes.windll.user32.SetProcessDPIAware()
deskname = "SlicerMCP_Inspect_" + uuid.uuid4().hex
desktop = S.CreateDesktop(
    deskname,
    0,
    C.DESKTOP_READOBJECTS
    | C.DESKTOP_CREATEWINDOW
    | C.DESKTOP_CREATEMENU
    | C.DESKTOP_ENUMERATE
    | C.DESKTOP_WRITEOBJECTS,
    None,
)
proc = None
try:
    info = P.STARTUPINFO()
    info.lpDesktop = "WinSta0\\" + deskname
    proc, thread, pid, _ = P.CreateProcess(
        str(path),
        subprocess.list2cmdline([str(path)]),
        None,
        None,
        False,
        subprocess.CREATE_NO_WINDOW | C.CREATE_UNICODE_ENVIRONMENT,
        env,
        entry.WorkingDirectory,
        info,
    )
    thread.Close()
    found = []

    def add(w, _):
        if (
            W.IsWindowVisible(w)
            and P.GetWindowThreadProcessId(w)[1] == pid
            and W.GetClassName(w).startswith("HwndWrapper")
        ):
            text = W.GetWindowText(w)
            if text == "切片 MCP 工作台":
                found.append(w)
        return True

    start = time.monotonic()
    while time.monotonic() - start < 25 and not found:
        W.EnumDesktopWindows(desktop, add, None)
        assert P.GetExitCodeProcess(proc) == 259
        time.sleep(0.1)
    assert len(found) == 1
    w = found[0]
    left, top, right, bottom = W.GetWindowRect(w)
    assert right - left > 540 and bottom - top > 380
    print(
        "Installed console window",
        W.GetWindowText(w),
        "size",
        right - left,
        bottom - top,
        flush=True,
    )
    checks = ROOT / "build" / "ReadPanel.exe"
    cmd = [str(checks), str(w), str(pid)]
    probe, pt, _, _ = P.CreateProcess(
        str(checks),
        subprocess.list2cmdline(cmd),
        None,
        None,
        False,
        subprocess.CREATE_NO_WINDOW,
        None,
        str(checks.parent),
        info,
    )
    pt.Close()
    try:
        if E.WaitForSingleObject(probe, 46000) != E.WAIT_OBJECT_0:
            win32api.TerminateProcess(probe, 1)
            raise TimeoutError("UI test helper timed out")
        print("UI validation", P.GetExitCodeProcess(probe), flush=True)
        assert P.GetExitCodeProcess(probe) == 0
    finally:
        probe.Close()
    capture(w, "console-started")
    W.PostMessage(w, C.WM_CLOSE, 0, 0)
    assert E.WaitForSingleObject(proc, 15000) == E.WAIT_OBJECT_0
    assert P.GetExitCodeProcess(proc) == 0

    print("The installed shortcut target started and closed normally.")
finally:
    if proc is not None:
        if P.GetExitCodeProcess(proc) == 259:
            win32api.TerminateProcess(proc, 1)
        proc.Close()
    desktop.CloseDesktop()
