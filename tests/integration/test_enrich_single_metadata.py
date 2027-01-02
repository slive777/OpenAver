"""POST /api/enrich-single 帶 metadata（AI 拿手上的資料覆蓋一部片）：打端點，看 NFO、圖、資料列與通知。

覆蓋：零查詢寫入、重刮覆蓋錯值、metadata.source 保留值、番號守衛、封面預設、成功後移除書籤。
「沒說要換封面就不動封面／裁切」「沒帶簡介評分就沿用」在 test_library_user_data.py、
test_enrich_plot_and_readonly_cover.py。
"""
import xml.etree.ElementTree as ET

import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video, WishlistRepository
from core.path_utils import to_file_uri
from core.scrapers import models


@pytest.fixture(autouse=True)
def reset_buffer():
    """通知 buffer 是模組層級全域 deque，測試間必須清空，否則「恰好一筆」會閃爍。"""
    import web.routers.notifications as notif_mod
    notif_mod._notifications.clear()
    notif_mod._read_ids.clear()
    yield
    notif_mod._notifications.clear()
    notif_mod._read_ids.clear()


@pytest.fixture
def app(app_sandbox):
    app_sandbox.sources(javbus=None)
    app_sandbox.images(lambda _url: jpeg("blue"))
    return app_sandbox


def overwrite(client, video, number, **body):
    return client.post("/api/enrich-single", json={
        "file_path": str(video), "number": number, "mode": "refresh_full", "overwrite_existing": True, **body})


def nfo_of(video):
    return ET.parse(video.with_suffix(".nfo")).getroot()


def row_of(app, video):
    return app.repo().get_by_path(to_file_uri(str(video)))


def test_metadata_is_written_without_asking_any_source(client, app):
    """庫裡還沒有這部：不查任何來源，NFO 與資料列就是送進來的值。"""
    video = app.film(app.media / "ABC-123.mp4")

    data = overwrite(client, video, "ABC-123", metadata={
        "title": "AI 審核後標題", "original_title": "AI 審核後原標題", "actors": ["演員A", "演員B"],
        "tags": ["標籤1", "標籤2"], "maker": "片商A", "director": "導演A", "series": "系列A",
        "label": "廠牌A", "date": "2024-05-01", "duration": 120, "source": "javdb"}).json()

    assert (data["success"], data["source_used"]) == (True, "javdb")
    assert app.asked == []
    nfo = nfo_of(video)
    assert [nfo.findtext(t) for t in ("title", "originaltitle", "studio", "director", "label")] == [
        "[ABC-123]AI 審核後標題", "AI 審核後原標題", "片商A", "導演A", "廠牌A"]
    assert [a.findtext("name") for a in nfo.findall("actor")] == ["演員A", "演員B"]
    assert {"標籤1", "標籤2"} <= {t.text for t in nfo.findall("tag")}
    row = row_of(app, video)
    assert (row.title, row.original_title, row.actresses, row.maker, row.director, row.series, row.label,
            row.release_date, row.duration) == (
        "AI 審核後標題", "AI 審核後原標題", ["演員A", "演員B"], "片商A", "導演A", "系列A", "廠牌A", "2024-05-01", 120)
    assert {"標籤1", "標籤2"} <= set(row.tags)


def test_refresh_full_overwrites_wrong_actress_and_series(client, app):
    """進階重刮換掉錯的女優（ログイン）與系列（VIP動画），勾「保留目前標題」時片名不動。"""
    number = "051515-877"
    video = app.film(app.media / f"{number}.mp4", nfo=(
        f"<title>[{number}]舊保留標題</title><num>{number}</num><actor><name>ログイン</name></actor>"
        "<set><name>VIP動画</name></set>"))
    app.repo().upsert(Video(path=to_file_uri(str(video)), number=number, title="舊保留標題",
                            actresses=["ログイン"], series="VIP動画"))
    app.sources(d2pass=lambda n: models.Video(  # 無碼番號：問的是無碼來源
        number=n, title="新刮削標題", actresses=[models.Actress(name="波多野結衣")], series="新系列", source="d2pass"))

    data = overwrite(client, video, number, write_nfo=True, write_cover=True, readonly_action="rescrape",
                     preserve_title=True).json()

    assert data["success"] is True
    assert app.asked == [("d2pass", number)]
    nfo = nfo_of(video)
    assert nfo.findtext("title") == f"[{number}]舊保留標題"
    assert [a.findtext("name") for a in nfo.findall("actor")] == ["波多野結衣"]
    assert nfo.findtext("set/name") == "新系列"
    row = row_of(app, video)
    assert (row.title, row.actresses, row.series) == ("舊保留標題", ["波多野結衣"], "新系列")


