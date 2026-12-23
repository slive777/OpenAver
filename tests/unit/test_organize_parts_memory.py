"""TASK-227c-T2: 後整理的段照第一段發的票（unit）。

測試策略：一律走公開的 ``organize_file``，不直接呼叫新函式。
"""

import itertools
import os
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from core import organize_parts
from core.media_probe import ProbeResult
from core.multipart_group import group_rows
from core.organizer import organize_file

DEFAULT_SUFFIX_KEYWORDS = ["-cd1", "-cd2", "-4k", "-uc"]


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


def _install_probe_stub(monkeypatch, default=None):
    default_result = default if default is not None else _ok_probe(1280, 720, 60)
    monkeypatch.setattr("core.organize_parts.probe_file", lambda _p: default_result, raising=False)


def _make_config(*, folder_format="{actor}", create_folder=True, filename_format=None):
    return {
        "create_folder": create_folder,
        "folder_format": folder_format,
        "filename_format": filename_format or "[{num}][{maker}] {title}{suffix}",
        "download_cover": False,
        "cover_filename": "poster.jpg",
        "create_nfo": True,
        "max_title_length": 50,
        "max_filename_length": 60,
        "suffix_keywords": list(DEFAULT_SUFFIX_KEYWORDS),
        "external_manager": "off",
    }


def _make_metadata(title, number="ABC-123", duration=None, actors=("A",)):
    md = {
        "number": number,
        "title": title,
        "actors": list(actors),
        "tags": [],
        "maker": "maker",
        "date": "",
        "cover": "",
        "url": "",
    }
    if duration is not None:
        md["duration"] = duration
    return md


def _nfo_title(nfo_path):
    root = ET.fromstring(open(nfo_path, "rb").read())
    el = root.find("title")
    return el.text if el is not None else None


def _write_files(folder, names, tag="v1"):
    for i, name in enumerate(names):
        (folder / name).write_bytes(f"{tag}-content-{i}-{name}".encode("utf-8"))


def _rel(base, path):
    return os.path.relpath(path, base).replace(os.sep, "/")


def _run_expected(tmp_path, cfg, expected, duration=None):
    for fname, title, exp_rel, exp_nfo in expected:
        res = organize_file(str(tmp_path / fname), _make_metadata(title, duration=duration), cfg)
        assert res["success"] is True and not res.get("duplicate"), res
        assert _rel(tmp_path, res["new_filename"]) == exp_rel
        assert _nfo_title(res["nfo_path"]) == exp_nfo


def _run_interleave(tmp_path, monkeypatch, cfg, scenario):
    is_explicit = scenario.startswith("interleave_explicit_")
    vr_first = scenario.endswith("_vr_first")
    if is_explicit:
        files = ["ABC-123-cd1.mp4", "ABC-123-cd1_360_TB.mp4", "ABC-123-cd2_360_TB.mp4"]
        f_vr1, f_plain, f_vr2 = "ABC-123-cd1_360_TB.mp4", "ABC-123-cd1.mp4", "ABC-123-cd2_360_TB.mp4"
        dur = None
        exp_vr2 = "A/[ABC-123][maker] T1-cd2_360_TB.mp4"
    else:
        files = ["ABC-123_1.mp4", "ABC-123_1_360_TB.mp4", "ABC-123_2_360_TB.mp4"]
        f_vr1, f_plain, f_vr2 = "ABC-123_1_360_TB.mp4", "ABC-123_1.mp4", "ABC-123_2_360_TB.mp4"
        dur = 120
        exp_vr2 = "A/[ABC-123][maker] T1_360_TB-part2.mp4"
    _write_files(tmp_path, files)
    real_remember = organize_parts.remember_part
    held = []

    def hold_first(*args, **kwargs):
        held.append((args, kwargs))

    monkeypatch.setattr("core.organizer.remember_part", hold_first)
    r1 = organize_file(str(tmp_path / f_vr1), _make_metadata("T1", duration=dur), cfg)
    assert r1["success"] is True and len(held) == 1

    monkeypatch.setattr("core.organizer.remember_part", real_remember)
    if vr_first:
        real_remember(*held[0][0], **held[0][1])
        r_plain = organize_file(str(tmp_path / f_plain), _make_metadata("T2", duration=dur), cfg)
    else:
        r_plain = organize_file(str(tmp_path / f_plain), _make_metadata("T2", duration=dur), cfg)
        real_remember(*held[0][0], **held[0][1])
    assert r_plain["success"] is True

    r2 = organize_file(str(tmp_path / f_vr2), _make_metadata("T3", duration=dur), cfg)
    assert r2["success"] is True and not r2.get("duplicate"), r2
    assert _rel(tmp_path, r2["new_filename"]) == exp_vr2
    assert _nfo_title(r2["nfo_path"]) == "[ABC-123]T1"


