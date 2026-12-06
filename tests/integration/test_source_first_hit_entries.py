"""TASK-215a-T2b：預覽／唯讀重刮、REST 精確搜尋改首擊——三個入口只問第一家就停。

替身放在來源層（R2-2）：只把 core.scraper 內的來源類別換成自家 fake，
wrapper 與 search_jav 全程跑真的；asked 序列是唯一斷言對象。
"""
from unittest.mock import PropertyMock, patch

import pytest

import core.scraper as sc
from core.scrapers.models import Video


def _make_video(sid, number, title, cover):
    return Video(
        number=number,
        title=title,
        actresses=[],
        date="2024-01-01",
        maker="Test Maker",
        cover_url=cover,
        tags=[],
        source=sid,
        detail_url="https://example.com/%s/%s" % (sid, number),
        summary="",
        rating=None,
    )


def _setup_source_layer(monkeypatch, asked):
    """來源層替身＋路由開關，三支測試共用（R2-2 必要成本）。"""
    monkeypatch.setattr(sc, "get_enabled_source_ids", lambda availability_map=None: ["dmm", "javbus"])
    monkeypatch.setattr(sc.metatube_state, "routing_availability_map", lambda: {})
    monkeypatch.setattr(type(sc.metatube_state), "is_connected", PropertyMock(return_value=False))
    monkeypatch.setattr(sc, "is_uncensored_mode_effective", lambda config: False)
    monkeypatch.setattr(sc, "load_config", lambda: {})
    cards = {
        "dmm": ("DMM 獨家標題", "https://example.com/dmm.jpg"),
        "javbus": ("JavBus 獨家標題", "https://example.com/javbus.jpg"),
        "jav321": ("JAV321 獨家標題", "https://example.com/jav321.jpg"),
        "javdb": ("JavDB 獨家標題", "https://example.com/javdb.jpg"),
    }

    def _fake_cls(sid):
        title, cover = cards[sid]

        class _FakeSource:
            def __init__(self, *a, **kw):
                pass

            def search(self, term):
                asked.append(sid)
                return _make_video(sid, term, title, cover)

        return _FakeSource

    monkeypatch.setattr(sc, "DMMScraper", _fake_cls("dmm"))
    monkeypatch.setattr(sc, "JavBusScraper", _fake_cls("javbus"))
    monkeypatch.setattr(sc, "JAV321Scraper", _fake_cls("jav321"))
    monkeypatch.setattr(sc, "JavDBScraper", _fake_cls("javdb"))


def test_rescrape_preview_auto_asks_first_source_only(client, monkeypatch):
    """燈箱進階重刮選「自動」按預覽：只問第一家（dmm）就停，來源欄顯示 dmm。"""
    asked = []
    _setup_source_layer(monkeypatch, asked)

    response = client.post("/api/rescrape/preview", json={"number": "SONE-205", "source": "auto"})

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["source"] == "dmm"
    assert asked == ["dmm"]


def test_readonly_rescrape_auto_asks_first_source_only(tmp_path, monkeypatch):
    """唯讀來源片進階重刮選「自動」：只問第一家；封面取 dmm 那張卡。"""
    from core.readonly_producer import resolve_ingest_plan

    asked = []
    _setup_source_layer(monkeypatch, asked)

    video = tmp_path / "SRC-001.mp4"
    video.write_bytes(b"FAKE")

    with patch("core.readonly_producer.VideoScanner") as MockVS:
        MockVS.return_value.find_cover_image.return_value = str(tmp_path / "local.jpg")
        meta, cover_strategy = resolve_ingest_plan(str(video), "SRC-001", {}, action="rescrape")

    assert asked == ["dmm"]
    assert cover_strategy == ("download", "https://example.com/dmm.jpg")
    assert meta["source"] == "dmm"


@pytest.mark.parametrize(
    "source,expected",
    [
        pytest.param(None, ["dmm"], id="omit_source"),
        pytest.param("auto", ["dmm"], id="explicit_auto"),
        pytest.param("javbus", ["javbus"], id="explicit_javbus"),
    ],
)
def test_rest_exact_asks_first_source_only(client, monkeypatch, source, expected):
    """AI 助理精確搜尋：省略 source 與明傳 auto 都只問第一家；單源行為不變。"""
    asked = []
    _setup_source_layer(monkeypatch, asked)

    params = {"q": "SSIS-001", "mode": "exact"}
    if source is not None:
        params["source"] = source
    response = client.get("/api/search", params=params)

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert asked == expected
