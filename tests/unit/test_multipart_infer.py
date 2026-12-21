"""TASK-226b-T1: 分段片推斷引擎、番號關、順序無關與舊規則等價單元測試。"""
import random
from types import SimpleNamespace

import pytest

from core.database.video import Video
from core.multipart_group import group_rows

_TIERS = {
    "SD": (640, 480),
    "HD": (1280, 720),
    "FHD": (1920, 1080),
    "2K": (2560, 1440),
    "4K": (3840, 2160),
    "8K": (7680, 4320),
}


def _make_video(
    name: str,
    number: str = "",
    *,
    folder: str = "/x",
    tier: str | None = "HD",
    act: float | None = 50.0,
    src: int | None = None,
    probe_mtime_delta: float = 0.0,
    probe_size_delta: int = 0,
    probe_status: str | None = "ok",
) -> Video:
    path = f"{folder}/{name}"
    mtime = 1000.0
    size = 1024
    v = Video(
        path=path,
        number=number or None,
        duration=src,
        mtime=mtime,
        size_bytes=size,
    )
    if probe_status is not None and tier is not None:
        w, h = _TIERS[tier]
        ms = int(round(act * 60000)) if act is not None else None
        v._probe_raw = {
            "path": path,
            "mtime": mtime,
            "size_bytes": size,
            "media_probe_status": probe_status,
            "media_probe_mtime": mtime + probe_mtime_delta,
            "media_probe_size": size + probe_size_delta,
            "media_probed_at": None,
            "media_width": w,
            "media_height": h,
            "media_video_format": None,
            "media_duration_ms": ms,
            "media_hdr_format": None,
            "media_frame_rate": None,
            "media_bitrate": None,
            "media_container": None,
            "media_audio_langs": None,
            "media_subtitle_langs": None,
            "media_truncated": None,
        }
    return v


def _pair(want, a, b, dbs, *, ext=".mp4", tier="HD", acts=None, src=None, extra_kw=None):
    rows = []
    for x, y in dbs:
        cid = f"{a} {x}/{y}".strip()
        rows.append(
            pytest.param(
                want,
                [(a + ext, x), (b + ext, y)],
                tier,
                acts,
                src,
                extra_kw or {},
                id=cid,
            )
        )
    return rows


def _g(want, files, *, cid, tier="HD", acts=None, src=None, extra_kw=None):
    return pytest.param(want, list(files), tier, acts, src, extra_kw or {}, id=cid)


