"""更新片庫：按下去之後，片庫、離線網頁、通知最後長什麼樣。

從 HTTP 端點進去，用真檔案、真資料庫、預設設定（`app_sandbox`），不換掉產品零件。
"""
import json
import os
import re
from contextlib import closing

import pytest
from _app_sandbox import color_of, jpeg

from core.config import mutate_config
from core.database import TagBlacklistRepository, get_connection
from core.path_utils import to_file_uri


class Screen:
    """使用者按的鈕和看到的畫面。"""

    def __init__(self, client, app_sandbox):
        self.client, self.app = client, app_sandbox

    def update(self):
        """按「更新片庫」，回最後一個事件（完成或錯誤）。"""
        *_, last, _ = self.client.get("/api/gallery/generate").text.split("\n\n")
        return json.loads(last.removeprefix("data: "))

    def cards(self):
        """影片牆拿到的卡片，{番號: 卡片}。"""
        videos = self.client.get("/api/showcase/videos").json()["videos"]
        return {v["number"] or v["title"]: v for v in videos}

    def page(self, folder=None):
        """離線網頁裡列的片，{番號: 欄位}。"""
        html = ((folder or self.app.root) / "gallery_output.html").read_text(encoding="utf-8")
        rows = re.findall(r"videos\[\d+\] = (\{.*\});$", html, re.M)
        films = [json.loads(re.sub(r'([{,] ?)(\w+):(?=["\d])', r'\1"\2":', row)) for row in rows]
        return {film["num"]: film for film in films}

    def bell(self):
        """通知中心最新一則。"""
        return self.client.get("/api/notifications").json()["items"][0]["title_key"]


@pytest.fixture
def screen(client, app_sandbox):
    return Screen(client, app_sandbox)


def test_update_keeps_cards_and_tags_it_could_not_check(screen, app_sandbox):
    """A 刪了一部、A 裡有子資料夾讀不到、B 沒掛上，按更新 → 只有刪掉的那部消失，其餘的卡片和手打標籤都在，後面的 C 照樣更新。"""
    a, b, c = app_sandbox.folder("a"), app_sandbox.folder("b"), app_sandbox.folder("c")
    gone = app_sandbox.film(a / "AAA-001.mp4")
    locked = app_sandbox.film(a / "locked/AAA-002.mp4")
    nas = app_sandbox.film(b / "BBB-001.mp4")
    screen.update()
    for video in (locked, nas):
        assert app_sandbox.repo().update_user_tags(to_file_uri(str(video)), ["珍藏"]), f"{video.name} 不在片庫裡"

    def tags():
        return {number: card["user_tags"] for number, card in screen.cards().items()}

    gone.unlink()
    screen.update()
    assert tags() == {"AAA-002": ["珍藏"], "BBB-001": ["珍藏"]}

    nas.rename(app_sandbox.media / "unmounted.mp4")  # B 的掛載點還在、裡面是空的
    app_sandbox.film(a / "AAA-003.mp4")
    for unreadable in (locked.parent, a):  # 先是一個子資料夾讀不到，再來整個 A 讀不到
        unreadable.chmod(0)
        try:
            screen.update()
        finally:
            unreadable.chmod(0o755)
        assert tags() == {"AAA-002": ["珍藏"], "AAA-003": [], "BBB-001": ["珍藏"]}

    b.rmdir()  # 整個資料夾不見
    app_sandbox.film(c / "CCC-001.mp4")
    screen.update()
    assert tags() == {"AAA-002": ["珍藏"], "AAA-003": [], "BBB-001": ["珍藏"], "CCC-001": []}


NFO = (
    "<title>{title}</title>{num}<release>2024-05-06</release><runtime>120</runtime><director>導演甲</director>"
    "<set><name>系列甲</name></set><label>廠牌甲</label><studio>片商甲</studio><plot>簡介</plot>"
    "<actor><name>女優甲</name></actor><actor><name>女優乙</name></actor><trailer>https://x.test/v?a=1&t=2</trailer>{tag}"
)


