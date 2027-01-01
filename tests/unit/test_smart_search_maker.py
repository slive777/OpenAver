"""175b-T8c：smart_search 的 maker 分支。

走真的 smart_search → 接力；JavBus 的片商清單換在 provider 的 run_maker（回我們自己的結果物件）。
不連外、不存站方檔（BE-TEST-43）。
"""

import pytest

from core.database import VideoRepository
from core.scraper import smart_search
from core.search_providers.javbus import JavBusProvider
from core.search_providers.types import MakerSearchResult


def _cards(*nums):
    return [{"number": n, "title": n} for n in nums]


@pytest.fixture
def maker(app_sandbox, monkeypatch):
    """只開 JavBus、認得 SOD；maker.result＝片商清單回什麼，maker.titles＝它收到的片庫樣本。"""
    class Maker:
        result = MakerSearchResult(_cards("SOD-1", "SOD-2"), True, None)
        titles = None

    def run_maker(self, maker_key, label, spellings, offset, *, titles, **kw):
        Maker.titles = titles
        return Maker.result

    monkeypatch.setattr(JavBusProvider, "run_maker", run_maker)
    monkeypatch.setattr("core.maker_names.known_makers", lambda: frozenset({"sod", "s1"}))
    app_sandbox.enable_sources("javbus")
    return Maker


def test_maker_branch_no_longer_raises_and_returns_list(maker):
    out = smart_search("SOD", resolve_makers=True)
    assert [(c["number"], c["_mode"]) for c in out] == [("SOD-1", "maker"), ("SOD-2", "maker")]


def test_meta_carries_maker_has_more(maker):
    """使用者打片商名、這頁有 1 部詳情失敗只剩 19 張 → 「載入更多」仍依來源 has_more"""
    for count, has_more in ((19, True), (20, False)):
        maker.result = MakerSearchResult(_cards(*[f"SOD-{i}" for i in range(count)]), has_more, None)
        meta = {}
        smart_search("SOD", resolve_makers=True, meta=meta)
        assert meta["has_more"] is has_more
    assert smart_search("SOD", resolve_makers=True)  # 不傳 meta 不報錯


def test_library_read_failure_gives_empty_titles_and_still_answers(maker, monkeypatch):
    def boom(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(VideoRepository, "get_library_title_rows", boom)
    assert len(smart_search("SOD", resolve_makers=True)) == 2
    assert maker.titles == []
