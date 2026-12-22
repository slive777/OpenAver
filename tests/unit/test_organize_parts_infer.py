"""TASK-227c-T1b: 含糊寫法與第 1 段沒標——命名、片名、字幕、讀不到影片資訊與日期番號。

測試策略：一律走公開的 ``organize_file``，不直接 import 新函式。
"""

import os
import xml.etree.ElementTree as ET

import pytest

from core import organize_parts
from core.media_probe import ProbeResult
from core.organizer import organize_file

DEFAULT_SUFFIX_KEYWORDS = ["-cd1", "-cd2", "-4k", "-uc"]

RES_HD = (1280, 720)
RES_FHD = (1920, 1080)
RES_8K = (7680, 4320)


def _ok_probe(width=1280, height=720, duration_min=60) -> ProbeResult:
    return ProbeResult(
        status="ok",
        reason="",
        width=width,
        height=height,
        video_format="AVC",
        duration_ms=duration_min * 60_000,
        hdr_format=None,
        frame_rate=29.97,
        overall_bitrate=None,
        container="mp4",
        audio_langs=(),
        subtitle_langs=(),
        truncated=False,
    )


def _unreadable_probe() -> ProbeResult:
    return ProbeResult(
        status="unreadable",
        reason="io error",
        width=None,
        height=None,
        video_format=None,
        duration_ms=None,
        hdr_format=None,
        frame_rate=None,
        overall_bitrate=None,
        container=None,
        audio_langs=(),
        subtitle_langs=(),
        truncated=False,
    )


def _make_config(*, suffix_keywords=None, create_folder=False, filename_format=None):
    return {
        "create_folder": create_folder,
        "filename_format": filename_format or "[{num}][{maker}] {title}{suffix}",
        "download_cover": False,
        "cover_filename": "poster.jpg",
        "create_nfo": True,
        "max_title_length": 50,
        "max_filename_length": 60,
        "suffix_keywords": list(DEFAULT_SUFFIX_KEYWORDS if suffix_keywords is None else suffix_keywords),
        "external_manager": "off",
    }


def _make_metadata(title="T", number="ABC-123", duration=None):
    md = {
        "number": number,
        "title": title,
        "actors": [],
        "tags": [],
        "maker": "maker",
        "date": "",
        "cover": "",
        "url": "",
    }
    if duration is not None:
        md["duration"] = duration
    return md


def _read_nfo(nfo_path):
    return ET.fromstring(open(nfo_path, "rb").read())


def _nfo_tags(nfo_path):
    root = _read_nfo(nfo_path)
    return {el.text for el in root.findall("tag") if el.text}


def _nfo_title(nfo_path):
    root = _read_nfo(nfo_path)
    el = root.find("title")
    return el.text if el is not None else None


def _write_files(folder, names):
    for i, name in enumerate(names):
        (folder / name).write_bytes(f"video-content-{i}-{name}".encode("utf-8"))


def _install_probe_stub(monkeypatch, mapping=None, default=None):
    mapping = mapping or {}
    default_result = default if default is not None else _ok_probe(*RES_HD, 60)

    def fake_probe(path):
        base = os.path.basename(path)
        if base in mapping:
            return mapping[base]
        return default_result

    monkeypatch.setattr("core.organize_parts.probe_file", fake_probe, raising=False)


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    cached = getattr(organize_parts, "_probe_cached", None)
    if cached is not None:
        cached.cache_clear()


