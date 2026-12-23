"""TASK-227c-T1a: 寫明的段號——命名、片名、字幕。

測試策略：一律走公開的 ``organize_file`` 與 ``group_rows``，不直接 import 新模組。
"""

import hashlib
import os
import shutil
import xml.etree.ElementTree as ET
from unittest.mock import patch

import pytest

from core.multipart_group import group_rows
from core.organizer import organize_file

DEFAULT_SUFFIX_KEYWORDS = ["-cd1", "-cd2", "-4k", "-uc"]
BASE_PREFIX = "[ABC-123][maker] T"


def _sha256(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _make_config(mode: str, *, suffix_keywords=None, create_folder=False, filename_format=None):
    assert mode in ("A", "B", "C")
    if mode == "A":
        ext_mode = "off"
        fmt = "[{num}][{maker}] {title}{suffix}"
    elif mode == "B":
        ext_mode = "off"
        fmt = "[{num}][{maker}] {title}"
    else:
        ext_mode = "jellyfin"
        fmt = "[{num}][{maker}] {title}{suffix}"
    return {
        "create_folder": create_folder,
        "filename_format": filename_format or fmt,
        "download_cover": False,
        "cover_filename": "poster.jpg",
        "create_nfo": True,
        "max_title_length": 50,
        "max_filename_length": 60,
        "suffix_keywords": list(DEFAULT_SUFFIX_KEYWORDS if suffix_keywords is None else suffix_keywords),
        "external_manager": ext_mode,
    }


def _make_metadata(title="T", number="ABC-123"):
    return {
        "number": number,
        "title": title,
        "actors": [],
        "tags": [],
        "maker": "maker",
        "date": "",
        "cover": "",
        "url": "",
    }


def _read_nfo(nfo_path):
    return ET.fromstring(open(nfo_path, "rb").read())


def _nfo_tags(nfo_path):
    root = _read_nfo(nfo_path)
    return {el.text for el in root.findall("tag") if el.text}


def _nfo_title(nfo_path):
    root = _read_nfo(nfo_path)
    el = root.find("title")
    return el.text if el is not None else None


@pytest.mark.parametrize(
    "mode,src_tail,expected_a,expected_b,expected_c,label,expect_tag",
    [
        (mode, *row)
        for row in [
            ("-cd1", "-cd1", "-cd1", "-cd1", "cd1", None),
            ("-CD1", "-cd1", "-cd1", "-cd1", "cd1", None),
            ("-cd3", "-cd3", "-cd3", "-cd3", "cd3", None),
            ("-part1", "-part1", "-part1", "-part1", "part1", None),
            (".part1", "-part1", "-part1", "-part1", "part1", None),
            ("-pt1", "-pt1", "-pt1", "-pt1", "pt1", None),
            ("-dvd1", "-dvd1", "-dvd1", "-dvd1", "dvd1", None),
            ("-disc1", "-disc1", "-disc1", "-disc1", "disc1", None),
            ("_cd1", "-cd1", "-cd1", "-cd1", "cd1", None),
            (" cd1", "-cd1", "-cd1", "-cd1", "cd1", None),
            (" [cd1]", "-cd1", "-cd1", "-cd1", "cd1", None),
            (" (part2)", "-part2", "-part2", "-part2", "part2", None),
            ("-part01", "-part1", "-part1", "-part1", "part1", None),
            ("-cd01", "-part1", "-part1", "-part1", "part1", None),
            ("-partA", "-part1", "-part1", "-part1", "part1", None),
            ("-R1", "-part1", "-part1", "-part1", "part1", None),
            ("-partB", "-part2", "-part2", "-part2", "part2", None),
            ("-disk2", "-part2", "-part2", "-part2", "part2", None),
            ("-cd1-4k", "-cd1-4k", "-cd1", "-4k-cd1", "cd1", None),
            ("-4k-cd1", "-cd1-4k", "-cd1", "-4k-cd1", "cd1", None),
            ("-part1-4k", "-4k-part1", "-part1", "-4k-part1", "part1", None),
            ("-C-cd1", "-cd1", "-cd1", "-cd1", "cd1", "中文字幕"),
            ("-cd1_180_LR", "-cd1_180_LR", "_180_LR-cd1", "_180_LR-cd1", "cd1", "VR"),
        ]
        for mode in (["A", "B", "C"] if row[0] in ("-cd1", "-cd1-4k", "-4k-cd1", "-part1-4k", "-cd1_180_LR") else ["A"])
    ],
)
def test_part_label_kept_once(tmp_path, mode, src_tail, expected_a, expected_b, expected_c, label, expect_tag):
    expected_tail = {"A": expected_a, "B": expected_b, "C": expected_c}[mode]
    src = tmp_path / f"ABC-123{src_tail}.mp4"
    payload = f"video-{mode}-{src_tail}".encode("utf-8")
    src.write_bytes(payload)
    before_hash = _sha256(src)

    result = organize_file(str(src), _make_metadata(), _make_config(mode))
    assert result["success"] is True, result

    new_name = os.path.basename(result["new_filename"])
    assert new_name == f"{BASE_PREFIX}{expected_tail}.mp4"
    stem = os.path.splitext(new_name)[0]
    assert stem.lower().count(label.lower()) == 1, stem
    assert _sha256(result["new_filename"]) == before_hash

    nfo_path = result["nfo_path"]
    assert nfo_path and os.path.exists(nfo_path)
    title = _nfo_title(nfo_path)
    assert title == "[ABC-123]T", title
    if expect_tag:
        assert expect_tag in _nfo_tags(nfo_path)


@pytest.mark.parametrize(
    "src_tail,expected_a,expected_b,expected_c,label",
    [
        ("-part01", "-part1", "-part1", "-part1", "part1"),
    ],
)
@pytest.mark.parametrize("mode", ["A", "C"])
def test_custom_suffix_keywords_do_not_duplicate_part(tmp_path, mode, src_tail, expected_a, expected_b, expected_c, label):
    expected_tail = {"A": expected_a, "B": expected_b, "C": expected_c}[mode]
    custom_kw = ["-part01", "-4k"]
    src = tmp_path / f"ABC-123{src_tail}.mp4"
    src.write_bytes(b"custom-kw-bytes")
    cfg = _make_config(mode, suffix_keywords=custom_kw)
    kw_snapshot = list(cfg["suffix_keywords"])

    result = organize_file(str(src), _make_metadata(), cfg)
    assert result["success"] is True, result
    assert cfg["suffix_keywords"] == kw_snapshot

    new_name = os.path.basename(result["new_filename"])
    assert new_name == f"{BASE_PREFIX}{expected_tail}.mp4"
    stem = os.path.splitext(new_name)[0]
    assert stem.lower().count(label.lower()) == 1, stem


@pytest.mark.parametrize(
    "src_tail,expected_a,expected_b,expected_c,expect_tag",
    [
        ("-C", "", "", "", "中文字幕"),
    ],
)
@pytest.mark.parametrize("mode", ["A"])
def test_non_part_names_unchanged(tmp_path, mode, src_tail, expected_a, expected_b, expected_c, expect_tag):
    expected_tail = {"A": expected_a, "B": expected_b, "C": expected_c}[mode]
    src = tmp_path / f"ABC-123{src_tail}.mp4"
    src.write_bytes(b"non-part-bytes")
    result = organize_file(str(src), _make_metadata(), _make_config(mode))
    assert result["success"] is True, result
    assert os.path.basename(result["new_filename"]) == f"{BASE_PREFIX}{expected_tail}.mp4"
    if expect_tag:
        assert expect_tag in _nfo_tags(result["nfo_path"])


@pytest.mark.parametrize(
    "t1,t2,e1,e2",
    [
        ("-cd1", "-cd2", "-cd1", "-cd2"),
        ("-part1", "-part2", "-part1", "-part2"),
        ("-cd1-4k", "-cd2-4k", {"A": "-cd1-4k", "B": "-cd1", "C": "-4k-cd1"}, {"A": "-cd2-4k", "B": "-cd2", "C": "-4k-cd2"}),
        ("-part1-4k", "-part2-4k", {"A": "-4k-part1", "B": "-part1", "C": "-4k-part1"}, {"A": "-4k-part2", "B": "-part2", "C": "-4k-part2"}),
        ("-cd1_180_LR", "-cd2_180_LR", {"A": "-cd1_180_LR", "B": "_180_LR-cd1", "C": "_180_LR-cd1"}, {"A": "-cd2_180_LR", "B": "_180_LR-cd2", "C": "_180_LR-cd2"}),
    ],
)
@pytest.mark.parametrize("mode", ["A", "B", "C"])
def test_two_organized_parts_group_into_one(tmp_path, mode, t1, t2, e1, e2):
    exp1 = e1[mode] if isinstance(e1, dict) else e1
    exp2 = e2[mode] if isinstance(e2, dict) else e2
    s1 = tmp_path / f"ABC-123{t1}.mp4"
    s2 = tmp_path / f"ABC-123{t2}.mp4"
    s1.write_bytes(b"part-one-content")
    s2.write_bytes(b"part-two-content")
    h1, h2 = _sha256(s1), _sha256(s2)

    r1 = organize_file(str(s1), _make_metadata(), _make_config(mode))
    r2 = organize_file(str(s2), _make_metadata(), _make_config(mode))
    assert r1["success"] is True, r1
    assert r2["success"] is True, r2

    p1, p2 = r1["new_filename"], r2["new_filename"]
    assert os.path.basename(p1) == f"{BASE_PREFIX}{exp1}.mp4"
    assert os.path.basename(p2) == f"{BASE_PREFIX}{exp2}.mp4"
    assert _sha256(p1) == h1
    assert _sha256(p2) == h2

    groups = group_rows([p1, p2], lambda p: p)
    assert len(groups) == 1
    assert len(groups[0].members) == 2


@pytest.mark.parametrize(
    "stem,expected_title,expected_part",
    [
        ("ABC-123 夏日海邊的回憶-cd1", "夏日海邊的回憶", "-cd1"),
        ("ABC-123 夏日海邊的回憶 part1", "夏日海邊的回憶", "-part1"),
        ("ABC-123 夏日海邊的回憶-R1", "夏日海邊的回憶", "-part1"),
        ("ABC-123 夏日海邊的回憶A-partA", "夏日海邊的回憶A", "-part1"),
        ("part01 ABC-123 夏日海邊的回憶", "夏日海邊的回憶", "-part1"),
    ],
)
def test_chinese_title_kept_without_part_in_nfo(tmp_path, stem, expected_title, expected_part):
    src = tmp_path / f"{stem}.mp4"
    src.write_bytes(b"zh-title-video")
    result = organize_file(str(src), _make_metadata(title="T"), _make_config("A"))
    assert result["success"] is True, result

    expected_name = f"[ABC-123][maker] {expected_title}{expected_part}.mp4"
    assert os.path.basename(result["new_filename"]) == expected_name
    assert _nfo_title(result["nfo_path"]) == f"[ABC-123]{expected_title}"


def test_long_title_keeps_part(tmp_path):
    cfg = _make_config("B", filename_format="{num} {title}")
    cfg["max_title_length"] = 100
    cfg["max_filename_length"] = 120
    md = _make_metadata(title="あ" * 100)

    src = tmp_path / "ABC-123-cd2.mp4"
    src.write_bytes(b"long-cd2")
    result = organize_file(str(src), md, cfg)
    assert result["success"] is True, result

    expected = "ABC-123 " + "あ" * 78 + "...-cd2.mp4"
    assert os.path.basename(result["new_filename"]) == expected
    assert len(expected.encode("utf-8")) <= 255


def test_long_title_collision_retry_keeps_version_and_part(tmp_path):
    cfg = _make_config("B", filename_format="{num} {title}")
    cfg["max_title_length"] = 100
    cfg["max_filename_length"] = 120
    md = _make_metadata(title="あ" * 100)

    first = tmp_path / "ABC-123-cd2.mp4"
    first.write_bytes(b"first-cd2")
    r1 = organize_file(str(first), md, cfg)
    assert r1["success"] is True, r1
    first_hash = _sha256(r1["new_filename"])

    second = tmp_path / "ABC-123-LTX-cd2.mp4"
    second.write_bytes(b"second-ltx-cd2")
    r2 = organize_file(str(second), md, cfg)
    assert r2["success"] is True, r2
    name2 = os.path.basename(r2["new_filename"])
    assert name2.endswith("-LTX-cd2.mp4"), name2
    assert _sha256(r1["new_filename"]) == first_hash
    assert _sha256(r2["new_filename"]) == hashlib.sha256(b"second-ltx-cd2").hexdigest()


def test_subtitle_never_overwritten(tmp_path):
    # Case 1: existing same-name subtitle at target must not be overwritten
    d1 = tmp_path / "existing_sub"
    d1.mkdir()
    src = d1 / "ABC-123-cd1.mp4"
    src_sub = d1 / "ABC-123-cd1.srt"
    dst_sub = d1 / f"{BASE_PREFIX}-cd1.srt"
    src.write_bytes(b"video-cd1")
    src_sub.write_bytes(b"source-sub-content")
    dst_sub.write_bytes(b"existing-sub-content")
    before_hashes = {
        "src": _sha256(src),
        "src_sub": _sha256(src_sub),
        "dst_sub": _sha256(dst_sub),
    }

    r1 = organize_file(str(src), _make_metadata(), _make_config("A"))
    assert r1["success"] is True, r1
    assert _sha256(r1["new_filename"]) == before_hashes["src"]
    assert src_sub.exists() and _sha256(src_sub) == before_hashes["src_sub"]
    assert dst_sub.exists() and _sha256(dst_sub) == before_hashes["dst_sub"]

    # Case 2: sibling video X.2.mp4 owns X.2.srt / X.2.cht.ass; organizing X.mp4 leaves them untouched
    d2 = tmp_path / "sibling_sub"
    d2.mkdir()
    files = {
        "X.mp4": b"video-x",
        "X.srt": b"sub-x",
        "X.cht.srt": b"sub-x-cht",
        "X.2.mp4": b"video-x2",
        "X.2.srt": b"sub-x2",
        "X.2.cht.ass": b"sub-x2-cht",
    }
    hashes = {}
    for name, data in files.items():
        p = d2 / name
        p.write_bytes(data)
        hashes[name] = _sha256(p)

    r2 = organize_file(str(d2 / "X.mp4"), _make_metadata(), _make_config("A"))
    assert r2["success"] is True, r2
    assert (d2 / f"{BASE_PREFIX}.srt").exists()
    assert _sha256(d2 / f"{BASE_PREFIX}.srt") == hashes["X.srt"]
    assert (d2 / f"{BASE_PREFIX}.cht.srt").exists()
    assert _sha256(d2 / f"{BASE_PREFIX}.cht.srt") == hashes["X.cht.srt"]
    assert not (d2 / "X.srt").exists()
    assert not (d2 / "X.cht.srt").exists()
    for untouched in ("X.2.mp4", "X.2.srt", "X.2.cht.ass"):
        assert (d2 / untouched).exists()
        assert _sha256(d2 / untouched) == hashes[untouched]


def test_subtitle_race_preserves_both_contents(tmp_path):
    src = tmp_path / "ABC-123-cd1.mp4"
    src_sub = tmp_path / "ABC-123-cd1.srt"
    src.write_bytes(b"video-bytes")
    src_sub.write_bytes(b"my-sub-bytes")
    racer_won = []
    real_move = shutil.move

    def racing_move(s, d, *args, **kwargs):
        try:
            fd = os.open(d, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            racer_won.append(False)
        else:
            os.write(fd, b"racer-sub-bytes")
            os.close(fd)
            racer_won.append(True)
        return real_move(s, d, *args, **kwargs)

    with patch("core.organizer.shutil.move", side_effect=racing_move):
        result = organize_file(str(src), _make_metadata(), _make_config("A"))

    assert result["success"] is True, result
    target_sub = tmp_path / f"{BASE_PREFIX}-cd1.srt"
    if racer_won and racer_won[0]:
        assert target_sub.read_bytes() == b"racer-sub-bytes"
    else:
        assert target_sub.read_bytes() == b"my-sub-bytes"


def test_subtitle_move_failure_keeps_source(tmp_path):
    src = tmp_path / "ABC-123-cd1.mp4"
    src_sub = tmp_path / "ABC-123-cd1.srt"
    src.write_bytes(b"video-bytes")
    src_sub.write_bytes(b"precious-sub-bytes")

    with patch("core.organizer.shutil.move", side_effect=OSError("disk full")):
        result = organize_file(str(src), _make_metadata(), _make_config("A"))

    assert result["success"] is True, result
    assert src_sub.exists()
    assert src_sub.read_bytes() == b"precious-sub-bytes"
    assert not (tmp_path / f"{BASE_PREFIX}-cd1.srt").exists()


def test_subtitle_taken_by_another_run_leaves_no_empty_file(tmp_path):
    src = tmp_path / "ABC-123-cd1.mp4"
    src_sub = tmp_path / "ABC-123-cd1.srt"
    taken_sub = tmp_path / "taken-by-other-run.srt"
    src.write_bytes(b"video-bytes")
    src_sub.write_bytes(b"my-sub-bytes")
    real_move = shutil.move

    def move_after_source_taken(s, d, *args, **kwargs):
        os.rename(s, taken_sub)
        return real_move(s, d, *args, **kwargs)

    with patch("core.organizer.shutil.move", side_effect=move_after_source_taken):
        result = organize_file(str(src), _make_metadata(), _make_config("A"))

    assert result["success"] is True, result
    assert not (tmp_path / f"{BASE_PREFIX}-cd1.srt").exists()
    assert taken_sub.read_bytes() == b"my-sub-bytes"


def test_subtitle_source_gone_keeps_non_empty_target(tmp_path):
    src = tmp_path / "ABC-123-cd1.mp4"
    src_sub = tmp_path / "ABC-123-cd1.srt"
    src.write_bytes(b"video-bytes")
    src_sub.write_bytes(b"my-sub-bytes")

    def copy_then_source_gone(s, d, *args, **kwargs):
        # 跨磁碟搬移：複製完才發現來源已不在，此時目標是唯一一份
        shutil.copyfile(s, d)
        os.unlink(s)
        raise FileNotFoundError(s)

    with patch("core.organizer.shutil.move", side_effect=copy_then_source_gone):
        result = organize_file(str(src), _make_metadata(), _make_config("A"))

    assert result["success"] is True, result
    assert (tmp_path / f"{BASE_PREFIX}-cd1.srt").read_bytes() == b"my-sub-bytes"


def test_same_part_two_containers_do_not_hide_subtitles(tmp_path):
    (tmp_path / "ABC-123-cd1.mp4").write_bytes(b"mp4-video")
    (tmp_path / "ABC-123-cd1.mkv").write_bytes(b"mkv-video")
    (tmp_path / "ABC-123-cd1.cht.srt").write_bytes(b"shared-sub")
    sub_hash = _sha256(tmp_path / "ABC-123-cd1.cht.srt")

    result = organize_file(str(tmp_path / "ABC-123-cd1.mp4"), _make_metadata(), _make_config("A"))
    assert result["success"] is True, result
    dst_sub = tmp_path / f"{BASE_PREFIX}-cd1.cht.srt"
    assert dst_sub.exists()
    assert _sha256(dst_sub) == sub_hash
    assert (tmp_path / "ABC-123-cd1.mkv").exists()
