"""燈箱的「補資料」「重新刮削」「下載劇照」（POST /api/enrich-single、/api/scraper/fetch-samples）：
設定有沒有照做、唯讀來源寫到哪裡、什麼時候拒絕。

看 NFO、磁碟上的圖、資料庫的列、排了哪些背景工作與回應。搭法沿用 test_library_user_data.py 的 Library。
"""
import os
import sqlite3

import pytest
from _app_sandbox import color_of, jpeg
from test_library_user_data import CARD, Library, _film

from core.database import Video, VideoRepository
from core.path_utils import to_file_uri
from core.scrapers import models

# EnrichResult 的完整形狀：前端靠這些欄位決定徽章與飛入動畫，唯讀與一般來源要一樣
RESULT_KEYS = {"success", "nfo_written", "cover_written", "extrafanart_written", "fields_filled",
               "source_used", "error", "reason"}
NUM = "<num>SONE-205</num>"
NO_COVER = {**CARD, "cover": "", "sample_images": []}


@pytest.fixture
def lib(client, app_sandbox):
    return Library(client, app_sandbox)


def files(folder):
    """資料夾裡每個檔的內容與改動時間。"""
    return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file()}


def enrich(lib, uri, **body):
    return lib.post("/api/enrich-single", **{"file_path": uri, "number": "SONE-205", **body})


def refresh(lib, uri, **body):
    """重新刮削（覆蓋）。"""
    return enrich(lib, uri, mode="refresh_full", overwrite_existing=True, **body)


def out_dir(lib, uri):
    return lib.fs(lib.row(uri).output_dir)


def test_rescrape_follows_settings_and_chosen_source(lib):
    """設定了 NFO 標題格式與 Jellyfin 模式、在燈箱指定來源重刮 → 只問那一站、NFO 標題照格式、
    海報與背景圖都產出；那一站沒給日文原名 → 原本的留著。"""
    lib.config(scraper={"external_manager": "jellyfin", "nfo_title_format": "{num} - {title}"})
    uri = lib.add("SONE-205.mp4", nfo=f"<title>舊</title><originaltitle>旧い題名</originaltitle>{NUM}",
                  original_title="旧い題名")
    lib.app.sources(**{
        name: lambda number, name=name: models.Video(number=number, source=name, title=f"{name} 片名",
                                                     cover_url=CARD["cover"])
        for name in ("javbus", "jav321")})

    assert refresh(lib, uri, source="jav321")["success"]

    assert lib.app.asked == [("jav321", "SONE-205")]
    assert lib.nfo(uri).findtext("title") == "SONE-205 - jav321 片名"
    assert (lib.row(uri).original_title, lib.nfo(uri).findtext("originaltitle")) == ("旧い題名", "旧い題名")
    for kind in ("poster", "fanart"):
        assert color_of(lib.fs(uri).with_name(f"SONE-205-{kind}.jpg")) == "blue"


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_unexpected_error_is_reported_without_internals(lib, monkeypatch, readonly):
    """資料庫突然出錯 → 畫面只說處理失敗，不把內部錯誤訊息送出去。"""
    lib.config(readonly=readonly)
    uri = lib.add("SONE-205.mp4")
    lib.site(CARD)

    def broken(*_args):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(VideoRepository, "get_by_path", broken)

    data = enrich(lib, uri)

    assert data["success"] is False and data["error"]
    assert "kaboom" not in str(data)
    if readonly:
        assert set(data) >= RESULT_KEYS


def test_readonly_without_output_folder_writes_nothing(lib):
    """唯讀來源＋Jellyfin 模式沒設媒體庫輸出路徑 → 說出原因，不上網、不寫任何檔。"""
    lib.config(readonly=True, scraper={"external_manager": "jellyfin"})
    uri = lib.add("SONE-205.mp4")
    lib.site(CARD)
    before = files(lib.root.parent)

    data = enrich(lib, uri)

    assert data["success"] is False and "輸出路徑" in data["error"]
    assert lib.app.asked == []
    assert files(lib.root.parent) == before
    assert not lib.row(uri).output_dir


