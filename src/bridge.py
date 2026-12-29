"""One stdio server. Desktop CLI commands are intentionally limited to local operations."""

from __future__ import annotations

import base64
import importlib
import json
import os
import sys

from registration import Settings
from studio_common import PREFIX, Fault, installed
from studio import Router


def execute(args):
    brands = installed()
    if args in (["--register-codex"], ["--unregister-codex"]):
        if not getattr(sys, "frozen", False) and not os.environ.get("CODEX_HOME"):
            raise Fault("请通过安装后的控制台管理本机配置。")
        op = "add" if args[0] == "--register-codex" else "remove"
        return {"state": Settings().change(op, brands)}
    if len(args) == 3 and args[0] == "--set-slicer" and args[1] in brands:
        cfg = importlib.import_module(PREFIX[args[1]] + "_config")
        try:
            cfg.select_slicer(args[2])
        except cfg.Problem as e:
            raise Fault(str(e)) from None
        return {"state": "saved"}
    router = Router(brands)
    if args == ["--diagnose"]:
        return router.status()
    if args == ["--snapshot"]:
        return router.snapshot()
    if len(args) == 4 and args[0] == "--preview" and args[1] in brands:
        # Only a valid local job ID is accepted here. No arbitrary file or device target.
        try:
            n = int(args[3])
            if n < 1 or n > 100:
                raise ValueError
        except ValueError:
            raise Fault("盘号超出范围。") from None
        data = router._route(
            args[1], "preview_plate", {"job_id": args[2], "plate": n}, None
        )
        if (
            not isinstance(data, bytes)
            or len(data) > 6 * 1024 * 1024
            or data[:8] != b"\x89PNG\r\n\x1a\n"
        ):
            raise Fault("本盘无有效的本地预览。")
        return {"png": base64.b64encode(data).decode("ascii")}
    raise Fault("请选择工作台或 --serve 模式。")


def main():
    args = sys.argv[1:]
    if args == ["--serve"]:
        Router().serve()
        return 0
    try:
        out = execute(args)
        code = 0
    except Exception as e:
        out = {
            "state": "error",
            "message": str(e)
            if isinstance(e, Fault)
            else "无法读取本机组件，请检查安装和文件权限。",
        }
        code = 1
    sys.stdout.buffer.write(
        (json.dumps(out, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
