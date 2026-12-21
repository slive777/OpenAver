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
    nfo: bool = False,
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
        nfo_mtime=2000.0 if nfo else 0.0,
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


def _g(cid, want, files, *, acts=None, src=None, tiers=None, **kw):
    return pytest.param(want, list(files), acts, src, tiers, kw, id=cid)


def _build_hard_cases():
    return [
        _g("MCSR own numbers", False, [("MCSR-042-01.mp4", "MCSR-042-01", True), ("MCSR-042-02.mp4", "MCSR-042-02", True)]),
        _g("MCSR same number full-length", False, [("MCSR-042-01.mp4", "MCSR-042", True), ("MCSR-042-02.mp4", "MCSR-042", True)], acts=[60, 60], src=60),
        _g("MCSR same number split-like", True, [("MCSR-042-01.mp4", "MCSR-042", True), ("MCSR-042-02.mp4", "MCSR-042", True)], acts=[30, 30], src=60),
        _g("no NFO at all", False, [("ABC-123-1.mp4", "ABC-123", False), ("ABC-123-2.mp4", "ABC-123", False)]),
        _g("one NFO other db empty", True, [("ABC-123-1.mp4", "ABC-123", True), ("ABC-123-2.mp4", "", False)]),
        _g("one NFO other unrecognised", False, [("女教師 1.mp4", "ABC-123", True), ("女教師 2.mp4", "", False)]),
        _g(
            "女教師 1 2 plus unrecognised 3",
            None,
            [("女教師 1.mp4", "ABC-123", True), ("女教師 2.mp4", "ABC-123", True), ("女教師 3.mp4", "", False)],
            want_groups=[("女教師 1.mp4", "女教師 2.mp4"), ("女教師 3.mp4",)],
        ),
        _g("女教師 different NFO numbers", False, [("女教師 1.mp4", "ABC-123", True), ("女教師 2.mp4", "ABC-124", True)]),
        _g("SSIS-1 2 own numbers", False, [("SSIS-1.mp4", "SSIS-001", True), ("SSIS-2.mp4", "SSIS-002", True)]),
        _g("part01 NFO plus part02 guessed", False, [("SIVR-512-part01.mp4", "SIVR-512", True), ("SIVR-512-part02.mp4", "PART-02", False)]),
        _g("part01 plus part02 fixed", True, [("SIVR-512-part01.mp4", "SIVR-512", True), ("SIVR-512-part02.mp4", "SIVR-512", False)]),
        _g(
            "cd1 cd2 guessed other number",
            True,
            [("SIVR-512-cd1_MKX200.mp4", "SIVR-512", True), ("SIVR-512-cd2_MKX200.mp4", "MKX-200", False)],
            want_inferred=False,
        ),
        _g("cd1 cd2 both NFO different", False, [("ABC-123-cd1.mp4", "ABC-123", True), ("ABC-123-cd2.mp4", "ABC-124", True)]),
        _g("explicit no NFO partial db", True, [("課程影片 part1.mp4", "CRS-001", False), ("課程影片 part2.mp4", "", False)]),
        _g(
            "third file NFO candidates none",
            None,
            [("ABC-123-1.mp4", "ABC-123", False), ("ABC-123-2.mp4", "ABC-123", False), ("ABC-123.mp4", "ABC-123", True)],
            want_groups=[("ABC-123-1.mp4",), ("ABC-123-2.mp4",), ("ABC-123.mp4",)],
        ),
        _g("X plus X.B", True, [("ABC-123.mp4", "ABC-123", True), ("ABC-123.B.mp4", "ABC-123", False)], acts=[60, 60], src=120),
        _g("X plus X.B different tier", False, [("ABC-123.mp4", "ABC-123", True), ("ABC-123.B.mp4", "ABC-123", False)], acts=[60, 60], src=120, tiers=["HD", "SD"]),
        _g("sbs", True, [("sivr00512.part1_8K_sbs.mp4", "SIVR-512", True), ("sivr00512.part2_8K.mp4", "SIVR-512", False)], acts=[38, 24], src=62),
        _g(
            "partA partB plus -C",
            None,
            [("ABC-123-partA.mp4", "ABC-123", True), ("ABC-123-partB.mp4", "ABC-123", True), ("ABC-123-C.mp4", "ABC-123", True)],
            acts=[60, 60, 120],
            want_groups=[("ABC-123-partA.mp4", "ABC-123-partB.mp4"), ("ABC-123-C.mp4",)],
        ),
        _g("7IPZ-108 ipz108", True, [("[7IPZ-108] x 1.mp4", "7IPZ-108", True), ("[7IPZ-108] x 2.mp4", "ipz108", False)]),
        _g("sivr00272 padded", True, [("sivr00272_1_LTX.mp4", "SIVR-00272", True), ("sivr00272_2_LTX.mp4", "SIVR-272", False)]),
        _g("022512_283", True, [("022512_283-1.mp4", "022512_283", True), ("022512_283-2.mp4", "", False)]),
        _g("1.mp4 2.mp4 same number", True, [("1.mp4", "ABC-123", True), ("2.mp4", "ABC-123", True)]),
        _g("full-length duplicates", False, [("SNOS-279-1.mp4", "SNOS-279", True), ("SNOS-279-2.mp4", "SNOS-279", True)], acts=[118, 117], src=118),
        _g("no number serials", False, [("VTS_01_1.vob", "", False), ("VTS_01_2.vob", "", False)]),
        _g("probe key mismatch", False, [("ABC-123-1.mp4", "ABC-123", True), ("ABC-123-2.mp4", "ABC-123", True)], probe_mtime_delta=1.0),
        _g("PGD481A B", True, [("PGD481A.mp4", "PGD-481", True), ("PGD481B.mp4", "", False)]),
        _g(
            "CRVR R1..4 one NFO",
            True,
            [(f"CRVR-270-R{i}.mp4", "CRVR-270" if i == 1 else "", i == 1) for i in range(1, 5)],
        ),
    ]