def test_update_follows_what_sits_next_to_the_video(screen, app_sandbox):
    """NFO 的每一欄都進卡片；之後改 NFO、加劇照、換影片檔，再更新一次就跟著變；沒變的不重掃，待補清單不列有 NFO 的和看不出番號的。"""
    a = app_sandbox.folder("a")
    video = app_sandbox.film(a / "ABC-123.mp4", NFO.format(title="舊片名", num="<num>ABC-123</num>", tag="<user_tag>別台打的</user_tag>"))
    app_sandbox.film(a / "sub/deep/DEF-456.mp4", NFO.format(title="沒寫番號", num="", tag=""))
    app_sandbox.film(a / "家庭錄影.mp4")  # 看不出番號，補不了，不該列進待補清單
    screen.update()
    card = screen.cards()["ABC-123"]
    wanted = {
        "title": "舊片名", "release_date": "2024-05-06", "duration": 120, "director": "導演甲", "series": "系列甲",
        "label": "廠牌甲", "maker": "片商甲", "actresses": "女優甲,女優乙", "user_tags": ["別台打的"], "has_plot": True,
    }
    assert {key: card[key] for key in wanted} == wanted
    assert screen.cards()["DEF-456"]["title"] == "沒寫番號"  # 兩層子資料夾、番號從檔名補

    assert screen.update()["stats"] == {"inserted": 0, "updated": 0, "deleted": 0}
    missing = screen.client.get("/api/gallery/missing-check").json()["data"]
    assert (missing["missing_nfo"], missing["missing_both"]) == (0, 0)

    stat = video.stat()
    app_sandbox.film(video, NFO.format(title="新片名", num="<num>ABC-123</num>", tag=""))
    os.utime(video.with_suffix(".nfo"), (stat.st_mtime + 60,) * 2)
    os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    screen.update()
    assert screen.cards()["ABC-123"]["title"] == "新片名"

    video.write_bytes(b"v" * 5000)  # 同一個時間、不同大小
    os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    screen.update()
    assert screen.cards()["ABC-123"]["size"] == 5000

    stills = a / "extrafanart"
    stills.mkdir()
    (stills / "fanart1.jpg").write_bytes(b"i")
    screen.update()
    assert len(screen.cards()["ABC-123"]["sample_images"]) == 1


@pytest.mark.parametrize("title_format", ["[{num}]{title}", "{title} ({num})"], ids=["預設格式", "自訂格式"])
def test_title_edited_in_lightbox_survives_update(screen, app_sandbox, title_format):
    """NFO 片名照設定的格式帶番號 → 卡片只顯示片名；燈箱翻成中文、存進 NFO → 更新片庫後還是中文，原文片名也在。"""
    app_sandbox.write_config(scraper={"nfo_title_format": title_format})
    nfo = f"<title>{title_format.format(num='ABC-123', title='日本語')}</title><num>ABC-123</num>"
    video = app_sandbox.film(app_sandbox.folder("a") / "ABC-123.mp4", nfo)
    screen.update()
    assert screen.cards()["ABC-123"]["title"] == "日本語"
    body = {"file_path": to_file_uri(str(video)), "title": "中文片名"}
    assert screen.client.post("/api/showcase/video/title", json=body).json()["success"]
    app_sandbox.film(video, size=20)  # 影片檔變了，逼它重讀
    screen.update()
    card = screen.cards()["ABC-123"]
    assert (card["title"], card["original_title"], card["size"]) == ("中文片名", "日本語", 20)


def test_renamed_still_leaves_no_broken_picture(screen, app_sandbox):
    """劇照換了檔名（張數沒變）→ 更新後燈箱不留一張破圖。"""
    a = app_sandbox.folder("a")
    app_sandbox.film(a / "ABC-123.mp4")
    (a / "extrafanart").mkdir()
    (a / "extrafanart" / "old.jpg").write_bytes(b"i")
    screen.update()
    (a / "extrafanart" / "old.jpg").rename(a / "extrafanart" / "new.jpg")
    screen.update()
    assert "old.jpg" not in str(screen.cards()["ABC-123"]["sample_images"])


def test_update_takes_only_real_videos(screen, app_sandbox):
    """設了最小 1 MB → 小檔、mac 的 ._ 檔不變成卡片，剛好 1 MB 的收；不認得的格式講略過幾個。"""
    app_sandbox.write_config(gallery={"min_size_mb": 1})
    mutate_config(lambda config: config["scraper"]["video_extensions"].remove(".wmv"))
    a, mb = app_sandbox.folder("a"), 1024 * 1024
    app_sandbox.film(a / "AAA-001.mp4", size=mb)
    app_sandbox.film(a / "AAA-002.mp4", size=mb - 1)
    app_sandbox.film(a / "._AAA-003.mp4", size=mb)
    app_sandbox.film(a / "AAA-004.wmv", size=mb)
    done = screen.update()
    assert set(screen.cards()) == {"AAA-001"}
    assert done["unlisted_extensions"] == {".wmv": 1}