def test_source_reserved_value_rejected_and_nothing_written(client, app):
    """metadata.source="db" 若放行：NFO 整份改寫、資料列卻不更新，畫面還說成功。所以要 400 且什麼都不寫。"""
    video = app.film(app.media / "ABC-123.mp4")

    response = overwrite(client, video, "ABC-123", metadata={"title": "T", "maker": "片商A", "source": "db"})

    assert response.status_code == 400
    assert "source" in response.json()["detail"]
    assert not video.with_suffix(".nfo").exists()
    assert row_of(app, video) is None
    assert app.asked == []


def test_number_mismatch_rejected_and_nfo_unchanged(client, app, monkeypatch):
    """庫裡這個檔是 SONE-205，請求給 SONE-206 → 400、NFO 一個位元組都不動。
    設了路徑對映也要擋得住（資料列的鍵不套對映）。"""
    monkeypatch.setattr("core.path_utils.CURRENT_ENV", "wsl")  # 路徑對映只在 WSL 生效
    app.write_config(gallery={"path_mappings": {str(app.media): "//nas/guard-probe"}})
    video = app.film(app.media / "SONE-206.mp4", nfo="<title>[SONE-205] 原始標題</title>")
    app.repo().upsert(Video(path=to_file_uri(str(video)), number="SONE-205"))
    nfo = video.with_suffix(".nfo")
    before = (nfo.read_bytes(), nfo.stat().st_mtime_ns)

    response = overwrite(client, video, "SONE-206", metadata={"title": "新標題"})

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert all(s in detail for s in ("SONE-206", "SONE-205", "allow_number_change=true"))
    assert (nfo.read_bytes(), nfo.stat().st_mtime_ns) == before


def test_fill_without_write_cover_downloads_missing_cover(client, app):
    """沒帶 metadata、沒帶 write_cover → 照舊補封面（只有帶 metadata 時才預設不換）。"""
    video = app.film(app.media / "SONE-205.mp4")
    app.repo().upsert(Video(path=to_file_uri(str(video)), number="SONE-205"))  # 掃描過、還沒有資料
    app.sources(javbus=lambda n: models.Video(
        number=n, title="片名", cover_url="https://x.test/c.jpg", source="javbus"))

    data = client.post("/api/enrich-single", json={
        "file_path": str(video), "number": "SONE-205", "mode": "fill_missing"}).json()

    assert data["cover_written"] is True
    assert color_of(video.with_suffix(".jpg")) == "blue"


@pytest.mark.parametrize("how", ["rescrape", "ingest"])
@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_rescrape_removes_owned_wishlist_entry_and_notifies(client, app, readonly, how):
    """書籤裡的片重刮或補資料成功 → 書籤移除，通知恰好一筆。"""
    video = app.film(app.folder("片庫", readonly=readonly) / "SONE-205.mp4")
    WishlistRepository().add("SONE-205", title="Owned")

    if how == "rescrape":
        response = overwrite(client, video, "SONE-205", readonly_action="rescrape", metadata={
            "number": "SONE-205", "title": "AI Title", "source": "javdb"})
    else:
        app.sources(javbus=lambda n: models.Video(number=n, title="片名", source="javbus"))
        response = overwrite(client, video, "SONE-205", readonly_action="ingest", mode="fill_missing", overwrite_existing=False)

    assert response.json()["success"] is True, response.text
    removed = [i for i in client.get("/api/notifications").json()["items"]
               if i["title_key"] == "notif.wishlist_auto_removed"]
    assert [(i["level"], i["task_type"]) for i in removed] == [("info", "wishlist_reconcile")]
    assert WishlistRepository().list_all() == []