@pytest.fixture(autouse=True)
def _clear_memory():
    tickets = getattr(organize_parts, "_TICKETS", None)
    if tickets is not None:
        tickets.clear()
    cached = getattr(organize_parts, "_probe_cached", None)
    if cached is not None:
        cached.cache_clear()


@pytest.mark.parametrize(
    "case_id,files,order,number,duration,folder_fmt,expected_map,delete_after_first",
    [
        # ① 寫明 -cd1,-cd2,-cd3 × 6 orders × 2 folders
        *[
            (
                f"explicit-{fmt}-{''.join(str(i) for i in perm)}",
                ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4", "ABC-123-cd3.mp4"],
                [f"ABC-123-cd{i}.mp4" for i in perm],
                "ABC-123",
                None,
                fmt,
                {f"ABC-123-cd{i}.mp4": f"[ABC-123][maker] T1-cd{i}.mp4" for i in (1, 2, 3)},
                False,
            )
            for fmt in ("{actor}", "{num} {title}")
            for perm in itertools.permutations((1, 2, 3))
        ],
        # ① 含糊 _1,_2,_3 × 6 orders × 2 folders
        *[
            (
                f"inferred-{fmt}-{''.join(str(i) for i in perm)}",
                ["ABC-123_1.mp4", "ABC-123_2.mp4", "ABC-123_3.mp4"],
                [f"ABC-123_{i}.mp4" for i in perm],
                "ABC-123",
                None,
                fmt,
                {f"ABC-123_{i}.mp4": f"[ABC-123][maker] T1-part{i}.mp4" for i in (1, 2, 3)},
                False,
            )
            for fmt in ("{actor}", "{num} {title}")
            for perm in itertools.permutations((1, 2, 3))
        ],
        # ① 第 1 段沒標 ABC-123 + -2 (120) × 2 orders × 2 folders
        *[
            (
                f"unmarked2-{fmt}-{idx}",
                ["ABC-123.mp4", "ABC-123-2.mp4"],
                order,
                "ABC-123",
                120,
                fmt,
                {"ABC-123.mp4": "[ABC-123][maker] T1-part1.mp4", "ABC-123-2.mp4": "[ABC-123][maker] T1-part2.mp4"},
                False,
            )
            for fmt in ("{actor}", "{num} {title}")
            for idx, order in enumerate((["ABC-123.mp4", "ABC-123-2.mp4"], ["ABC-123-2.mp4", "ABC-123.mp4"]))
        ],
        # ① 第 1 段沒標 ABC-123, -cd2, -cd3 (180) × 6 orders × 2 folders
        *[
            (
                f"unmarked3-{fmt}-{''.join(str(i) for i in perm)}",
                ["ABC-123.mp4", "ABC-123-cd2.mp4", "ABC-123-cd3.mp4"],
                [("ABC-123.mp4", "ABC-123-cd2.mp4", "ABC-123-cd3.mp4")[i] for i in perm],
                "ABC-123",
                180,
                fmt,
                {
                    "ABC-123.mp4": "[ABC-123][maker] T1-part1.mp4",
                    "ABC-123-cd2.mp4": "[ABC-123][maker] T1-cd2.mp4",
                    "ABC-123-cd3.mp4": "[ABC-123][maker] T1-cd3.mp4",
                },
                False,
            )
            for fmt in ("{actor}", "{num} {title}")
            for perm in itertools.permutations((0, 1, 2))
        ],
        # ⑤ sivr00512_1,_2 (SIVR-512), 兩種順序
        *[
            (
                f"sivr-zero-padded-{idx}",
                ["sivr00512_1.mp4", "sivr00512_2.mp4"],
                order,
                "SIVR-512",
                None,
                "{actor}",
                {"sivr00512_1.mp4": "[SIVR-512][maker] T1-part1.mp4", "sivr00512_2.mp4": "[SIVR-512][maker] T1-part2.mp4"},
                False,
            )
            for idx, order in enumerate((["sivr00512_2.mp4", "sivr00512_1.mp4"], ["sivr00512_1.mp4", "sivr00512_2.mp4"]))
        ],
        # ⑤ _1_sbs + _2 (120), 兩種順序
        *[
            (
                f"inferred-vr-sbs-{idx}",
                ["SIVR-512_1_sbs.mp4", "SIVR-512_2.mp4"],
                order,
                "SIVR-512",
                120,
                "{actor}",
                {"SIVR-512_1_sbs.mp4": "[SIVR-512][maker] T1-part1.mp4", "SIVR-512_2.mp4": "[SIVR-512][maker] T1-part2.mp4"},
                False,
            )
            for idx, order in enumerate((["SIVR-512_1_sbs.mp4", "SIVR-512_2.mp4"], ["SIVR-512_2.mp4", "SIVR-512_1_sbs.mp4"]))
        ],
        # BR1-F2: 含糊寫法 + 寫明寫法 (-part 1 + -part2, duration 120) × 2 orders × 2 folders
        *[
            (
                f"mixed-ambiguous-{fmt}-{idx}",
                ["ABC-123-part 1.mp4", "ABC-123-part2.mp4"],
                order,
                "ABC-123",
                120,
                fmt,
                {
                    "ABC-123-part 1.mp4": "[ABC-123][maker] T1-part1.mp4",
                    "ABC-123-part2.mp4": "[ABC-123][maker] T1-part2.mp4",
                },
                False,
            )
            for fmt in ("{actor}", "{num} {title}")
            for idx, order in enumerate((["ABC-123-part 1.mp4", "ABC-123-part2.mp4"], ["ABC-123-part2.mp4", "ABC-123-part 1.mp4"]))
        ],
        # ⑦ 整理 cd1 後刪掉，再 cd2 (T2)、cd3 (T3)，都在 ABC-123 T2/
        (
            "delete-first-segment",
            ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4", "ABC-123-cd3.mp4"],
            ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4", "ABC-123-cd3.mp4"],
            "ABC-123",
            None,
            "{num} {title}",
            {
                "ABC-123-cd1.mp4": "ABC-123 T1/[ABC-123][maker] T1-cd1.mp4",
                "ABC-123-cd2.mp4": "ABC-123 T2/[ABC-123][maker] T2-cd2.mp4",
                "ABC-123-cd3.mp4": "ABC-123 T2/[ABC-123][maker] T2-cd3.mp4",
            },
            True,
        ),
    ],
)
def test_followers_join_first_segment(
    tmp_path, monkeypatch, case_id, files, order, number, duration, folder_fmt, expected_map, delete_after_first,
):
    del case_id
    _write_files(tmp_path, files)
    _install_probe_stub(monkeypatch)
    cfg = _make_config(folder_format=folder_fmt)

    for idx, name in enumerate(order, 1):
        res = organize_file(str(tmp_path / name), _make_metadata(f"T{idx}", number=number, duration=duration), cfg)
        assert res["success"] is True, res
        if delete_after_first:
            exp_rel = expected_map[name]
            exp_nfo = f"[{number}]T1" if idx == 1 else f"[{number}]T2"
        else:
            exp_folder = f"{number} T1" if folder_fmt == "{num} {title}" else "A"
            exp_rel = f"{exp_folder}/{expected_map[name]}"
            exp_nfo = f"[{number}]T1"
        assert _rel(tmp_path, res["new_filename"]) == exp_rel
        assert _nfo_title(res["nfo_path"]) == exp_nfo
        if delete_after_first and idx == 1:
            os.unlink(res["new_filename"])


