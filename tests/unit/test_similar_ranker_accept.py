"""TASK-224b-T1：SimilarRanker.accept 過濾與 is_vr_row。"""
from __future__ import annotations

import random
from unittest.mock import MagicMock, patch

import pytest

from core.database import Video
from core.similar.ranker import SimilarRanker

SEED = 22401
TOP_K = 20
# 修改 ranker.py 之前由 RUN_DIR/golden.py 產出並寫死
GOLDEN_IDS = [
    100, 101, 102, 200, 201, 202, 203, 301, 303, 304, 302, 300,
    5000, 5034, 5026, 5025, 5012, 5017, 5002, 5035,
]


@pytest.fixture(autouse=True)
def _isolate_canonicalize_cache():
    from core.similar.canonicalize import _invalidate_cache

    mock_alias_repo = MagicMock()
    mock_alias_repo.get_all.return_value = []
    _invalidate_cache()
    with patch("core.database.TagAliasRepository", return_value=mock_alias_repo), \
         patch("core.database.TagBlacklistRepository", return_value=MagicMock(**{"get_all.return_value": []})):
        yield
    _invalidate_cache()


def _v(
    *,
    id: int | None = None,
    tags: list | None = None,
    actresses: list[str] | None = None,
    series: str | None = None,
    maker: str = "",
    duration: int | None = None,
    release_date: str = "",
    number: str | None = None,
    path: str | None = None,
) -> Video:
    return Video(
        id=id,
        number=number,
        tags=tags or [],
        actresses=actresses or [],
        series=series,
        maker=maker,
        duration=duration,
        release_date=release_date,
        path=path or (f"/fake/accept_{id}.mp4" if id is not None else "/fake/accept_none.mp4"),
        title=f"a{id}",
        mtime=1.0,
    )


def _golden_corpus():
    padding = [_v(id=5000 + i, tags=[f"pad_{i}"], number=None) for i in range(40)]
    target = _v(id=1, number="ABC-001", tags=["rareA", "rareB", "rareC"])
    tier1 = [
        _v(id=100 + i, number=f"OTH-{i:03d}", tags=["rareA", "rareB", f"unique{i}"])
        for i in range(3)
    ]
    tier2 = [
        _v(id=200 + i, number=f"OTHER-{i:03d}", tags=["rareA", f"u2_{i}"])
        for i in range(4)
    ]
    tier3 = [
        _v(id=300 + i, number=f"ABC-{i + 100:03d}", tags=[f"u3_{i}"])
        for i in range(5)
    ]
    return padding + [target] + tier1 + tier2 + tier3, target


def test_default_accept_none_output_identical():
    """特徵測試：不帶 accept 時固定 seed 下輸出與修改前逐筆相同（實作前就綠）。"""
    corpus, target = _golden_corpus()
    random.seed(SEED)
    out = SimilarRanker(corpus).rank(target, top_k=TOP_K)
    assert [c.id for c in out] == GOLDEN_IDS


def test_accept_filters_every_tier_including_random_fallback():
    """accept 在 tier1／2／4 都生效；target 無 useful tag 時全走 tier4 也濾。"""
    padding = [_v(id=8000 + i, tags=[f"pad_{i}"], number=None) for i in range(40)]
    target = _v(id=1, number="ABC-001", tags=["rareA", "rareB", "rareC"])

    # tier1：≥2 共同 useful tag；VR／非 VR 各半
    tier1_vr = [
        _v(id=110 + i, number=f"T1V-{i:03d}", tags=["rareA", "rareB", "VR", f"t1v{i}"])
        for i in range(2)
    ]
    tier1_flat = [
        _v(id=120 + i, number=f"T1F-{i:03d}", tags=["rareA", "rareB", f"t1f{i}"])
        for i in range(2)
    ]
    # tier2：恰 1 共同 useful tag
    tier2_vr = [
        _v(id=210 + i, number=f"T2V-{i:03d}", tags=["rareA", "VR", f"t2v{i}"])
        for i in range(2)
    ]
    tier2_flat = [
        _v(id=220 + i, number=f"T2F-{i:03d}", tags=["rareA", f"t2f{i}"])
        for i in range(2)
    ]
    # tier4 池：無共同 tag；VR／非 VR（VR ≥8 才能補滿 top_k=12＝2+2+8）
    tier4_vr = [
        _v(id=410 + i, tags=["VR", f"t4v{i}"], number=None)
        for i in range(8)
    ]
    tier4_flat = [
        _v(id=420 + i, tags=[f"t4f{i}"], number=None)
        for i in range(8)
    ]

    corpus = (
        padding + [target]
        + tier1_vr + tier1_flat
        + tier2_vr + tier2_flat
        + tier4_vr + tier4_flat
    )
    accept = lambda v: any(isinstance(t, str) and "VR" in t.upper() for t in (v.tags or []))

    random.seed(7)
    out = SimilarRanker(corpus).rank(target, top_k=12, accept=accept)
    assert out, "accept 不應把結果濾光"
    assert all(accept(c) for c in out)
    out_ids = {c.id for c in out}
    assert out_ids & {110, 111}, "tier1 VR 應可進"
    assert out_ids & {210, 211}, "tier2 VR 應可進（補位）"
    assert not (out_ids & {120, 121, 220, 221}), "非 VR 不得混入"
    # top_k 大於 tier1+2 VR → 必須走到 random fallback，且仍全 VR
    assert len(out) == 12
    assert out_ids & {410, 411, 412, 413, 414, 415, 416, 417}

    # 子情境：target 無 useful tag → 全走 tier4；accept 仍濾
    bare = _v(id=2, number=None, tags=["common"])
    hot_pad = [_v(id=9000 + i, tags=["common", f"hp{i}"], number=None) for i in range(30)]
    t4_only = SimilarRanker(
        hot_pad + [bare] + tier4_vr + tier4_flat
    ).rank(bare, top_k=8, accept=accept)
    assert len(t4_only) == 8
    assert all(accept(c) for c in t4_only)
    assert all(c.id in {410, 411, 412, 413, 414, 415, 416, 417} for c in t4_only)


@pytest.mark.parametrize(
    "filename,tags,expected",
    [
        ("ABC-001.mp4", ["VR専用"], True),
        ("ABC-001.mp4", ["8KVR"], True),
        ("ABC-001-VR.mp4", [], True),
        ("VRTM-456.mp4", [], False),
        ("ABC-001.mp4", ["巨乳"], False),
        ("ABC-001.mp4", ["foo", None, 1, ""], False),
    ],
)
def test_is_vr_row_cases(filename, tags, expected):
    from core.cover_attributes import is_vr_row

    row = _v(id=1, tags=tags, path=f"/fake/{filename}", number="VRTM-456")
    assert is_vr_row(row, filename) is expected
