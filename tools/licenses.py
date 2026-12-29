"""Assemble redistributable notices alongside, never including user data."""

import importlib.metadata as md
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/notices"
OUT.mkdir(parents=True, exist_ok=True)
py = Path(sys.base_prefix)
shutil.copyfile(py / "LICENSE.txt", OUT / "Python.txt")
shutil.copyfile(py / "tcl/tk8.6/license.terms", OUT / "Tk.txt")
shutil.copyfile(ROOT / "vendor/translation-LICENSE.txt", OUT / "ChineseSimplified.txt")
items = []
for row in (ROOT / "requirements.lock").read_text("utf-8-sig").splitlines():
    name, version = row.strip().split("==")
    dist = md.distribution(name)
    if dist.version != version:
        raise RuntimeError("Unexpected version of " + name)
    count = 0
    for file in dist.files or []:
        if not re.fullmatch(
            r"(license|copying|notice|licence)([-._].*)?", file.name, re.IGNORECASE
        ):
            continue
        path = Path(dist.locate_file(file))
        if path.is_file() and path.suffix.lower() not in (".py", ".pyd", ".pyc"):
            count += 1
            shutil.copyfile(path, OUT / (name + "-" + str(count) + ".txt"))
    items.append(f"{name} {version} ({count})")
(OUT / "组件索引.txt").write_text(
    "运行时及构建环境的第三方许可\nPython 3.13 及 Tk\n简体中文安装向导翻译由 Kira 提供，采用 MIT 许可。\n"
    "https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation\n\n"
    + "\n".join(items)
    + "\n",
    encoding="utf-8-sig",
)
print("Collected notices for", len(items), "distributions")
