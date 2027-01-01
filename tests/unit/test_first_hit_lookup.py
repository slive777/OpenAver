"""補資料沒補到時，畫面要說「查無」「連不上」還是不下定論（`lookup`）。"""
import os

import pytest

from core.database import Video
from core.enricher import enrich_single
from core.path_utils import to_file_uri
from core.scraper import search_jav, smart_search
from core.scrapers.errors import SourceUnreachable


@pytest.mark.parametrize("number,source,error,expected", [
    ("SONE-205", "dmm", None, "empty"),
    ("SONE-205", "dmm", SourceUnreachable("offline"), "unreachable"),
    ("SONE-205", "dmm", TimeoutError("timeout"), "unknown"),
    ("SONE-205", "d2pass", None, "unknown"),  # 有碼來源全關：問的都不是這部片會在的地方
    ("not a number", "dmm", None, "unknown"),
])
def test_says_not_found_only_when_really_asked(app_sandbox, number, source, error, expected):
    def no_answer(_number):
        if error:
            raise error

    app_sandbox.sources(**{source: no_answer})
    trace = {}
    assert search_jav(number, first_hit=True, trace=trace) is None
    assert trace["lookup"] == expected


def test_asking_nobody_is_not_not_found(app_sandbox):
    """來源全關、一家都沒問到：不能算查無。"""
    app_sandbox.sources()
    meta = {}
    assert smart_search("SONE-205", meta=meta, trace={}) == []
    assert not meta.get("exact_empty")


def test_write_failure_is_not_reported_as_not_found(app_sandbox, monkeypatch):
    """資料列都齊、只差片名：查無照樣把 NFO 寫出去；這時寫檔失敗要說失敗，不能說查無。"""
    app_sandbox.sources(dmm=None)
    video = app_sandbox.film(app_sandbox.folder() / "SONE-205.mp4")
    app_sandbox.repo().upsert(Video(
        path=to_file_uri(str(video)), number="SONE-205", title="[SONE-205]", actresses=["A"], maker="M",
        director="D", series="S", label="L", tags=["T"], release_date="2024-01-01"))

    def enrich():
        return enrich_single(str(video), "SONE-205", write_cover=False, overwrite_existing=True)

    result = enrich()
    assert (result.nfo_written, result.lookup) == (True, "empty")

    def denied(*_a, **_k):
        raise PermissionError("denied")

    monkeypatch.setattr(os, "replace", denied)
    result = enrich()
    assert (result.reason, result.lookup) == ("error", None)