def test_readonly_film_nobody_knows_is_remembered(lib):
    """還沒入庫的唯讀片查不到 → 說查不到，並記下「試過了」（下次不再一直重查）。"""
    lib.config(readonly=True)
    uri = to_file_uri(str(lib.app.film(lib.root / "我的片.mp4")))

    data = enrich(lib, uri)

    assert (data["success"], data["reason"]) == (False, "not_found")
    assert set(data) >= RESULT_KEYS
    row = lib.row(uri)
    assert (row.number, row.title) == ("SONE-205", "我的片")
    assert row.scrape_attempted_at > 0


def test_readonly_failure_after_new_cover_refreshes_wall_and_keeps_crop(lib, monkeypatch):
    """唯讀片重刮，新封面存好之後才出錯 → 畫面說失敗；牆上不能還是舊圖，拖好的裁切位置不被重置。"""
    uri = _film(lib, True)
    assert lib.wall_color(uri) == "red"
    real = VideoRepository.get_by_path

    def fails_once_cover_is_new(repo, path):
        row = real(repo, path)
        if row and row.cover_path and color_of(lib.fs(row.cover_path)) == "blue":
            raise RuntimeError("boom")
        return row

    with monkeypatch.context() as m:
        m.setattr(VideoRepository, "get_by_path", fails_once_cover_is_new)
        data = lib.rescrape(uri, {"title": "新片名", "cover": CARD["cover"]})

    assert data["success"] is False and set(data) >= RESULT_KEYS and "boom" not in str(data)
    assert lib.wall_color(uri) == "blue"
    assert (lib.row(uri).auto_focal, lib.row(uri).crop_mode) == ("0.2000,0.3000", "manual")


def test_readonly_rescrape_with_new_cover_queues_autofocus(lib):
    """無碼片（FC2）的唯讀來源重刮換了封面 → 重新排自動對焦。"""
    lib.config(readonly=True)
    number = "FC2-PPV-1234567"
    uri = lib.add(number + ".mp4")
    lib.app.sources(fc2=lambda n: models.Video(number=n, source="fc2", title="片", cover_url=CARD["cover"]))
    assert enrich(lib, uri, number=number)["cover_written"]
    lib.app.jobs.clear()
    lib.app.images(lambda _url: jpeg("green"))

    data = refresh(lib, uri, number=number, readonly_action="rescrape")

    assert data["cover_written"] and set(data) >= RESULT_KEYS
    assert ("focal", uri) in lib.app.jobs


@pytest.mark.parametrize("manager, have, made", [
    ("jellyfin", ("-fanart", "-poster"), None),
    ("off", ("",), None),
    ("jellyfin", ("-fanart",), "-poster"),
    ("jellyfin", (), "-fanart"),
    ("off", (), ""),
], ids=["jellyfin齊全", "一般齊全", "缺海報", "jellyfin沒封面", "一般沒封面"])
def test_refresh_without_overwrite_needs_something_to_write(lib, manager, have, made):
    """「重抓但不覆蓋」：NFO 和圖都齊了就整個拒絕（不然只改到片庫、和磁碟對不起來）；缺哪張圖就放行並補上。"""
    lib.config(scraper={"external_manager": manager})
    uri = lib.add("SONE-205.mp4", nfo=f"<title>舊片名</title>{NUM}", title="舊片名")
    for tail in have:
        lib.fs(uri).with_name(f"SONE-205{tail}.jpg").write_bytes(jpeg("red"))
    lib.site(CARD)
    before = files(lib.root)

    resp = lib.client.post("/api/enrich-single", json={
        "file_path": uri, "number": "SONE-205", "mode": "refresh_full", "overwrite_existing": False})

    if made is None:
        assert resp.status_code == 400, resp.text
        assert (lib.app.asked, files(lib.root), lib.row(uri).title) == ([], before, "舊片名")
    else:
        assert resp.status_code == 200 and resp.json()["success"], resp.text
        assert color_of(lib.fs(uri).with_name(f"SONE-205{made}.jpg")) in ("red", "blue")
        assert before.items() <= files(lib.root).items()


