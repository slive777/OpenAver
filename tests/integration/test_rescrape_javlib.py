"""javlibrary 的重刮：預覽（一版或多版）與選定版本（detail_url）寫入。

換掉的是 JavLibraryScraper 自己的兩個方法（解析完、回我們自己的 Video），其餘照真的跑。
"""
import xml.etree.ElementTree as ET

import pytest

from core.scrapers import models
from core.scrapers.javlibrary import JavLibraryScraper

DETAIL = "https://www.javlibrary.com/ja/javme3bu7e.html"


def version(title, **extra):
    return models.Video(number="MIDV-010", title=title, detail_url=DETAIL, source="javlibrary", **extra)


@pytest.mark.parametrize("titles", [["新片", "舊片"], ["新片"]], ids=["兩版", "一版"])
def test_preview_lists_candidates_only_when_there_are_several(client, monkeypatch, titles):
    monkeypatch.setattr(JavLibraryScraper, "search_all_versions", lambda self, n: [version(t) for t in titles])

    data = client.post("/api/rescrape/preview", json={"number": "MIDV-010", "source": "javlibrary"}).json()

    assert data["success"] is True
    if len(titles) > 1:
        assert [c["title"] for c in data["candidates"]] == titles and "number" not in data
    else:
        assert "candidates" not in data and (data["number"], data["title"]) == ("MIDV-010", "新片")


@pytest.fixture
def fetched(app_sandbox, monkeypatch):
    """選定版本的抓取：記下問了哪個網址。回 (sandbox, 影片, 紀錄)。"""
    calls = []

    def fetch(self, url, number):
        calls.append((url, number))
        return version("新片", rating=4.5, summary="簡介內容")

    app_sandbox.sources()
    monkeypatch.setattr(JavLibraryScraper, "fetch_by_detail_url", fetch)
    return app_sandbox, app_sandbox.film(app_sandbox.media / "MIDV-010.mp4"), calls


def confirm(client, video, url):
    return client.post("/api/enrich-single", json={
        "file_path": str(video), "number": "MIDV-010", "source": "javlibrary", "detail_url": url,
        "mode": "refresh_full", "overwrite_existing": True}).json()


def test_confirmed_version_is_written_with_rating_and_plot(client, fetched):
    """按確認 → 寫的是選定那一版，評分與簡介也進 NFO（不重新搜尋）。"""
    sandbox, video, calls = fetched

    assert confirm(client, video, DETAIL)["success"] is True

    assert calls == [(DETAIL, "MIDV-010")] and sandbox.asked == []
    nfo = ET.parse(video.with_suffix(".nfo")).getroot()
    assert [nfo.findtext(t) for t in ("title", "rating", "plot")] == ["[MIDV-010]新片", "9.0", "簡介內容"]


def test_non_javlibrary_detail_url_is_never_fetched(client, fetched):
    """SSRF 守衛：內網位址、外站、前綴繞過、http → 拒絕、不抓、不寫。"""
    _, video, calls = fetched
    for bad in ("http://169.254.169.254/latest/meta-data/", "https://evil.com/x.html",
                "https://www.javlibrary.com.evil.com/ja/x.html", "http://www.javlibrary.com/ja/x.html"):
        assert confirm(client, video, bad)["success"] is False, f"應拒絕 {bad}"
    assert calls == [] and not video.with_suffix(".nfo").exists()
