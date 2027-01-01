"""重新刮削、補資料、下載劇照時，使用者自己做的東西要留著（一般資料夾與唯讀來源）。

每一條都從畫面會打的端點進去，最後看檔案、NFO 和資料庫讀回來的值。
站方資料只是佔位：斷言看的都是「我們有沒有蓋掉使用者的東西」，不是抓回來的內容對不對。
"""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx
import pytest
from _app_sandbox import color_of, jpeg

from core.ai_services import post_ingest
from core.database import Video, WishlistRepository
from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.scrapers import models

NFO = ("<title>舊片名</title><originaltitle>旧い題名</originaltitle><num>SONE-205</num><studio>舊片商</studio>"
       "<plot>我寫的簡介</plot><rating>8.4</rating><website>https://x.test/old</website>")
CARD = {"title": "網站片名", "actors": ["網站女優"], "maker": "S1", "director": "網站導演", "series": "網站系列",
        "label": "網站廠牌", "tags": ["網站類"], "date": "2024-01-02", "cover": "https://x.test/blue.jpg",
        "sample_images": [f"https://x.test/blue{i}.jpg" for i in (1, 2, 3)]}


class Library:
    """一個片庫資料夾，加上燈箱、影片牆、片庫管理頁會按的鈕。"""

    def __init__(self, client, app):
        self.client, self.app, self.repo = client, app, app.repo()
        self.root, self.readonly = app.folder("片庫"), False
        app.images(lambda _url: jpeg("blue"))  # 網站上的圖都是藍的
        self.site(None)

    def config(self, readonly=False, **sections):
        """這個資料夾是不是唯讀來源，以及其他設定。"""
        self.readonly = readonly
        directories = [{"path": str(self.root), "readonly": readonly}]
        self.app.write_config(gallery={"directories": directories}, **sections)

    def site(self, card):
        """之後去網站查任何番號都拿到這張卡（None＝查不到）。"""
        def answer(number):
            named = {{"actors": "actresses", "cover": "cover_url"}.get(key, key): value for key, value in card.items()}
            named["actresses"] = [models.Actress(name=name) for name in card.get("actors", [])]
            return models.Video(number=number, source="javbus", **named)
        self.app.sources(javbus=card and answer)

    def add(self, name, *, nfo=None, cover=None, **row):
        """放一個影片檔（可附 NFO、封面）並入庫；回傳畫面會送的路徑。"""
        video = self.app.film(self.root / name, nfo, cover and jpeg(cover), size=4096)
        if cover and not self.readonly:  # 唯讀來源的卡片要等產出才有封面
            row.setdefault("cover_path", to_file_uri(str(video.with_suffix(".jpg"))))
        uri = to_file_uri(str(video))
        self.repo.upsert(Video(path=uri, **{"number": video.stem, "title": video.stem, "size_bytes": 4096,
                                            "mtime": video.stat().st_mtime, **row}))
        return uri

    def post(self, url, **body):
        resp = self.client.post(url, json=body)
        assert resp.status_code == 200, resp.text
        return resp.json()

    def rescrape(self, uri, card):
        """燈箱「重新刮削」按確認；card＝使用者在預覽看到的那一版。"""
        self.site(card)
        return self.post("/api/enrich-single", file_path=uri, number="SONE-205", mode="refresh_full",
                         overwrite_existing=True, write_nfo=True, write_cover=True, readonly_action="rescrape")

    def ai_rescrape(self, uri, **card):
        """AI 助理拿手上的資料覆蓋這部片；沒說要換封面＝不換。"""
        return self.post("/api/enrich-single", file_path=uri, number="SONE-205", mode="refresh_full",
                         overwrite_existing=True, metadata={"number": "SONE-205", "source": "javbus", **card})

    def enrich(self, uri):
        """放大鏡「補資料」。"""
        return self.post("/api/enrich-single", file_path=uri, number="SONE-205", mode="fill_missing",
                         overwrite_existing=False, write_nfo=True, write_cover=True, readonly_action="ingest")

    def batch(self, uri, category):
        """片庫管理頁「一鍵補完」；回 (那部的結果, 總結)。"""
        resp = self.client.post("/api/batch-enrich", json={"mode": "fill_missing", "items": [
            {"file_path": uri, "number": "SONE-205", "category": category}]})
        events = [json.loads(x[6:]) for x in resp.text.splitlines() if x.startswith("data: ")]
        return next(e for e in events if e["type"] == "result-item"), events[-1]["summary"]

    def missing(self):
        """片庫管理頁的待補清單。"""
        return [i["file_path"] for i in self.client.get("/api/gallery/missing-check").json()["data"]["items"]]

    def wall_color(self, uri):
        """影片牆上那張縮圖是哪個顏色。"""
        resp = self.client.get("/api/gallery/thumb", params={"path": uri})
        assert resp.status_code == 200, resp.text
        return color_of(resp.content)

    def row(self, uri):
        return self.repo.get_by_path(uri)

    def nfo_path(self, uri):
        """這部片的 NFO（唯讀來源是輸出夾那份）。"""
        row = self.row(uri)
        if row.output_dir:
            path, = self.fs(row.output_dir).glob("*.nfo")
            return path
        return self.fs(uri).with_suffix(".nfo")

    def nfo(self, uri):
        return ET.parse(self.nfo_path(uri)).getroot()

    @staticmethod
    def fs(uri):
        return Path(uri_to_local_fs_path(uri, {}))