def mapped_library(lib, monkeypatch, readonly):
    """WSL 上片庫資料夾有路徑對映：資料庫裡存的是對映後的網路路徑。"""
    monkeypatch.setattr("core.path_utils.CURRENT_ENV", "wsl")
    mappings = {str(lib.root): "//NAS/share"}
    lib.app.write_config(gallery={"directories": [{"path": str(lib.root), "readonly": readonly}],
                                  "path_mappings": mappings})

    def add(number):
        video = lib.app.film(lib.root / f"{number}.mp4")
        uri = to_file_uri(str(video), mappings)
        assert uri.endswith(f"//NAS/share/{number}.mp4")  # 對映真的有套上
        lib.repo.upsert(Video(path=uri, number=number, title=number, size_bytes=10, mtime=video.stat().st_mtime))
        return uri
    return add


def test_mapped_folder_with_other_films_gets_no_stills(lib, monkeypatch):
    """有路徑對映的資料夾裡放了兩部片 → 下載劇照一樣擋下來（不會認不出鄰居就照下）。"""
    add = mapped_library(lib, monkeypatch, readonly=False)
    add("SONE-205"), add("SONE-206")
    lib.site(CARD)

    data = lib.post("/api/scraper/fetch-samples", file_path=to_file_uri(str(lib.root / "SONE-205.mp4")),
                    number="SONE-205")

    assert (data["success"], data["error"], data["count"]) == (False, "multi_video_folder", 2)
    assert not (lib.root / "extrafanart").exists()


def test_mapped_readonly_film_keeps_one_card(lib, monkeypatch):
    """有路徑對映的唯讀片按放大鏡 → 寫回原本那張卡，不會多出第二張。"""
    uri = mapped_library(lib, monkeypatch, readonly=True)("SONE-205")
    lib.site(CARD)

    assert enrich(lib, uri)["cover_written"]

    assert [(row.path, row.title) for row in lib.repo.get_all()] == [(uri, "網站片名")]


def test_magnifier_on_readonly_film_uses_its_own_files_first(lib):
    """唯讀片旁邊有 NFO 和封面 → 按放大鏡不上網，直接複製到媒體庫；來源資料夾一個位元組都不動。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo=f"<title>[SONE-205]我的片名</title>{NUM}", cover="red")
    lib.site(CARD)
    before = files(lib.root)

    assert enrich(lib, uri, readonly_action="ingest")["success"]

    assert (lib.app.asked, lib.app.fetched) == ([], [])
    assert files(lib.root) == before
    assert lib.row(uri).title == "我的片名"
    assert color_of(lib.fs(lib.row(uri).cover_path)) == "red"


def test_readonly_title_change_keeps_nfo_name(lib):
    """檔名格式含片名、重刮換了片名 → 同一份 NFO 改內容，不會另外生一份。"""
    lib.config(readonly=True, scraper={"filename_format": "{num} {title}"})
    uri = lib.add("SONE-205.mp4")
    lib.site({"title": "First Title"})
    assert enrich(lib, uri)["nfo_written"]
    nfo = lib.nfo_path(uri)
    assert "First Title" in nfo.name

    lib.site({"title": "Second Title"})
    assert refresh(lib, uri)["nfo_written"]

    assert lib.nfo_path(uri) == nfo  # nfo_path 同時驗輸出夾只有一份 NFO
    assert "Second Title" in nfo.read_text(encoding="utf-8")
    assert lib.row(uri).nfo_mtime > 0


def test_readonly_stills_survive_later_rescrape(lib):
    """唯讀片再按放大鏡不換掉已有封面；下載劇照只加劇照；之後重刮（新版本沒有封面、沒有劇照）→ 劇照和封面都還在。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4")
    lib.site(CARD)
    assert enrich(lib, uri)["cover_written"]
    lib.app.images(lambda _url: jpeg("green"))  # 網站換圖了
    assert not enrich(lib, uri)["cover_written"]
    assert color_of(lib.fs(lib.row(uri).cover_path)) == "blue"
    produced = files(out_dir(lib, uri))
    cover = lib.row(uri).cover_path

    data = lib.post("/api/scraper/fetch-samples", file_path=uri, number="SONE-205")

    assert data["extrafanart_written"] == 3
    assert produced.items() <= files(out_dir(lib, uri)).items()
    stills = lib.row(uri).sample_images
    assert len(stills) == 3

    lib.site({**NO_COVER, "title": "重刮片名"})
    assert refresh(lib, uri, readonly_action="rescrape")["success"]

    row = lib.row(uri)
    assert (row.title, row.cover_path, row.sample_images) == ("重刮片名", cover, stills)
    assert all(lib.fs(u).is_file() for u in (cover, *stills))


