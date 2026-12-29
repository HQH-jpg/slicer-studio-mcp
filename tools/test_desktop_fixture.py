"""Launch our synthetic Windows fixture, on a separate desktop, with no Studio client."""

import msvcrt
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

import win32api
import win32con
import win32event
import win32process
import win32service

ROOT = Path(__file__).resolve().parents[1]


def run():
    exe = ROOT / "build/fixture/ScenarioTest.exe"
    assert exe.is_file() and not exe.is_symlink()
    name = "BambuStudioMCP_Sandbox_" + uuid.uuid4().hex
    desktop = win32service.CreateDesktop(
        name,
        0,
        win32con.DESKTOP_READOBJECTS
        | win32con.DESKTOP_CREATEWINDOW
        | win32con.DESKTOP_CREATEMENU
        | win32con.DESKTOP_ENUMERATE
        | win32con.DESKTOP_WRITEOBJECTS,
        None,
    )
    try:
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as incoming:
            info = win32process.STARTUPINFO()
            info.dwFlags = win32con.STARTF_USESTDHANDLES
            info.hStdInput = msvcrt.get_osfhandle(incoming.fileno())
            info.hStdOutput = msvcrt.get_osfhandle(output.fileno())
            info.hStdError = info.hStdOutput
            info.lpDesktop = "WinSta0\\" + name
            for h in (info.hStdInput, info.hStdOutput):
                os.set_handle_inheritable(h, True)
            proc, thread, _, _ = win32process.CreateProcess(
                str(exe),
                subprocess.list2cmdline([str(exe)]),
                None,
                None,
                True,
                subprocess.CREATE_NO_WINDOW,
                None,
                str(exe.parent),
                info,
            )
            thread.Close()
            try:
                if (
                    win32event.WaitForSingleObject(proc, 36000)
                    != win32event.WAIT_OBJECT_0
                ):
                    win32api.TerminateProcess(proc, 1)
                    raise TimeoutError("Synthetic fixture failed to return")
                output.seek(0)
                print(output.read(1800).decode("utf8", errors="replace"))
                assert win32process.GetExitCodeProcess(proc) == 0
            finally:
                proc.Close()
    finally:
        desktop.CloseDesktop()


if __name__ == "__main__":
    run()