@pytest.fixture
def lib(client, app_sandbox):
    return Library(client, app_sandbox)


def texts(root, tag):
    return [e.text for e in root.findall(tag)]


def _crop(lib, uri):
    lib.post("/api/showcase/video/save-focal", path=uri, focal="0.2,0.3", expected_cover_path=lib.row(uri).cover_path)


def _film(lib, readonly):
    """一部已經整理好、使用者動過手腳的片：貼標籤、拖裁切、點銀星。"""
    lib.config(readonly=readonly)
    uri = lib.add("SONE-205.mp4", nfo=NFO, cover="red", title="舊片名", original_title="旧い題名", maker="舊片商",
                  actresses=["甲"], sample_images=["file:///s1.jpg"], tags=["舊類"])
    if readonly:
        assert lib.enrich(uri)["nfo_written"]
    lib.post("/api/user-tags", file_path=uri, add=["珍藏"])
    lib.post("/api/user-rating", file_path=uri, tier="silver")
    _crop(lib, uri)
    return uri


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_ai_rescrape_changes_only_what_it_was_given(lib, readonly):
    """叫 AI 換片名女優、沒說要換封面 → 標籤、裁切、星、簡介、原名、劇照、封面原檔都在。"""
    uri = _film(lib, readonly)
    before = lib.row(uri)

    assert lib.ai_rescrape(uri, title="新片名", actors=["乙"], tags=["新類"], _rating=4.5, cover=CARD["cover"])["success"]

    row, nfo = lib.row(uri), lib.nfo(uri)
    assert (row.title, row.actresses, row.sample_images) == ("新片名", ["乙"], ["file:///s1.jpg"])
    assert texts(nfo, "user_tag") == row.user_tags == ["珍藏"]
    assert (row.auto_focal, row.crop_mode, row.user_rating) == ("0.2000,0.3000", "manual", 2)
    assert [nfo.findtext(t) for t in ("plot", "rating", "website", "originaltitle")] == [
        "我寫的簡介", "9.0", "https://x.test/old", "旧い題名"]
    for kept in ("original_title", "size_bytes", "mtime", "cover_path", "created_at"):
        assert getattr(row, kept) == getattr(before, kept), kept
    assert color_of(lib.fs(row.cover_path)) == "red"


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_rescrape_with_new_cover_refreshes_the_wall(lib, readonly):
    """重新刮削換了封面 → 牆上的圖跟著換、舊裁切位置作廢；手打標籤還在；書籤裡的同一部移除。"""
    uri = _film(lib, readonly)
    WishlistRepository().add("SONE-205")
    assert lib.wall_color(uri) == "red"

    assert lib.rescrape(uri, {"title": "新片名", "cover": CARD["cover"]})["cover_written"]

    row = lib.row(uri)
    assert color_of(lib.fs(row.cover_path)) == lib.wall_color(uri) == "blue"
    assert (row.auto_focal, row.crop_mode) == ("", "auto")
    assert row.user_tags == texts(lib.nfo(uri), "user_tag") == ["珍藏"]
    assert WishlistRepository().list_all() == []


def test_jellyfin_poster_kept_by_fill_and_replaced_by_rescrape(lib):
    """Jellyfin 模式：補資料不動使用者自己換的海報；重新刮削換封面時，海報和背景圖一起換。"""
    lib.config(scraper={"external_manager": "jellyfin"})
    uri = lib.add("SONE-205.mp4", cover="red", nfo="<title>x</title><num>SONE-205</num>")
    poster, fanart = (lib.fs(uri).with_name(f"SONE-205-{kind}.jpg") for kind in ("poster", "fanart"))
    poster.write_bytes(jpeg("green", (379, 538)))
    lib.site(CARD)

    assert lib.enrich(uri)["success"]
    assert (color_of(poster), color_of(fanart)) == ("green", "red")

    assert lib.rescrape(uri, CARD)["cover_written"]
    assert (color_of(poster), color_of(fanart)) == ("blue", "blue")


def test_fill_writes_only_what_is_missing(lib):
    """放大鏡補資料 → 手改的片名、女優、片商不動，NFO 和封面原檔一字不動，只把空的欄位補上。"""
    nfo = "<title>我改的片名</title><num>SONE-205</num><user_tag>珍藏</user_tag>"
    uri = lib.add("SONE-205.mp4", nfo=nfo, cover="red", title="我改的片名", actresses=["甲"], maker="我改的片商")
    lib.site(CARD)

    assert lib.enrich(uri)["success"]

    row = lib.row(uri)
    assert (row.title, row.actresses, row.maker) == ("我改的片名", ["甲"], "我改的片商")
    assert (row.director, row.series, row.label, row.release_date) == ("網站導演", "網站系列", "網站廠牌", "2024-01-02")
    assert "網站類" in row.tags
    assert lib.fs(uri).with_suffix(".nfo").read_text(encoding="utf-8") == f"<movie>{nfo}</movie>"
    assert color_of(lib.fs(uri).with_suffix(".jpg")) == "red"