def _build_hard_cases():
    s = "SSIS-001"
    h = "HHD-800"
    cases = []
    # oracle-226b/hard.py 54 格
    cases += _pair(False, "SSIS-1", "SSIS-2", [(s, ""), ("", s), (s, s), ("", "")])
    cases += _pair(False, "女教師 1", "女教師 2", [("ABC-123", "ABC-124"), ("ABC-123", ""), ("", "")])
    cases += _pair(False, "女教師 part1", "女教師 part2", [("ABC-123", "ABC-124")])
    cases += _pair(True, "女教師 part1", "女教師 part2", [("", "")])
    for pfx in ("hhd800.com@", "[hhd800.com]", "hhd800.com ", "(hhd800.com)"):
        cases += _pair(False, pfx + "女教師 1", pfx + "女教師 2", [("", ""), (h, h), (h, "")])
    cases += _pair(False, "hhd800.com@SSIS-1", "hhd800.com@SSIS-2", [("", ""), (h, h), (s, "")])
    cases += _pair(
        True, "hhd800.com@HUNTB-269_1", "hhd800.com@HUNTB-269_2",
        [("HUNTB-269", "HUNTB-269"), ("HUNTB-269", ""), ("", "")],
    )
    cases += _pair(False, "ABC-123@女教師 part1", "ABC-123@女教師 part2", [("ABC-123", "ABC-124")])
    cases += _pair(False, "ABC-123@女教師 1", "ABC-123@女教師 2", [("ABC-123", "ABC-124")])
    cases.append(_g(
        True,
        [(f"489155.com@CRVR-270-R{i}.mp4", n) for i, n in zip(range(1, 5), ["CRVR-270", "", "", ""], strict=True)],
        cid="CRVR-270-R1..4 one-db",
    ))
    cases.append(_g(
        True,
        [(f"489155.com@CRVR-270-R{i}.mp4", "") for i in range(1, 5)],
        cid="CRVR-270-R1..4 no-db",
    ))
    for i, d in enumerate((("SIVR-512", "SIVR-512"), ("SIVR-512", ""), ("", ""))):
        cases.append(_g(
            True,
            [("4K688.com@sivr00512.part1_8K_sbs.mp4", d[0]), ("4K688.com@sivr00512.part2_8K.mp4", d[1])],
            cid=f"SIVR-512-sbs-{i}",
            acts=[38, 24],
            src=62,
        ))
    cases.append(_g(
        True,
        [("[7SOE-339].avi", "7SOE-339"), ("[7SOE-339].B.AVI", "")],
        cid="7SOE-339 unlabelled-part1",
        acts=[60, 60],
        src=120,
    ))
    cases += _pair(True, "PGD481A", "PGD481B", [("PGD-481", "PGD-481"), ("PGD-481", ""), ("", "")])
    cases += _pair(True, "MIDD150A", "MIDD150B", [("MIDD-150", "MIDD-150"), ("", "")])
    cases += _pair(
        True, "041710_816-1pon-whole1_hd", "041710_816-1pon-whole2_hd",
        [("041710_816", "041710_816"), ("041710_816", ""), ("", "")],
    )
    cases += _pair(True, "[7IPZ-108] x 1", "[7IPZ-108] x 2", [("7IPZ-108", "ipz108")])
    cases += _pair(True, "sivr00272_1_LTX", "sivr00272_2_LTX", [("SIVR-00272", "SIVR-272"), ("SIVR-272", "")])
    cases += _pair(True, "[9MIZD-097] x 1", "[9MIZD-097] x 2", [("9MIZD-097", "MIZD-097")])
    cases += _pair(True, "FC2-PPV-1234567-1", "FC2-PPV-1234567-2", [("FC2-1234567", ""), ("", "")])
    cases += _pair(True, "ABC-123-1中文字幕", "ABC-123-2中文字幕", [("ABC-123", "")])
    cases += _pair(True, "ABC-123 part01", "ABC-123 part02", [("ABC-123", "")])
    cases += _pair(True, "ABC-123 partA", "ABC-123 partB", [("ABC-123", "")])
    cases += _pair(False, "SNOS-279-1", "SNOS-279-2", [("SNOS-279", "SNOS-279")], acts=[118, 117], src=118)
    cases += _pair(False, "Video 1", "Video 2", [("", "")])

    # 必加 3 列（id 固定、不可刪）
    cases.append(_g(
        False,
        [("第一會所新片@SIS001@女優 1.mp4", ""), ("第一會所新片@SIS001@女優 2.mp4", "")],
        cid="第一會所新片@SIS001@女優 1",
    ))
    cases.append(_g(
        False,
        [("ABC-123@DEF-456 1.mp4", "ABC-123"), ("ABC-123@DEF-456 2.mp4", "DEF-456")],
        cid="ABC-123@DEF-456 1",
    ))
    cases.append(_g(
        False,
        [("ABC-123@女教師 part1.mp4", "ABC-123"), ("ABC-123@女教師 part2.mp4", "ABC-124")],
        cid="ABC-123@女教師 part1",
    ))

    # DoD / 預算另加列 + key 失配列 + VR 無證據列
    cases.append(_g(
        True,
        [("課程影片 part1.mp4", "CRS-001"), ("課程影片 part2.mp4", "")],
        cid="explicit-partial-db",
    ))
    cases.append(_g(
        False,
        [("vol.1.mp4", ""), ("vol.2.mp4", "")],
        cid="vol.1/vol.2",
    ))
    cases.append(_g(
        False,
        [("VTS_01_1.vob", ""), ("VTS_01_2.vob", "")],
        cid="VTS_01_1/VTS_01_2",
    ))
    cases.append(_g(
        False,
        [("ABC-123-1.mp4", "ABC-123"), ("ABC-123-2.mp4", "ABC-123")],
        cid="probe-key-mismatch",
        extra_kw={"probe_mtime_delta": 1.0},
    ))
    cases.append(_g(
        False,
        [("SIVR-512.part1_sbs.mp4", "SIVR-512"), ("SIVR-512.part2.mp4", "SIVR-512")],
        cid="vr-sbs-no-evidence",
        acts=[38, 24],
        src=None,
    ))
    # T1fix：前綴不同不混桶（partA/B 不併裸 -C、R1/R2 不併裸 -3）
    cases.append(_g(
        True,
        [("ABC-123-partA.mp4", "ABC-123"), ("ABC-123-partB.mp4", "ABC-123"), ("ABC-123-C.mp4", "ABC-123")],
        cid="prefix-partAB-plus-bare-C",
        acts=[60, 60, 120],
        extra_kw={"want_groups": [("ABC-123-partA.mp4", "ABC-123-partB.mp4"), ("ABC-123-C.mp4",)]},
    ))
    cases.append(_g(
        True,
        [
            ("ABC-123-partA.mp4", "ABC-123"), ("ABC-123-partB.mp4", "ABC-123"),
            ("ABC-123-partC.mp4", "ABC-123"), ("ABC-123-partD.mp4", "ABC-123"),
            ("ABC-123-C.mp4", "ABC-123"),
        ],
        cid="prefix-partAD-plus-bare-C-diff-tier",
        acts=[30, 30, 30, 30, 120],
        extra_kw={
            "tiers": ["8K", "8K", "8K", "8K", "HD"],
            "want_groups": [
                ("ABC-123-partA.mp4", "ABC-123-partB.mp4", "ABC-123-partC.mp4", "ABC-123-partD.mp4"),
                ("ABC-123-C.mp4",),
            ],
        },
    ))
    cases.append(_g(
        True,
        [("ABC-123-R1.mp4", "ABC-123"), ("ABC-123-R2.mp4", "ABC-123"), ("ABC-123-3.mp4", "ABC-123")],
        cid="prefix-R1R2-plus-bare-3",
        acts=[60, 60, 120],
        extra_kw={"want_groups": [("ABC-123-R1.mp4", "ABC-123-R2.mp4"), ("ABC-123-3.mp4",)]},
    ))
    return cases