@pytest.mark.parametrize(
    "files,target,number,src_dur,media_map,expected_name,expected_title,forbid_tag",
    [
        (["ABC-123_1.mp4", "ABC-123_2.mp4"], "ABC-123_2.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123-A.mp4", "ABC-123-B.mp4"], "ABC-123-A.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part1.mp4", "[ABC-123]T", None),
        (["ABC-123.01.mp4", "ABC-123.02.mp4"], "ABC-123.02.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123 part 1.mp4", "ABC-123 part 2.mp4"], "ABC-123 part 2.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123 (1).mp4", "ABC-123 (2).mp4"], "ABC-123 (2).mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123_1_8K.mp4", "ABC-123_2_8K.mp4"], "ABC-123_2_8K.mp4", "ABC-123", None,
         {"ABC-123_1_8K.mp4": _ok_probe(*RES_8K, 60), "ABC-123_2_8K.mp4": _ok_probe(*RES_8K, 60)},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123-A.mp4", "ABC-123-B.mp4", "ABC-123-C.mp4"], "ABC-123-C.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part3.mp4", "[ABC-123]T", "中文字幕"),
        (["ABC-123.mp4", "ABC-123-2.mp4"], "ABC-123.mp4", "ABC-123", 120, {},
         "[ABC-123][maker] T-part1.mp4", "[ABC-123]T", None),
        (["ABC-123.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", 120, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123.mp4", "ABC-123.B.mp4"], "ABC-123.B.mp4", "ABC-123", 120, {},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["ABC-123.mp4", "ABC-123-cd2.mp4"], "ABC-123.mp4", "ABC-123", 120, {},
         "[ABC-123][maker] T-part1.mp4", "[ABC-123]T", None),
        (["ABC-123-1.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", None,
         {"ABC-123-1.mp4": _ok_probe(*RES_HD, 118), "ABC-123-2.mp4": _ok_probe(*RES_HD, 117)},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T", None),
        (["sivr00272_1.mp4", "sivr00272_2.mp4"], "sivr00272_2.mp4", "SIVR-272", None, {},
         "[SIVR-272][maker] T-part2.mp4", "[SIVR-272]T", None),
        (["FC2-PPV-1234567_1.mp4", "FC2-PPV-1234567_2.mp4"], "FC2-PPV-1234567_2.mp4", "FC2-1234567", None, {},
         "[FC2-1234567][maker] T-part2.mp4", "[FC2-1234567]T", None),
        (["SIVR-999_1.mp4", "SIVR-999_180_sbs_2.mp4"], "SIVR-999_180_sbs_2.mp4", "SIVR-999", 62,
         {"SIVR-999_1.mp4": _ok_probe(*RES_HD, 38), "SIVR-999_180_sbs_2.mp4": _ok_probe(*RES_HD, 24)},
         "[SIVR-999][maker] T_180_sbs-part2.mp4", "[SIVR-999]T", None),
        (["SIVR-999_1.mp4", "SIVR-999_180_sbs_2.mp4"], "SIVR-999_1.mp4", "SIVR-999", 62,
         {"SIVR-999_1.mp4": _ok_probe(*RES_HD, 38), "SIVR-999_180_sbs_2.mp4": _ok_probe(*RES_HD, 24)},
         "[SIVR-999][maker] T-part1.mp4", "[SIVR-999]T", None),
        (["ABC-123_1.mp4", "ABC-123_2.mp4", "._ABC-123_2.mp4"], "ABC-123_1.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T-part1.mp4", "[ABC-123]T", None),
        (["ABC-123 夏日海邊的回憶_1.mp4", "ABC-123 夏日海邊的回憶_2.mp4"],
         "ABC-123 夏日海邊的回憶_2.mp4", "ABC-123", None, {},
         "[ABC-123][maker] 夏日海邊的回憶-part2.mp4", "[ABC-123]夏日海邊的回憶", None),
    ],
)
def test_inferred_parts_named(
    tmp_path, monkeypatch, files, target, number, src_dur, media_map,
    expected_name, expected_title, forbid_tag,
):
    _write_files(tmp_path, files)
    _install_probe_stub(monkeypatch, media_map)

    result = organize_file(str(tmp_path / target), _make_metadata(number=number, duration=src_dur), _make_config())
    assert result["success"] is True, result
    assert os.path.basename(result["new_filename"]) == expected_name
    assert _nfo_title(result["nfo_path"]) == expected_title
    if forbid_tag:
        assert forbid_tag not in _nfo_tags(result["nfo_path"])


@pytest.mark.parametrize(
    "files,target,number,src_dur,media_map,expected_name,expect_tag",
    [
        (["ABC-123.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123.mp4", "ABC-123-cd2.mp4"], "ABC-123-cd2.mp4", "ABC-123", 120, {},
         "[ABC-123][maker] T-cd2.mp4", None),
        (["ABC-123-1.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", 118,
         {"ABC-123-1.mp4": _ok_probe(*RES_HD, 118), "ABC-123-2.mp4": _ok_probe(*RES_HD, 117)},
         "[ABC-123][maker] T.mp4", None),
        (["FC2-PPV-1234567.mp4", "FC2-PPV-1234567_2.mp4"], "FC2-PPV-1234567_2.mp4", "FC2-1234567", None, {},
         "[FC2-1234567][maker] T.mp4", None),
        (["SIVR-999_1.mp4", "SIVR-999_180_sbs_2.mp4"], "SIVR-999_180_sbs_2.mp4", "SIVR-999", None,
         {"SIVR-999_1.mp4": _ok_probe(*RES_HD, 38), "SIVR-999_180_sbs_2.mp4": _ok_probe(*RES_HD, 24)},
         "[SIVR-999][maker] T_180_sbs.mp4", None),
        (["ABC-123_1.mp4", "ABC-123_2.mp4"], "ABC-123_2.mp4", "ABC-123", None,
         {"ABC-123_1.mp4": _ok_probe(*RES_FHD, 60), "ABC-123_2.mp4": _ok_probe(*RES_HD, 60)},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123_1.mp4", "ABC-123_2.mp4", "ABC-123_3.mp4"], "ABC-123_2.mp4", "ABC-123", None,
         {"ABC-123_1.mp4": _ok_probe(*RES_FHD, 60), "ABC-123_2.mp4": _ok_probe(*RES_HD, 60),
          "ABC-123_3.mp4": _unreadable_probe()},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123.mp4"], "ABC-123.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123_1.mp4"], "ABC-123_1.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123 Part 3.mp4"], "ABC-123 Part 3.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123.mp4", "ABC-123-4k.mp4"], "ABC-123-4k.mp4", "ABC-123", 60,
         {"ABC-123.mp4": _ok_probe(*RES_HD, 60), "ABC-123-4k.mp4": _ok_probe(*RES_FHD, 60)},
         "[ABC-123][maker] T-4k.mp4", None),
        (["ABC-123.mp4", "ABC-123-C.mp4"], "ABC-123-C.mp4", "ABC-123", 60, {},
         "[ABC-123][maker] T.mp4", "中文字幕"),
        (["ABC-123.mp4", "ABC-123.mkv"], "ABC-123.mp4", "ABC-123", 60, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123.mp4", "ABC-123(1).mp4"], "ABC-123(1).mp4", "ABC-123", 60, {},
         "[ABC-123][maker] T.mp4", None),
        (["TKMIRD-134.A.mp4", "TKMIRD-134.B.mp4"], "TKMIRD-134.B.mp4", "MIRD-134", None, {},
         "[MIRD-134][maker] T.mp4", None),
        (["ABC-123-cd1.mp4", "ABC-123_2.mp4"], "ABC-123_2.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
        (["ABC-123_1.mp4", "ABC-123_2.mp4", "ABC-123_2.mkv"], "ABC-123_1.mp4", "ABC-123", None, {},
         "[ABC-123][maker] T.mp4", None),
    ],
)
def test_non_parts_unchanged(
    tmp_path, monkeypatch, files, target, number, src_dur, media_map, expected_name, expect_tag,
):
    _write_files(tmp_path, files)
    _install_probe_stub(monkeypatch, media_map)

    result = organize_file(str(tmp_path / target), _make_metadata(number=number, duration=src_dur), _make_config())
    assert result["success"] is True, result
    assert os.path.basename(result["new_filename"]) == expected_name
    assert _nfo_title(result["nfo_path"]) == f"[{number}]T"
    if expect_tag:
        assert expect_tag in _nfo_tags(result["nfo_path"])


@pytest.mark.parametrize(
    "files,target,number,src_dur,media_map,expected_name,expected_title",
    [
        (["ABC-123_1.mp4", "ABC-123_2.mp4"], "ABC-123_2.mp4", "ABC-123", None,
         {"ABC-123_1.mp4": _unreadable_probe(), "ABC-123_2.mp4": _unreadable_probe()},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T"),
        (["ABC-123_1.strm", "ABC-123_2.strm"], "ABC-123_2.strm", "ABC-123", None,
         {"ABC-123_1.strm": _unreadable_probe(), "ABC-123_2.strm": _unreadable_probe()},
         "[ABC-123][maker] T-part2.strm", "[ABC-123]T"),
        (["ABC-123_1.mp4", "ABC-123_2.mp4"], "ABC-123_2.mp4", "ABC-123", None,
         {"ABC-123_1.mp4": _ok_probe(*RES_HD, 60), "ABC-123_2.mp4": _unreadable_probe()},
         "[ABC-123][maker] T-part2.mp4", "[ABC-123]T"),
        (["SIVR-999_1.mp4", "SIVR-999_180_sbs_2.mp4"], "SIVR-999_180_sbs_2.mp4", "SIVR-999", None,
         {"SIVR-999_1.mp4": _unreadable_probe(), "SIVR-999_180_sbs_2.mp4": _unreadable_probe()},
         "[SIVR-999][maker] T_180_sbs-part2.mp4", "[SIVR-999]T"),
        (["ABC-123.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", 120,
         {"ABC-123.mp4": _unreadable_probe(), "ABC-123-2.mp4": _ok_probe(*RES_HD, 60)},
         "[ABC-123][maker] T.mp4", "[ABC-123]T"),
        (["ABC-123.mp4", "ABC-123-2.mp4"], "ABC-123-2.mp4", "ABC-123", 120,
         {"ABC-123.mp4": _ok_probe(*RES_HD, 60), "ABC-123-2.mp4": _unreadable_probe()},
         "[ABC-123][maker] T.mp4", "[ABC-123]T"),
    ],
)
def test_unreadable_media(
    tmp_path, monkeypatch, files, target, number, src_dur, media_map, expected_name, expected_title,
):
    _write_files(tmp_path, files)
    calls = []

    def fake_probe(path):
        base = os.path.basename(path)
        calls.append(base)
        return media_map[base]

    monkeypatch.setattr("core.organize_parts.probe_file", fake_probe, raising=False)

    result = organize_file(str(tmp_path / target), _make_metadata(number=number, duration=src_dur), _make_config())
    assert result["success"] is True, result
    assert os.path.basename(result["new_filename"]) == expected_name
    assert _nfo_title(result["nfo_path"]) == expected_title
    if target.endswith(".strm"):
        assert calls == []


def test_unreadable_media_retry_recovers(tmp_path, monkeypatch):
    """第一次讀不到不應快取；第二次讀得到照「讀得到」規則判成第 2 段。"""
    _write_files(tmp_path, ["ABC-123.mp4", "ABC-123-2.mp4"])
    state = {"ok": False}

    def fake_probe(path):
        if os.path.basename(path) == "ABC-123.mp4" and not state["ok"]:
            return _unreadable_probe()
        return _ok_probe(*RES_HD, 60)

    monkeypatch.setattr("core.organize_parts.probe_file", fake_probe, raising=False)

    r1 = organize_file(
        str(tmp_path / "ABC-123-2.mp4"),
        _make_metadata(number="ABC-123", duration=120),
        _make_config(),
    )
    assert r1["success"] is True, r1
    assert os.path.basename(r1["new_filename"]) == "[ABC-123][maker] T.mp4"

    # ABC-123.mp4 未被搬動，保留相同 (path, size, mtime)
    state["ok"] = True
    src2 = tmp_path / "ABC-123-2.mp4"
    src2.write_bytes(b"video-content-retry-2")
    r2 = organize_file(str(src2), _make_metadata(number="ABC-123", duration=120), _make_config())
    assert r2["success"] is True, r2
    assert os.path.basename(r2["new_filename"]) == "[ABC-123][maker] T-part2.mp4"


@pytest.mark.parametrize(
    "files,target,expected_name",
    [
        (["041417-001-1.mp4", "041417_001-2.mp4"], "041417-001-1.mp4", "[041417-001][maker] T.mp4"),
        (["041417-001-1.mp4", "041417-001-2.mp4"], "041417-001-2.mp4", "[041417-001][maker] T-part2.mp4"),
    ],
)
def test_date_numbers_not_merged(tmp_path, monkeypatch, files, target, expected_name):
    _write_files(tmp_path, files)
    _install_probe_stub(monkeypatch)

    result = organize_file(str(tmp_path / target), _make_metadata(number="041417-001"), _make_config())
    assert result["success"] is True, result
    assert os.path.basename(result["new_filename"]) == expected_name
    assert _nfo_title(result["nfo_path"]) == "[041417-001]T"