def test_offline_page_shows_the_configured_library(screen, app_sandbox, tmp_path):
    """離線網頁寫到設定的輸出夾：女優全列、黑名單標籤不列、雙引號片名不弄壞網頁、照設定由舊到新；拿掉的資料夾不列、不算部數。"""
    app_sandbox.write_config(gallery={"output_dir": str(tmp_path / "web"), "default_order": "ascending"})
    a, b = app_sandbox.folder("a"), app_sandbox.folder("b")
    app_sandbox.film(a / "AAA-001.mp4", '<title>他說"好"</title><num>AAA-001</num><actor><name>甲</name></actor><actor><name>乙</name></actor><tag>單體作品</tag><tag>高畫質</tag>')
    app_sandbox.film(b / "BBB-001.mp4")
    assert screen.update()["video_count"] == 2
    assert set(screen.page(tmp_path / "web")) == {"AAA-001", "BBB-001"}

    TagBlacklistRepository().add("高畫質")
    mutate_config(lambda config: config["gallery"]["directories"].pop())
    assert screen.update()["video_count"] == 1
    films = screen.page(tmp_path / "web")
    assert set(films) == {"AAA-001"}
    film = films["AAA-001"]
    assert (film["title"], film["actor"], film["genre"]) == ('他說"好"', "甲,乙", "單體作品")
    # [lint-guard: pytest-justified] 驗的是產出的離線網頁，不是原始碼
    assert "user_order = 0;" in (tmp_path / "web" / "gallery_output.html").read_text(encoding="utf-8")


def test_bell_tells_when_part_of_the_update_failed(screen, app_sandbox):
    """有資料夾寫不進片庫、唯讀來源寫不出資料或連不上 → 通知說「部分失敗」，不說掃描完成。"""
    a = app_sandbox.folder("a")
    app_sandbox.film(a / "AAA-001.mp4")
    screen.update()
    assert screen.bell() == "notif.scanner_done"

    with closing(get_connection()) as conn:  # 這一部寫不進資料庫
        conn.execute(
            "CREATE TRIGGER broken BEFORE INSERT ON videos WHEN NEW.number = 'AAA-002' BEGIN SELECT RAISE(ABORT, 'disk'); END"
        )
    app_sandbox.film(a / "AAA-002.mp4")
    screen.update()
    assert screen.bell() == "notif.scanner_done_with_errors"
    (a / "AAA-002.mp4").unlink()

    nas = app_sandbox.folder("nas", readonly=True)
    app_sandbox.film(nas / "BBB-001.mp4", "<title>片</title><num>BBB-001</num>")
    (app_sandbox.root / "lib").write_text("佔住輸出夾的位置", encoding="utf-8")
    screen.update()
    assert screen.bell() == "notif.scanner_done_with_errors"

    nas.rename(app_sandbox.media / "offline")
    screen.update()
    assert screen.bell() == "notif.scanner_done_with_errors"


def test_update_that_cannot_run_keeps_the_offline_page(screen, app_sandbox):
    """一個資料夾都沒設 → 說錯誤、離線網頁不被蓋成空的；資料庫壞掉 → 通知「掃描中斷」。"""
    app_sandbox.film(app_sandbox.folder("a") / "AAA-001.mp4")
    screen.update()
    app_sandbox.write_config(gallery={"directories": []})
    assert screen.update()["type"] == "error"
    assert set(screen.page()) == {"AAA-001"}

    app_sandbox.folder("b")
    for path in app_sandbox.root.glob("openaver.db*"):
        path.write_bytes(b"broken" * 1000)
    assert screen.update()["type"] == "error"
    assert screen.bell() == "notif.scanner_failed"
    assert set(screen.page()) == {"AAA-001"}


def test_thumbnail_and_star_follow_the_film(screen, app_sandbox):
    """換封面、換成同名的另一部、清除快取重掃 → 影片牆每次都是新的縮圖；精選星清了快取也還在。"""
    a = app_sandbox.folder("a")
    cover = a / "AAA-001.jpg"

    def thumb_after(color):
        cover.write_bytes(jpeg(color))
        screen.update()
        return color_of(screen.client.get(screen.cards()["AAA-001"]["cover_url"]).content)

    video = app_sandbox.film(a / "AAA-001.mp4")
    app_sandbox.film(a / "ZZZ-999.mp4")
    assert thumb_after("red") == "red"
    assert app_sandbox.repo().set_user_rating(to_file_uri(str(video)), 3)
    assert thumb_after("blue") == "blue"

    video.unlink()
    screen.update()
    app_sandbox.film(a / "AAA-001.mp4", size=20)
    assert thumb_after("red") == "red"

    assert screen.client.delete("/api/gallery/cache").json()["deleted"] == 2
    assert screen.cards() == {}
    assert thumb_after("blue") == "blue"
    assert screen.cards()["AAA-001"]["user_rating"] == 3
