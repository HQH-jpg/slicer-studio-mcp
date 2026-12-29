"""Software-only tests. This module cannot invoke any real printer action."""

import base64
from copy import deepcopy
from pathlib import Path


TARGET = "示例机 H2D"
REQ = "review-001"
MACHINE = "Bambu Lab H2D"
STEM = "BS010203040506"
SLICE = {
    "model": MACHINE,
    "used_materials": [{"type": "PLA", "color": "#00AE42"}],
    "extruders": [2],
    "filament_map": [2],
    "nozzles_mm": [0.4, 0.4],
    "bed_type": "Textured PEI Plate",
    "layers": 40,
}


def ready():
    return {
        "ok": True,
        "phase": "dialog",
        "stamp": "stamp01",
        "dialog": "876",
        "task": STEM + ".gcode",
        "printer": TARGET,
        "model_label": "Bambu Lab H2D 0.4/0.4mm",
        "enabled": True,
        "bed": "纹理PEI打印板",
        "options": {"延时摄影": "关闭"},
        "cards": [
            {"side": "right", "material": "PLA", "mapping": "A1", "warning": False}
        ],
        "warnings": [],
    }


class Fake:
    def __init__(self):
        self.calls = []
        self.devices = [TARGET]
        self.frame = ready()
        self.status = "official_success"
        self.busy = False
        self.match = True
        self.prompt = False
        self.sent = False
        self.answered = False

    def start(self, exe, file, background):
        assert Path(file).name.endswith(".gcode.3mf") and background
        return 1234

    def perform(self, r, op, **kw):
        self.calls.append(op)
        if op == "observe":
            return deepcopy(self.frame)
        if op == "expand":
            return {"ok": True, "phase": "choices", "devices": self.devices}
        if op == "choose":
            return {"ok": True}
        if op == "image":
            return {
                "ok": True,
                "png": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"1" * 45).decode(),
            }
        if op == "slots":
            return {
                "ok": True,
                "phase": "slots",
                "slots": [
                    {"slot": 1, "label": "A1", "material": "PLA", "enabled": False},
                    {
                        "slot": 2,
                        "label": "A2",
                        "material": "PLA",
                        "enabled": True,
                        "side": "right",
                    },
                ],
            }
        if op == "set_slot":
            assert kw["slot_label"] == "A2"
            self.frame["cards"][0]["mapping"] = "A2"
            self.frame["stamp"] = "changed"
            return {"ok": True, "phase": "mapped"}
        if op == "send":
            assert kw["ack"] == "confirmed-single-plate" and kw["printer"] == TARGET
            self.sent = True
            if self.status == "timeout":
                raise TimeoutError
            return {"ok": True, "invoked": True, "receipt": self.status}
        if op == "receipt":
            return {"ok": True, "receipt": "unknown"}
        if op == "close_preview":
            return {"ok": True}
        if op.startswith("workbench"):
            assert kw["task"] == STEM + ".gcode"
            if op == "workbench_stop":
                assert self.match and self.sent and not self.prompt
                self.prompt = True
                return {"ok": True, "phase": "stop_dialog"}
            if op == "workbench_confirm":
                assert (
                    self.prompt
                    and not self.answered
                    and kw["ack"] == "stop-only-this-task"
                )
                self.prompt = False
                self.answered = True
                return {
                    "ok": True,
                    "phase": "stop_confirmed",
                    "task_matches": True,
                    "invoked": True,
                }
            active = self.busy or self.sent and not self.answered
            return {
                "ok": True,
                "matched": True,
                "task_matches": self.match and active,
                "phase": "workbench",
                "idle": not active,
                "printing": active,
                "stop_prompt": self.prompt,
                "cancel_supported": True,
            }
        raise AssertionError(op)
