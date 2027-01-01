"""TASK-163a-T5 — 重刮預覽／指定來源搜尋回報 access_error。

假回應只驗接線；2026-10-09 實測台灣直連活站回 200，沒有可重現的真封鎖回應。
"""
from core.scraper import search_jav
from core.scrapers.errors import SourceBlocked
from core.scrapers.models import Video


def test_auto_search_dmm_refused_other_sources_still_return(app_sandbox):
    def blocked(number):
        raise SourceBlocked("DMM: HTTP 403")

    app_sandbox.sources(dmm=blocked,
                        javbus=lambda number: Video(number=number, title="t", source="javbus"))

    result = search_jav("SONE-205", source="auto")

    assert result is not None and result["_source"] == "javbus"