def test_fill_writes_missing_nfo_from_the_library(lib):
    """資料齊全、只缺 NFO 的片按放大鏡 → 用片庫現有資料寫出 NFO（含手打標籤），待補清單不再列它。"""
    uri = lib.add("SONE-205.mp4", cover="red", title="片名", actresses=["甲"], maker="S1", director="導演", series="系列",
                  label="廠牌", tags=["類"], release_date="2024-01-02", user_tags=["珍藏"])
    assert lib.missing() == [uri]

    assert lib.enrich(uri)["nfo_written"]

    assert texts(lib.nfo(uri), "user_tag") == ["珍藏"]
    assert lib.missing() == []


def test_batch_fill_of_film_without_nfo_keeps_cover_file(lib):
    """一鍵補完「有封面、沒 NFO」的片 → 產生 NFO（含手打標籤、檔名裡的中文片名），封面原檔和裁切不動。"""
    uri = lib.add("SONE-205 我的中文片名.mp4", number="SONE-205", cover="red", user_tags=["珍藏"])
    _crop(lib, uri)
    lib.site(CARD)

    result, summary = lib.batch(uri, category="nfo")

    assert summary == {"total": 1, "success": 1, "failed": 0} and result["nfo_written"]
    row, nfo = lib.row(uri), lib.nfo(uri)
    assert (row.title, nfo.findtext("title")) == ("我的中文片名", "[SONE-205]我的中文片名")
    assert texts(nfo, "user_tag") == row.user_tags == ["珍藏"]
    assert color_of(lib.fs(uri).with_suffix(".jpg")) == "red"
    assert row.crop_mode == "manual"


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_batch_fill_of_lost_cover_leaves_nfo_alone(lib, readonly):
    """封面檔不見了，一鍵補完 → 補回封面、牆上的圖換新；NFO 一字不動，片名和標籤照舊。"""
    uri = _film(lib, readonly)
    assert lib.wall_color(uri) == "red"
    lib.fs(lib.row(uri).cover_path).unlink()
    if readonly:  # 來源旁邊也沒有現成的圖和 NFO 可用
        for suffix in (".jpg", ".nfo"):
            lib.fs(uri).with_suffix(suffix).unlink()
    before = lib.nfo_path(uri).read_bytes()
    lib.site(CARD)

    result, summary = lib.batch(uri, category="cover")

    assert summary["success"] == 1 and result["cover_written"]
    assert lib.wall_color(uri) == "blue"
    assert lib.nfo_path(uri).read_bytes() == before
    assert (lib.row(uri).title, lib.row(uri).user_tags) == ("舊片名", ["珍藏"])


@pytest.fixture
def wait_for_ai(monkeypatch):
    """背景翻譯跑在常駐執行緒：給這支測試一組自己的，用完收掉（同 test_post_ingest_routes.py）。"""
    lanes = {}
    monkeypatch.setattr(post_ingest, "_LANES", lanes)
    yield lambda: [lane.queue.join() for lane in list(lanes.values())]
    for lane in lanes.values():
        lane.queue.put(None)
        lane.thread.join(5)


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_batch_fill_of_new_film_gets_translated(lib, readonly, monkeypatch, wait_for_ai):
    """開了自動翻譯，一鍵補完第一次拿到資料的片 → 片名翻成中文，日文原名留在 NFO。"""
    async def ollama(_transport, _request):
        return httpx.Response(200, json={"message": {"content": "機器翻的片名"}})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", ollama)
    lib.config(readonly=readonly, translate={"enabled": True})
    uri = lib.add("SONE-205.mp4")
    lib.site({"title": "これはテスト"})

    assert lib.batch(uri, category="both")[0]["nfo_written"]
    wait_for_ai()

    nfo = lib.nfo(uri)
    assert (lib.row(uri).title, nfo.findtext("title")) == ("機器翻的片名", "[SONE-205]機器翻的片名")
    assert nfo.findtext("originaltitle") == "これはテスト"


def _stills(lib, uri):
    return [f"{lib.fs(u).name}:{color_of(lib.fs(u))}" for u in lib.row(uri).sample_images]


def test_download_stills_fills_gaps_for_every_version(lib):
    """下載劇照 → 自己放的那張不被蓋、下載失敗的那張略過、其餘照下，同一部片兩個版本都看得到。"""
    first, second = lib.add("SONE-205.mp4"), lib.add("SONE-205-4K.mp4", number="SONE-205")
    mine = lib.root / "extrafanart" / "fanart1.jpg"
    mine.parent.mkdir()
    mine.write_bytes(jpeg("red"))
    lib.site(CARD)
    lib.app.images(lambda url: None if "blue2" in url else jpeg("blue"))

    res = lib.post("/api/scraper/fetch-samples", file_path=first, number="SONE-205")

    assert res["extrafanart_written"] == 1
    assert _stills(lib, first) == _stills(lib, second) == ["fanart1.jpg:red", "fanart3.jpg:blue"]
