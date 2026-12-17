"""mp4 關鍵影格解析（TASK-223-T3a）。

夾具再生指令（在 repo 根目錄執行）：

ffmpeg -v error -y -f lavfi -i testsrc=size=160x90:rate=24:duration=5 \\
  -c:v libx264 -preset veryfast -bf 2 -g 30 -keyint_min 30 -sc_threshold 0 \\
  -pix_fmt yuv420p tests/fixtures/vr/bframes_elst.mp4

ffmpeg -v error -y -f lavfi -i testsrc=size=160x90:rate=24:duration=5 \\
  -c:v libx264 -preset veryfast -bf 0 -g 30 -keyint_min 30 -sc_threshold 0 \\
  -pix_fmt yuv420p tests/fixtures/vr/nob_simple.mp4

ffprobe -v error -select_streams v:0 -skip_frame nokey \\
  -show_entries frame=pts_time -of json tests/fixtures/vr/bframes_elst.mp4
# → 取出 frames[].pts_time 寫入 bframes_elst.json（欄位 pts_time；source=ffprobe）

ffprobe -v error -select_streams v:0 -skip_frame nokey \\
  -show_entries frame=pts_time -of json tests/fixtures/vr/nob_simple.mp4
# → 同上寫入 nob_simple.json
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.mp4_keyframes import read_keyframes

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
_VR = _FIXTURES / "vr"
_TOL = 0.001


@pytest.mark.parametrize(
    "stem",
    ["bframes_elst", "nob_simple"],
    ids=["bframes_elst", "nob_simple"],
)
def test_keyframes_match_ffprobe(stem):
    """B 幀＋elst 與無 B 幀簡單檔：關鍵影格秒數與 ffprobe 真值差 ≤ 1 ms。"""
    truth = json.loads((_VR / f"{stem}.json").read_text(encoding="utf-8"))["pts_time"]
    got = read_keyframes(_VR / f"{stem}.mp4")
    assert got is not None
    assert len(got) == len(truth) > 0
    for a, b in zip(got, truth, strict=True):
        assert abs(a - b) <= _TOL


@pytest.mark.parametrize(
    "make_path",
    [
        pytest.param(lambda tmp: tmp / "missing.mp4", id="missing"),
        pytest.param(lambda tmp: _write(tmp / "empty.mp4", b""), id="empty"),
        pytest.param(lambda tmp: _write(tmp / "rand.mp4", b"\x00\x01\x02\xff" * 64), id="random"),
        pytest.param(
            lambda tmp: _write(tmp / "trunc.mp4", (_VR / "bframes_elst.mp4").read_bytes()[:64]),
            id="truncated",
        ),
        pytest.param(lambda tmp: _FIXTURES / "media" / "fhd_avc.mkv", id="mkv"),
    ],
)
def test_unparsable_returns_none(make_path, tmp_path):
    """壞檔／非 mp4／截斷／不存在 → None，不丟例外。"""
    path = make_path(tmp_path)
    assert read_keyframes(path) is None


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path