@pytest.mark.parametrize(
    "scenario",
    [
        "reorganize_replaced_explicit",
        "reorganize_replaced_inferred_after_first",
        "versions_4k_1080p",
        "versions_inferred_sbs",
        "write_tickets_error_ignored",
        "clear_tickets_no_overwrite",
        "collision_retry_keeps_ticket",
        "versions_vr_two_sets",
        "long_title_reserves_peer_label_bytes",
        "vr_mixed_unmarked_first",
        "vr_mixed_360_first",
        "vr_same_part_two_stems_blocked",
        "vr_two_token_sets_blocked",
        "vr_one_side_cd_sbs_first",
        "vr_one_side_cd_plain_first",
        "vr_one_side_part_8k_sbs_first",
        "vr_one_side_part_8k_plain_first",
        "vr_one_side_same_title_groups",
        "vr_one_side_part_8k_same_title_groups",
        "vr_five_files_with_unmarked_cd3",
        "interleave_explicit_vr_first",
        "interleave_explicit_plain_first",
        "interleave_inferred_vr_first",
        "interleave_inferred_plain_first",
    ],
)
def test_tickets_never_capture_or_break(tmp_path, monkeypatch, scenario):
    _install_probe_stub(monkeypatch)
    cfg = _make_config(folder_format="{actor}")

    if scenario == "reorganize_replaced_explicit":
        # ② 整套整理完（Old），同名換內容再整理（New、New2）→ New-cd1, New-cd2
        _write_files(tmp_path, ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4"], tag="old")
        r1 = organize_file(str(tmp_path / "ABC-123-cd1.mp4"), _make_metadata("Old"), cfg)
        r2 = organize_file(str(tmp_path / "ABC-123-cd2.mp4"), _make_metadata("Old2"), cfg)
        assert r1["success"] and r2["success"]
        (tmp_path / "ABC-123-cd1.mp4").write_bytes(b"new-cd1-longer-content-AAAA")
        (tmp_path / "ABC-123-cd2.mp4").write_bytes(b"new-cd2-longer-content-BBBB")
        n1 = organize_file(str(tmp_path / "ABC-123-cd1.mp4"), _make_metadata("New"), cfg)
        n2 = organize_file(str(tmp_path / "ABC-123-cd2.mp4"), _make_metadata("New2"), cfg)
        assert n1["success"] and n2["success"]
        assert _rel(tmp_path, n1["new_filename"]) == "A/[ABC-123][maker] New-cd1.mp4"
        assert _rel(tmp_path, n2["new_filename"]) == "A/[ABC-123][maker] New-cd2.mp4"
        assert _nfo_title(n1["nfo_path"]) == "[ABC-123]New"
        assert _nfo_title(n2["nfo_path"]) == "[ABC-123]New"

    elif scenario == "reorganize_replaced_inferred_after_first":
        # ③ 只整理 _1（Old），兩檔換掉（長度也不同），先 _2（New）再 _1（New2）
        _write_files(tmp_path, ["ABC-123_1.mp4", "ABC-123_2.mp4"], tag="o")
        r1 = organize_file(str(tmp_path / "ABC-123_1.mp4"), _make_metadata("Old"), cfg)
        assert r1["success"]
        (tmp_path / "ABC-123_1.mp4").write_bytes(b"replaced-part-1-much-longer-payload-111111")
        (tmp_path / "ABC-123_2.mp4").write_bytes(b"replaced-part-2-much-longer-payload-222222")
        n2 = organize_file(str(tmp_path / "ABC-123_2.mp4"), _make_metadata("New"), cfg)
        n1 = organize_file(str(tmp_path / "ABC-123_1.mp4"), _make_metadata("New2"), cfg)
        assert n2["success"] and n1["success"]
        assert _rel(tmp_path, n2["new_filename"]) == "A/[ABC-123][maker] New-part2.mp4"
        assert _rel(tmp_path, n1["new_filename"]) == "A/[ABC-123][maker] New-part1.mp4"
        assert _nfo_title(n2["nfo_path"]) == "[ABC-123]New"
        assert _nfo_title(n1["nfo_path"]) == "[ABC-123]New"

    elif scenario == "versions_4k_1080p":
        # ④ -cd1-4k, -cd1-1080p, -cd2-1080p, -cd2-4k 依序
        files = ["ABC-123-cd1-4k.mp4", "ABC-123-cd1-1080p.mp4", "ABC-123-cd2-1080p.mp4", "ABC-123-cd2-4k.mp4"]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1-4k.mp4", "T1", "A/[ABC-123][maker] T1-cd1-4k.mp4", "[ABC-123]T1"),
            ("ABC-123-cd1-1080p.mp4", "T2", "A/[ABC-123][maker] T2-cd1.mp4", "[ABC-123]T2"),
            ("ABC-123-cd2-1080p.mp4", "T3", "A/[ABC-123][maker] T2-cd2.mp4", "[ABC-123]T2"),
            ("ABC-123-cd2-4k.mp4", "T4", "A/[ABC-123][maker] T1-cd2-4k.mp4", "[ABC-123]T1"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True, res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "versions_inferred_sbs":
        # ④ _1, _2, _1_sbs, _2_sbs — 版本內同名、版本間不同名
        files = ["ABC-123_1.mp4", "ABC-123_2.mp4", "ABC-123_1_sbs.mp4", "ABC-123_2_sbs.mp4"]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123_1.mp4", "T1", "A/[ABC-123][maker] T1-part1.mp4", "[ABC-123]T1"),
            ("ABC-123_1_sbs.mp4", "T2", "A/[ABC-123][maker] T2-part1.mp4", "[ABC-123]T2"),
            ("ABC-123_2_sbs.mp4", "T3", "A/[ABC-123][maker] T2-part2.mp4", "[ABC-123]T2"),
            ("ABC-123_2.mp4", "T4", "A/[ABC-123][maker] T1-part2.mp4", "[ABC-123]T1"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title, duration=120), cfg)
            assert res["success"] is True, res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "write_tickets_error_ignored":
        # ⑥ _write_tickets 丟 RuntimeError → 整理仍成功且檔案在目標位置
        _write_files(tmp_path, ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4"])

        def boom(*_args, **_kwargs):
            raise RuntimeError("ticket store boom")

        monkeypatch.setattr("core.organize_parts._write_tickets", boom, raising=False)
        res = organize_file(str(tmp_path / "ABC-123-cd1.mp4"), _make_metadata("T1"), cfg)
        assert res["success"] is True, res
        assert _rel(tmp_path, res["new_filename"]) == "A/[ABC-123][maker] T1-cd1.mp4"
        assert os.path.exists(res["new_filename"])
        assert _nfo_title(res["nfo_path"]) == "[ABC-123]T1"

    elif scenario == "clear_tickets_no_overwrite":
        # 清票後整理 _2（同片名）→ Same.mp4，不覆蓋 Same-part1.mp4
        _write_files(tmp_path, ["ABC-123_1.mp4", "ABC-123_2.mp4"])
        r1 = organize_file(str(tmp_path / "ABC-123_1.mp4"), _make_metadata("Same"), cfg)
        assert r1["success"] is True
        part1_path = r1["new_filename"]
        part1_bytes = open(part1_path, "rb").read()
        tickets = getattr(organize_parts, "_TICKETS", None)
        if tickets is not None:
            tickets.clear()
        r2 = organize_file(str(tmp_path / "ABC-123_2.mp4"), _make_metadata("Same"), cfg)
        assert r2["success"] is True, r2
        assert _rel(tmp_path, r2["new_filename"]) == "A/[ABC-123][maker] Same.mp4"
        assert open(part1_path, "rb").read() == part1_bytes

    elif scenario == "collision_retry_keeps_ticket":
        # cd2 目標被占用 → 先 duplicate T1-cd2，移走再整理 → 成功 T1-cd2
        _write_files(tmp_path, ["ABC-123-cd1.mp4", "ABC-123-cd2.mp4"])
        r1 = organize_file(str(tmp_path / "ABC-123-cd1.mp4"), _make_metadata("T1"), cfg)
        assert r1["success"] is True
        occupied = tmp_path / "A" / "[ABC-123][maker] T1-cd2.mp4"
        occupied.write_bytes(b"occupied-by-someone-else")
        dup = organize_file(str(tmp_path / "ABC-123-cd2.mp4"), _make_metadata("T2"), cfg)
        assert dup["success"] is False and dup.get("duplicate") is True
        assert dup.get("duplicate_target") == "[ABC-123][maker] T1-cd2.mp4"
        os.unlink(occupied)
        r2 = organize_file(str(tmp_path / "ABC-123-cd2.mp4"), _make_metadata("T2"), cfg)
        assert r2["success"] is True, r2
        assert _rel(tmp_path, r2["new_filename"]) == "A/[ABC-123][maker] T1-cd2.mp4"
        assert _nfo_title(r2["nfo_path"]) == "[ABC-123]T1"

    elif scenario == "versions_vr_two_sets":
        # BR1-F1: 兩套 VR 版本不混票、不 duplicate（依檔名排序）
        files = sorted([
            "ABC-123-cd1_180_LR.mp4",
            "ABC-123-cd2_180-LR.mp4",
            "ABC-123-cd1_360_TB.mp4",
            "ABC-123-cd2_360-TB.mp4",
        ])
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1_180_LR.mp4", "V1", "A/[ABC-123][maker] V1-cd1_180_LR.mp4", "[ABC-123]V1"),
            ("ABC-123-cd1_360_TB.mp4", "V2", "A/[ABC-123][maker] V2-cd1_360_TB.mp4", "[ABC-123]V2"),
            ("ABC-123-cd2_180-LR.mp4", "V3", "A/[ABC-123][maker] V1-cd2_180_LR.mp4", "[ABC-123]V1"),
            ("ABC-123-cd2_360-TB.mp4", "V4", "A/[ABC-123][maker] V2-cd2_360_TB.mp4", "[ABC-123]V2"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "long_title_reserves_peer_label_bytes":
        # BR1-F3: 第一段預留較長段號位元組，後段去掉段號後主檔名完全相同
        long_cfg = _make_config(folder_format="{actor}", filename_format="[{num}]{title}")
        long_cfg["max_title_length"] = 100
        long_cfg["max_filename_length"] = 120
        title = "漢" * 100
        cases = [
            ("explicit", ["ABC-123-cd1.mp4", "ABC-123-part2.mp4"], "cd1", "part2", None),
            ("unmarked", ["ABC-123-cd2.mp4", "ABC-123.mp4"], "cd2", "part1", 120),
        ]
        for tag, order, l1, l2, dur in cases:
            sub = tmp_path / tag
            sub.mkdir()
            _write_files(sub, order)
            r1 = organize_file(str(sub / order[0]), _make_metadata(title, duration=dur), long_cfg)
            r2 = organize_file(str(sub / order[1]), _make_metadata(title + "X", duration=dur), long_cfg)
            assert r1["success"] is True and r2["success"] is True, (r1, r2)
            b1 = os.path.splitext(os.path.basename(r1["new_filename"]))[0]
            b2 = os.path.splitext(os.path.basename(r2["new_filename"]))[0]
            assert b1.endswith(f"-{l1}") and b2.endswith(f"-{l2}"), (b1, b2)
            assert b1[: -len(l1) - 1] == b2[: -len(l2) - 1], (tag, b1, b2)

    elif scenario == "vr_mixed_unmarked_first":
        # BR2 (a): cd1, cd2_180_LR, cd1_360_TB, cd2_360-TB; 先 cd1, cd2_360-TB, 其餘兩檔
        files = [
            "ABC-123-cd1.mp4",
            "ABC-123-cd2_180_LR.mp4",
            "ABC-123-cd1_360_TB.mp4",
            "ABC-123-cd2_360-TB.mp4",
        ]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1.mp4", "T1", "A/[ABC-123][maker] T1-cd1.mp4", "[ABC-123]T1"),
            ("ABC-123-cd2_360-TB.mp4", "T2", "A/[ABC-123][maker] T2-cd2_360-TB.mp4", "[ABC-123]T2"),
            ("ABC-123-cd1_360_TB.mp4", "T3", "A/[ABC-123][maker] T2-cd1_360-TB.mp4", "[ABC-123]T2"),
            ("ABC-123-cd2_180_LR.mp4", "T4", "A/[ABC-123][maker] T4-cd2_180_LR.mp4", "[ABC-123]T4"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "vr_mixed_360_first":
        # BR2 (b): cd1, cd2_180_LR, cd1_360_TB, cd2_360_TB; 順序 cd1_360_TB, cd1, cd2_360_TB, cd2_180_LR
        files = [
            "ABC-123-cd1.mp4",
            "ABC-123-cd2_180_LR.mp4",
            "ABC-123-cd1_360_TB.mp4",
            "ABC-123-cd2_360_TB.mp4",
        ]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1_360_TB.mp4", "T1", "A/[ABC-123][maker] T1-cd1_360_TB.mp4", "[ABC-123]T1"),
            ("ABC-123-cd1.mp4", "T2", "A/[ABC-123][maker] T2-cd1.mp4", "[ABC-123]T2"),
            ("ABC-123-cd2_360_TB.mp4", "T3", "A/[ABC-123][maker] T1-cd2_360_TB.mp4", "[ABC-123]T1"),
            ("ABC-123-cd2_180_LR.mp4", "T4", "A/[ABC-123][maker] T4-cd2_180_LR.mp4", "[ABC-123]T4"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "vr_same_part_two_stems_blocked":
        # BR2 (e): cd1, cd2_180_LR, cd2_180-LR; 先 cd1 再兩個 cd2，兩個 cd2 都不拿 cd1 的票
        files = ["ABC-123-cd1.mp4", "ABC-123-cd2_180_LR.mp4", "ABC-123-cd2_180-LR.mp4"]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1.mp4", "T1", "A/[ABC-123][maker] T1-cd1.mp4", "[ABC-123]T1"),
            ("ABC-123-cd2_180_LR.mp4", "T2", "A/[ABC-123][maker] T2-cd2_180_LR.mp4", "[ABC-123]T2"),
            ("ABC-123-cd2_180-LR.mp4", "T3", "A/[ABC-123][maker] T3-cd2_180-LR.mp4", "[ABC-123]T3"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario == "vr_two_token_sets_blocked":
        # BR2 (f): cd1_180_LR, cd2_360_TB; 不配對，各用自己的片名
        files = ["ABC-123-cd1_180_LR.mp4", "ABC-123-cd2_360_TB.mp4"]
        _write_files(tmp_path, files)
        expected = [
            ("ABC-123-cd1_180_LR.mp4", "T1", "A/[ABC-123][maker] T1-cd1_180_LR.mp4", "[ABC-123]T1"),
            ("ABC-123-cd2_360_TB.mp4", "T2", "A/[ABC-123][maker] T2-cd2_360_TB.mp4", "[ABC-123]T2"),
        ]
        for fname, title, exp_rel, exp_nfo in expected:
            res = organize_file(str(tmp_path / fname), _make_metadata(title), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == exp_nfo

    elif scenario in ("vr_one_side_cd_sbs_first", "vr_one_side_cd_plain_first"):
        # BR3 A: 寫明段只有一邊帶 VR 標記，譯名不同 → 各用自己的片名與 VR 尾
        order = (
            ["ABC-123-cd1_180_sbs.mp4", "ABC-123-cd2.mp4"]
            if scenario == "vr_one_side_cd_sbs_first"
            else ["ABC-123-cd2.mp4", "ABC-123-cd1_180_sbs.mp4"]
        )
        _write_files(tmp_path, order)
        for idx, fname in enumerate(order, 1):
            t_in = f"T{idx}"
            res = organize_file(str(tmp_path / fname), _make_metadata(t_in), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            exp_rel = (
                f"A/[ABC-123][maker] {t_in}-cd1_180_sbs.mp4"
                if fname == "ABC-123-cd1_180_sbs.mp4"
                else f"A/[ABC-123][maker] {t_in}-cd2.mp4"
            )
            assert _rel(tmp_path, res["new_filename"]) == exp_rel
            assert _nfo_title(res["nfo_path"]) == f"[ABC-123]{t_in}"

    elif scenario in ("vr_one_side_part_8k_sbs_first", "vr_one_side_part_8k_plain_first"):
        # BR3 A: part1_8K_sbs + part2_8K，兩種順序各用自己的片名
        order = (
            ["ABC-123.part1_8K_sbs.mp4", "ABC-123.part2_8K.mp4"]
            if scenario == "vr_one_side_part_8k_sbs_first"
            else ["ABC-123.part2_8K.mp4", "ABC-123.part1_8K_sbs.mp4"]
        )
        _write_files(tmp_path, order)
        for idx, fname in enumerate(order, 1):
            t_in = f"T{idx}"
            res = organize_file(str(tmp_path / fname), _make_metadata(t_in), cfg)
            assert res["success"] is True and not res.get("duplicate"), res
            label = "part1" if "part1" in fname else "part2"
            assert _rel(tmp_path, res["new_filename"]) == f"A/[ABC-123][maker] {t_in}-{label}.mp4"
            assert _nfo_title(res["nfo_path"]) == f"[ABC-123]{t_in}"

    elif scenario in ("vr_one_side_same_title_groups", "vr_one_side_part_8k_same_title_groups"):
        # BR3 A: 譯名相同時，帶 NFO 番號與 probe 的列丟 group_rows 應收成 1 張卡、2 個成員
        if scenario == "vr_one_side_same_title_groups":
            files = ["ABC-123-cd1_180_sbs.mp4", "ABC-123-cd2.mp4"]
            exp1, exp2 = "A/[ABC-123][maker] Same-cd1_180_sbs.mp4", "A/[ABC-123][maker] Same-cd2.mp4"
        else:
            files = ["ABC-123.part1_8K_sbs.mp4", "ABC-123.part2_8K.mp4"]
            exp1, exp2 = "A/[ABC-123][maker] Same-part1.mp4", "A/[ABC-123][maker] Same-part2.mp4"
        _write_files(tmp_path, files)
        r1 = organize_file(str(tmp_path / files[0]), _make_metadata("Same", duration=120), cfg)
        r2 = organize_file(str(tmp_path / files[1]), _make_metadata("Same", duration=120), cfg)
        assert r1["success"] is True and r2["success"] is True
        assert _rel(tmp_path, r1["new_filename"]) == exp1
        assert _rel(tmp_path, r2["new_filename"]) == exp2
        assert os.path.exists(r1["nfo_path"]) and os.path.exists(r2["nfo_path"])
        probe = SimpleNamespace(is_ok_current=True, media_width=1280, media_height=720, media_duration_ms=3600000)
        rows = [
            SimpleNamespace(path=r["new_filename"], number="ABC-123", nfo_mtime=1, duration=120, probe=probe)
            for r in (r1, r2)
        ]
        groups = group_rows(rows, lambda row: row.path)
        assert len(groups) == 1 and len(groups[0].members) == 2

    elif scenario == "vr_five_files_with_unmarked_cd3":
        # BR3 C: cd1_180_LR, cd2_180_LR, cd3, cd1_360_TB, cd2_360_TB
        _write_files(tmp_path, ["ABC-123-cd1_180_LR.mp4", "ABC-123-cd2_180_LR.mp4", "ABC-123-cd3.mp4", "ABC-123-cd1_360_TB.mp4", "ABC-123-cd2_360_TB.mp4"])
        _run_expected(tmp_path, cfg, [
            ("ABC-123-cd1_180_LR.mp4", "T1", "A/[ABC-123][maker] T1-cd1_180_LR.mp4", "[ABC-123]T1"),
            ("ABC-123-cd2_180_LR.mp4", "T2", "A/[ABC-123][maker] T1-cd2_180_LR.mp4", "[ABC-123]T1"),
            ("ABC-123-cd3.mp4", "T3", "A/[ABC-123][maker] T3-cd3.mp4", "[ABC-123]T3"),
            ("ABC-123-cd1_360_TB.mp4", "T4", "A/[ABC-123][maker] T4-cd1_360_TB.mp4", "[ABC-123]T4"),
            ("ABC-123-cd2_360_TB.mp4", "T5", "A/[ABC-123][maker] T4-cd2_360_TB.mp4", "[ABC-123]T4"),
        ])

    elif scenario.startswith("interleave_"):
        # BR3 D: 固定交錯控制誰先發票（寫明段與含糊寫法各兩種時點）
        _run_interleave(tmp_path, monkeypatch, cfg, scenario)
