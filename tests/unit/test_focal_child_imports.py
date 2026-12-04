"""core.focal 延後載入：算臉小程式啟動不載爬蟲 (TASK-213c-T3)."""
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    "import sys, core.focal._detect_child, core.focal._detect_faces_child\n"
    "from core.focal.detector import detect_focal\n"
    "leak = [m for m in sys.modules if m == 'core.config' or m.startswith('core.scrapers')]\n"
    "assert not leak, leak\n"
    "import core.focal\n"
    "assert core.focal.requires_face_detection is core.focal.gate.requires_face_detection\n"
)


def test_detect_child_import_does_not_load_scrapers():
    p = subprocess.run([sys.executable, "-c", SCRIPT], cwd=str(REPO_ROOT),
                       env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
