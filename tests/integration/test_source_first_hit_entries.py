"""TASK-215a-T2b：預覽／唯讀重刮、REST 精確搜尋改首擊——三個入口只問第一家就停。

只換來源的 search（app_sandbox.sources），wrapper 與 search_jav 全程跑真的；斷言看「問了哪幾家」。
"""
import pytest

from core.scrapers.models import Video


def _setup_sources(app_sandbox):
    def card(sid):
        return lambda number: Video(number=number, title=f"{sid} 獨家標題",
                                    cover_url=f"https://example.com/{sid}.jpg", source=sid)

    app_sandbox.sources(dmm=card("dmm"), javbus=card("javbus"))


def test_rescrape_preview_auto_asks_first_source_only(client, app_sandbox):
    """燈箱進階重刮選「自動」按預覽：只問第一家（dmm）就停，來源欄顯示 dmm。"""
    _setup_sources(app_sandbox)

    response = client.post("/api/rescrape/preview", json={"number": "SONE-205", "source": "auto"})

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["source"] == "dmm"
    assert app_sandbox.asked == [("dmm", "SONE-205")]


def test_readonly_rescrape_auto_asks_first_source_only(app_sandbox, tmp_path):
    """唯讀來源片進階重刮選「自動」：只問第一家；封面取 dmm 那張卡。"""
    from core.readonly_producer import resolve_ingest_plan

    _setup_sources(app_sandbox)
    video = app_sandbox.film(tmp_path / "SRC-001.mp4")

    meta, cover_strategy = resolve_ingest_plan(str(video), "SRC-001", {}, action="rescrape")

    assert app_sandbox.asked == [("dmm", "SRC-001")]
    assert cover_strategy == ("download", "https://example.com/dmm.jpg")
    assert meta["source"] == "dmm"


@pytest.mark.parametrize(
    "source,expected",
    [
        pytest.param(None, "dmm", id="omit_source"),
        pytest.param("auto", "dmm", id="explicit_auto"),
        pytest.param("javbus", "javbus", id="explicit_javbus"),
    ],
)
def test_rest_exact_asks_first_source_only(client, app_sandbox, source, expected):
    """AI 助理精確搜尋：省略 source 與明傳 auto 都只問第一家；單源行為不變。"""
    _setup_sources(app_sandbox)

    params = {"q": "SSIS-001", "mode": "exact"}
    if source is not None:
        params["source"] = source
    response = client.get("/api/search", params=params)

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert app_sandbox.asked == [(expected, "SSIS-001")]