def test_readonly_refuses_to_skip_nfo(lib):
    """唯讀媒體庫的片一定有 NFO：要求「不寫 NFO」整個拒絕，檔案和片庫都不動。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4")
    lib.site(CARD)
    assert enrich(lib, uri)["nfo_written"]
    before, row = files(out_dir(lib, uri)), lib.row(uri)
    lib.site({"title": "不該寫進去"})

    data = refresh(lib, uri, write_nfo=False)

    assert set(data) >= RESULT_KEYS and data["error"]
    assert (data["success"], data["nfo_written"], data["cover_written"], data["reason"]) == (False, False, False, "error")
    assert files(out_dir(lib, uri)) == before
    assert lib.row(uri) == row


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_keep_current_title(lib, readonly):
    """重刮勾「保留目前標題」→ 片名不變、番號前綴只有一層，其他欄位換新；之後更新片庫也不會疊兩層。"""
    lib.config(readonly=readonly)
    uri = lib.add("SONE-205.mp4", nfo=f"<title>[SONE-205]中文片名</title>{NUM}", title="[SONE-205]中文片名",
                  maker="舊片商")
    if readonly:
        assert enrich(lib, uri)["nfo_written"]
    lib.site({**NO_COVER, "title": "日文片名"})

    assert refresh(lib, uri, preserve_title=True, readonly_action="rescrape")["success"]

    assert lib.nfo(uri).findtext("title") == "[SONE-205]中文片名"
    assert (lib.row(uri).title.count("SONE-205") <= 1, lib.row(uri).maker) == (True, "S1")
    assert lib.row(uri).title.endswith("中文片名")
    if not readonly:
        nfo = lib.nfo_path(uri)
        os.utime(nfo, (nfo.stat().st_atime, nfo.stat().st_mtime + 5))  # 讓更新片庫重讀這份 NFO
        assert '"type": "done"' in lib.client.get("/api/gallery/generate").text
        assert lib.row(uri).title == "中文片名"


@pytest.mark.parametrize("overwrite", [False, True], ids=["補資料", "重刮"])
@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_only_first_fill_takes_title_from_filename(lib, readonly, overwrite):
    """檔名帶中文片名的新片：第一次補資料用檔名那個片名；使用者按重刮就是要網站的。"""
    lib.config(readonly=readonly)
    uri = lib.add("SONE-205 我的中文片名.mp4", number="SONE-205")
    lib.site(CARD)

    data = refresh(lib, uri) if overwrite else enrich(lib, uri, mode="fill_missing", overwrite_existing=False)

    assert data["success"]
    assert lib.row(uri).title == ("網站片名" if overwrite else "我的中文片名")


def sql(lib, statement, *args):
    with sqlite3.connect(lib.app.db_path) as conn:
        conn.execute(statement, args)


def translated_without_cover(lib, manager="off"):
    """唯讀片已產出但沒封面，NFO 和片庫的文字被翻譯／改過；現在網站上有封面了。"""
    out = str(lib.root.parent / "輸出")
    lib.app.write_config(gallery={"directories": [{"path": str(lib.root), "readonly": True, "output_path": out}]},
                         scraper={"external_manager": manager})
    uri = lib.add("SONE-205.mp4")
    lib.site({**NO_COVER, "title": "網站片名"})
    assert enrich(lib, uri)["success"]
    nfo = lib.nfo_path(uri)
    nfo.write_text("<movie><title>Translated</title><studio>Edited maker</studio></movie>", encoding="utf-8")
    sql(lib, "UPDATE videos SET title='Translated', maker='Edited maker', cover_path='', nfo_mtime=? WHERE path=?",
        nfo.stat().st_mtime, uri)
    lib.site(CARD)
    return uri, nfo


def fill(lib, uri, **body):
    return enrich(lib, uri, **{"mode": "fill_missing", "overwrite_existing": False, "readonly_action": "ingest", **body})


@pytest.mark.parametrize("manager, lost", [("off", False), ("jellyfin", True)], ids=["一般", "jellyfin且紀錄缺漏"])
def test_cover_only_fill_keeps_translated_text(lib, manager, lost):
    """只缺封面的唯讀片按放大鏡 → 只補封面，翻譯過的 NFO 和片名片商一字不動。"""
    uri, nfo = translated_without_cover(lib, manager)
    if lost:
        sql(lib, "UPDATE videos SET cover_path=NULL, nfo_mtime=0 WHERE path=?", uri)
    before = files(nfo.parent)

    data = fill(lib, uri)

    assert (data["success"], data["nfo_written"], data["cover_written"], data["fields_filled"]) == (True, False, True, [])
    row = lib.row(uri)
    assert (row.title, row.maker, row.nfo_mtime) == ("Translated", "Edited maker", nfo.stat().st_mtime)
    assert color_of(lib.fs(row.cover_path)) == "blue"
    assert before.items() <= files(nfo.parent).items()
    if manager == "jellyfin":
        assert list(nfo.parent.glob("*-poster.jpg")) and list(nfo.parent.glob("*-fanart.jpg"))


@pytest.mark.parametrize("failure", ["not_found", "download"])
def test_cover_only_fill_that_fails_changes_nothing(lib, failure):
    uri, nfo = translated_without_cover(lib)
    if failure == "not_found":
        lib.site(None)
    else:
        lib.app.images(lambda _url: 404)
        sql(lib, "UPDATE videos SET nfo_mtime=0 WHERE path=?", uri)
    before = files(nfo.parent)

    data = fill(lib, uri)

    row = lib.row(uri)
    assert (row.title, row.maker, row.cover_path or "") == ("Translated", "Edited maker", "")
    assert files(nfo.parent) == before
    if failure == "not_found":
        assert (data["success"], data["reason"]) == (False, "not_found")
    else:
        assert (data["success"], data["cover_written"], data["nfo_written"]) == (True, False, False)
        assert row.nfo_mtime == nfo.stat().st_mtime  # 仍記下「這部有 NFO」


@pytest.mark.parametrize("case", ["rescrape", "overwrite", "cover_no_nfo", "neither", "movie", "ambiguous"])
def test_cover_only_fill_does_not_apply_to_other_cases(lib, case):
    """重刮、覆蓋、輸出夾沒有自己那份 NFO → 照常整份寫；有兩份 NFO 認不出來 → 說出原因、什麼都不動。"""
    uri, nfo = translated_without_cover(lib)
    folder = nfo.parent
    body = {"rescrape": {"readonly_action": "rescrape"}, "overwrite": {"overwrite_existing": True}}.get(case, {})
    if case in ("cover_no_nfo", "neither"):
        nfo.unlink()
    if case == "cover_no_nfo":
        (folder / "SONE-205.jpg").write_bytes(jpeg("red"))
        sql(lib, "UPDATE videos SET cover_path=? WHERE path=?", to_file_uri(str(folder / "SONE-205.jpg")), uri)
    if case == "movie":
        nfo.rename(folder / "movie.nfo")
    if case == "ambiguous":
        (folder / "other.nfo").write_text("<movie/>")
    before, row = files(folder), lib.row(uri)

    data = fill(lib, uri, **body)

    assert before.keys() <= files(folder).keys()
    if case == "ambiguous":
        assert data["success"] is False and "多份 NFO" in data["error"]
        assert (files(folder), lib.row(uri)) == (before, row)
    else:
        assert data["success"] and data["nfo_written"]
        assert lib.row(uri).title == "網站片名"
