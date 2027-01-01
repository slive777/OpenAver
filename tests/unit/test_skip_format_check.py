"""TASK-183-T1：進階搜尋「JavDB 照原樣查」（skip_format_check）。零網路：JavDB 的兩條查詢通道換成只記番號。"""
import pytest

from core.readonly_producer import resolve_ingest_plan
from core.scraper import search_jav, search_jav_single_source
from core.scrapers import javdb_auth
from core.scrapers.javdb import JavDBScraper


@pytest.fixture
def asked(app_sandbox, javdb_logged_in, monkeypatch):
    """真的送去 JavDB 查的番號。"""
    app_sandbox.enable_sources("javdb")
    numbers = []
    monkeypatch.setattr(JavDBScraper, "search_via_api", lambda self, number: numbers.append(number))
    monkeypatch.setattr(JavDBScraper, "search_via_html", lambda self, number: None)
    with javdb_auth.login_scope(True):
        yield numbers


@pytest.mark.parametrize("search,source,as_is,sent", [
    (search_jav, "javdb", True, ["MKD-S85"]),
    (search_jav_single_source, "javdb", True, ["MKD-S85"]),
    (search_jav, "javdb", False, []),
    (search_jav, "auto", True, []),  # 自動搜尋不放寬
])
def test_odd_number_reaches_javdb_only_as_is(asked, search, source, as_is, sent):
    assert search("MKD-S85", source, skip_format_check=as_is) is None
    assert asked == sent


def test_as_is_does_not_loosen_other_sources(app_sandbox):
    sent = []
    app_sandbox.images(lambda url: sent.append(url))  # JAV321 走 requests：有送就會記到
    assert search_jav("SONE", source="jav321", skip_format_check=True) is None
    assert sent == []
    search_jav("SONE-205", source="jav321")
    assert sent  # 對照：正常番號有送


@pytest.mark.parametrize("as_is", [True, False])
def test_rescrape_passes_as_is_to_javdb(client, app_sandbox, asked, as_is):
    video = app_sandbox.film(app_sandbox.folder() / "XXX-AV-20433.mp4")
    client.post("/api/enrich-single?manual=true", json={
        "file_path": str(video), "number": "XXX-AV-20433", "mode": "refresh_full",
        "overwrite_existing": True, "source": "javdb", "skip_format_check": as_is})
    assert asked == ["XXX-AV-20433"] * as_is


@pytest.mark.parametrize("action,sent", [("rescrape", ["MKD-S85"]), ("ingest", [])])
def test_readonly_source_passes_as_is_only_when_rescraping(app_sandbox, asked, action, sent):
    video = app_sandbox.film(app_sandbox.media / "MKD-S85.mp4")
    resolve_ingest_plan(str(video), "MKD-S85", {}, action=action, source="javdb", skip_format_check=True)
    assert asked == sent