@pytest.mark.parametrize("want_merge,files,acts,src,tiers,extra_kw", _build_hard_cases())
def test_hard_table(want_merge, files, acts, src, tiers, extra_kw):
    kw = dict(extra_kw)
    want_groups = kw.pop("want_groups", None)
    want_inferred = kw.pop("want_inferred", None)
    rows = [
        _make_video(
            name,
            num,
            tier=(tiers[i] if tiers else "HD"),
            act=(acts[i] if acts else 50.0),
            src=src,
            nfo=nfo,
            **kw,
        )
        for i, (name, num, nfo) in enumerate(files)
    ]
    groups = group_rows(rows, lambda r: r.path)
    if want_groups is not None:
        got = sorted(tuple(m.path.split("/")[-1] for m in g.members) for g in groups)
        assert got == sorted(want_groups)
    else:
        merged = any(len(g.members) == len(rows) for g in groups)
        assert merged is want_merge
        if want_inferred is not None:
            assert groups[0].inferred is want_inferred


def test_input_order_invariance():
    # 含真歧義：「同一檔在兩個 slot 都能成候選」（數字 {1A,2A} 與字母 {1A,1B} 共用 1 A）、VR 兩步共存
    base_rows = [
        _make_video("ABC-100 part1.mp4", "ABC-100", tier="HD", act=40, nfo=True),
        _make_video("ABC-100 part2.mp4", "ABC-100", tier="HD", act=40, nfo=True),
        _make_video("ABC-100 1 A.mp4", "ABC-100", tier="HD", act=30, nfo=True),
        _make_video("ABC-100 2 A.mp4", "ABC-100", tier="HD", act=30, nfo=True),
        _make_video("ABC-100 1 B.mp4", "ABC-100", tier="HD", act=30, nfo=True),
        _make_video("SIVR-512.part1_sbs.mp4", "SIVR-512", tier="8K", act=38, src=62, nfo=True),
        _make_video("SIVR-512.part2_sbs.mp4", "SIVR-512", tier="8K", act=24, src=62, nfo=True),
        _make_video("SIVR-512.part1.mp4", "SIVR-512", tier="8K", act=38, src=62, nfo=True),
        _make_video("SIVR-512.part2.mp4", "SIVR-512", tier="8K", act=24, src=62, nfo=True),
        _make_video("PGD481A.mp4", "PGD-481", tier="HD", act=50, nfo=True),
        _make_video("PGD481B.mp4", "PGD-481", tier="HD", act=50, nfo=True),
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