@pytest.mark.parametrize("want_merge,files,tier,acts,src,extra_kw", _build_hard_cases())
def test_hard_table(want_merge, files, tier, acts, src, extra_kw):
    kw = dict(extra_kw)
    want_groups = kw.pop("want_groups", None)
    tiers = kw.pop("tiers", None)
    rows = [
        _make_video(
            name, num, tier=(tiers[i] if tiers else tier),
            act=(acts[i] if acts else 50.0),
            src=src,
            **kw,
        )
        for i, (name, num) in enumerate(files)
    ]
    groups = group_rows(rows, lambda r: r.path)
    if want_groups is not None:
        got = sorted(tuple(m.path.split("/")[-1] for m in g.members) for g in groups)
        assert got == sorted(want_groups)
    else:
        merged = any(len(g.members) == len(rows) for g in groups)
        assert merged is want_merge


def test_input_order_invariance():
    # 含真歧義：「同一檔在兩個 slot 都能成候選」（數字 {1A,2A} 與字母 {1A,1B} 共用 1 A）、VR 兩步共存
    base_rows = [
        _make_video("ABC-100 part1.mp4", "ABC-100", tier="HD", act=40),
        _make_video("ABC-100 part2.mp4", "ABC-100", tier="HD", act=40),
        _make_video("ABC-100 1 A.mp4", "ABC-100", tier="HD", act=30),
        _make_video("ABC-100 2 A.mp4", "ABC-100", tier="HD", act=30),
        _make_video("ABC-100 1 B.mp4", "ABC-100", tier="HD", act=30),
        _make_video("SIVR-512.part1_sbs.mp4", "SIVR-512", tier="8K", act=38, src=62),
        _make_video("SIVR-512.part2_sbs.mp4", "SIVR-512", tier="8K", act=24, src=62),
        _make_video("SIVR-512.part1.mp4", "SIVR-512", tier="8K", act=38, src=62),
        _make_video("SIVR-512.part2.mp4", "SIVR-512", tier="8K", act=24, src=62),
        _make_video("PGD481A.mp4", "PGD-481", tier="HD", act=50),
        _make_video("PGD481B.mp4", "PGD-481", tier="HD", act=50),
    ]

    def snap(rows):
        gs = group_rows(rows, lambda r: r.path)
        return frozenset(
            (tuple(m.path for m in g.members), tuple(g.part_tokens))
            for g in gs
        )

    ref = snap(base_rows)
    for seed in range(25):
        shuffled = list(base_rows)
        random.Random(seed).shuffle(shuffled)
        assert snap(shuffled) == ref, f"seed={seed} 分組結果不同"

    # part1_sbs/part2_sbs 與 part1/part2 應在 B1 各自配成兩組，不混配
    sivr_groups = [
        sorted(p.split("/")[-1] for p in paths)
        for paths, _ in ref
        if any("SIVR-512" in p for p in paths)
    ]
    assert sorted(sivr_groups) == [
        ["SIVR-512.part1.mp4", "SIVR-512.part2.mp4"],
        ["SIVR-512.part1_sbs.mp4", "SIVR-512.part2_sbs.mp4"],
    ]

    # 數字 slot 優先於字母 slot：(1 A, 2 A) 成組、1 B 單檔
    ambig_groups = [
        tuple(p.split("/")[-1] for p in paths)
        for paths, _ in ref
        if any(p.endswith(("ABC-100 1 A.mp4", "ABC-100 2 A.mp4", "ABC-100 1 B.mp4")) for p in paths)
    ]
    assert sorted(ambig_groups) == [
        ("ABC-100 1 A.mp4", "ABC-100 2 A.mp4"),
        ("ABC-100 1 B.mp4",),
    ]


