import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / "src"),
    str(ROOT / "adapters/anycubic"),
    str(ROOT / "adapters/bambu"),
]


@pytest.fixture(autouse=True)
def protect_user(tmp_path, monkeypatch):
    for env, base in (
        ("CODEX_HOME", "client"),
        ("ASN_MCP_HOME", "ac"),
        ("BS_MCP_HOME", "bb"),
        ("SLICER_STUDIO_HOME", "studio"),
    ):
        monkeypatch.setenv(env, str(tmp_path / base))
    monkeypatch.delenv("ANYCUBIC_SLICER_NEXT_EXE", raising=False)
    monkeypatch.delenv("BAMBU_STUDIO_EXE", raising=False)