def test_legacy_equivalence():
    # PPX-008（無探針寫明組）、IPVR-399 形（.PART1_8K）
    ppx = [
        _make_video("PPX-008-cd1.mp4", "PPX-008", tier=None, act=None),
        _make_video("PPX-008-cd2.mp4", "PPX-008", tier=None, act=None),
    ]
    g_ppx = group_rows(ppx, lambda r: r.path)
    assert len(g_ppx) == 1 and g_ppx[0].part_tokens == ["cd1", "cd2"]
    assert getattr(g_ppx[0], "inferred", False) is False

    ipvr = [
        _make_video("IPVR-399.PART1_8K.mp4", "IPVR-399", tier=None, act=None),
        _make_video("IPVR-399.PART2_8K.mp4", "IPVR-399", tier=None, act=None),
    ]
    g_ipvr = group_rows(ipvr, lambda r: r.path)
    assert len(g_ipvr) == 1 and g_ipvr[0].part_tokens == ["part1", "part2"]

    # X + X-cd2 無探針證據仍兩單檔
    x_cd2 = [
        _make_video("ABC-123.mp4", "ABC-123", tier=None, act=None),
        _make_video("ABC-123-cd2.mp4", "ABC-123", tier=None, act=None),
    ]
    assert len(group_rows(x_cd2, lambda r: r.path)) == 2

    # cd1.mp4 + cd1.mkv 仍兩單檔
    dup = [
        _make_video("ABC-123-cd1.mp4", "ABC-123", tier="HD", act=50),
        _make_video("ABC-123-cd1.mkv", "ABC-123", tier="HD", act=50),
    ]
    assert len(group_rows(dup, lambda r: r.path)) == 2

    # 只有 path 的 stub 列照舊行為
    stubs = [
        SimpleNamespace(path="/x/STUB-1-cd1.mp4"),
        SimpleNamespace(path="/x/STUB-1-cd2.mp4"),
        SimpleNamespace(path="/x/STUB-2.mp4"),
    ]
    g_stubs = group_rows(stubs, lambda r: r.path)
    assert [g.part_tokens for g in g_stubs] == [["cd1", "cd2"], []]
