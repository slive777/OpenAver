"""POST /api/batch-enrich（片庫管理頁「一鍵補完」）：看結果事件、資料列、NFO、封面檔、背景工作和通知。

唯讀來源的片改寫到輸出夾（來源資料夾一個檔都不能多），可寫的片寫在旁邊；一部壞掉不能拖垮整批。
"""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video, VideoRepository
from core.path_utils import to_file_uri, uri_to_local_fs_path

COVER = "https://x.test/blue.jpg"


def card(number, **extra):
    named = {"title": "網站片名", "maker": "M", "cover_url": COVER, **extra}
    from core.scrapers.models import Video as Card
    return Card(number=number, source="javbus", **named)


@pytest.fixture
def app(client, app_sandbox):
    app_sandbox.sources(javbus=card)
    app_sandbox.images(lambda _url: jpeg("blue"))
    client.delete("/api/notifications")
    return app_sandbox


def film(app, folder, number, **row):
    """資料夾裡放一部片並入庫；回傳 (畫面送的路徑, DB 的 key)。"""
    video = app.film(folder / f"{number}.mp4")
    uri = to_file_uri(str(video))
    app.repo().upsert(Video(path=uri, **{"number": number, "title": number, **row}))
    return str(video), uri


def run(client, *paths, **body):
    """按一鍵補完；回 (番號 → 那部的結果, 總結)。番號取檔名。"""
    items = [{"file_path": p, "number": Path(p).stem} for p in paths]
    resp = client.post("/api/batch-enrich", json={"items": items, "mode": "refresh_full", **body})
    assert resp.status_code == 200, resp.text
    events = [json.loads(x[6:]) for x in resp.text.splitlines() if x.startswith("data: ")]
    done, = [e for e in events if e["type"] == "done"]
    return {e["number"]: e for e in events if e["type"] == "result-item"}, done["summary"]


def notices(client):
    """通知抽屜裡這次補完的那幾則（新的在前）。"""
    return [n["title_key"] for n in client.get("/api/notifications").json()["items"]
            if n["task_type"] == "batch_enrich"]


def local(uri):
    return Path(uri_to_local_fs_path(uri, {}))


def test_nfo_title_follows_the_setting_and_missing_cover_is_reported(client, app):
    app.write_config(scraper={"nfo_title_format": "{num}-{title}-站"})
    app.sources(javbus=lambda n: card(n, cover_url=""))
    path, uri = film(app, app.folder(), "IPZ-154")

    results, _ = run(client, path)

    assert ET.parse(local(uri).with_suffix(".nfo")).findtext("title") == "IPZ-154-網站片名-站"
    assert (results["IPZ-154"]["reason"], results["IPZ-154"]["source_used"]) == ("no_cover", "javbus")


@pytest.mark.parametrize("crash", [False, True], ids=["not_found", "crash"])
def test_one_failed_film_does_not_stop_the_batch(client, app, monkeypatch, crash):
    lib = app.folder()
    bad, _ = film(app, lib, "XXX-999")
    good, _ = film(app, lib, "SONE-205")
    app.sources(javbus=lambda n: None if n == "XXX-999" else card(n))
    if crash:  # 查資料途中程式丟例外
        app.sources(javbus=card)
        original = VideoRepository.get_by_path

        def broken(repo, path):
            if "XXX-999" in path:
                raise RuntimeError("injected")
            return original(repo, path)
        monkeypatch.setattr(VideoRepository, "get_by_path", broken)

    results, summary = run(client, bad, good)

    assert results["XXX-999"]["success"] is False
    assert results["XXX-999"]["reason"] == ("error" if crash else "not_found")
    assert results["SONE-205"]["success"] is True
    assert summary == {"total": 2, "success": 1, "failed": 1}


def test_mixed_batch_writes_readonly_film_to_the_output_folder(client, app):
    ro_path, ro_uri = film(app, app.folder("ro", readonly=True), "RO-001")
    rw_path, rw_uri = film(app, app.folder("rw"), "RW-002")
    app.film(Path(ro_path), nfo="<title>旁邊的片名</title><num>RO-001</num>", cover=jpeg("red"))

    results, summary = run(client, ro_path, rw_path)

    assert summary == {"total": 2, "success": 2, "failed": 0}
    ro = results["RO-001"]
    assert (ro["file_path"], ro["nfo_written"], ro["cover_written"], ro["reason"]) == (ro_path, True, True, "hit")
    assert sorted(p.suffix for p in Path(ro_path).parent.iterdir()) == [".jpg", ".mp4", ".nfo"]  # 一個都沒多
    row = app.repo().get_by_path(ro_uri)
    # 唯讀片用旁邊現成的 NFO 和封面，不是上網重刮
    assert (row.title, color_of(local(row.cover_path))) == ("旁邊的片名", "red")
    assert list(local(row.output_dir).glob("*.nfo")) and [n for _, n in app.asked] == ["RW-002"]
    assert local(rw_uri).with_suffix(".nfo").exists()
    # 整批只有開始、完成兩則通知，不逐部發
    assert notices(client) == ["notif.batch_enrich_done", "notif.batch_enrich_started"]


def test_readonly_film_without_any_cover_says_no_cover(client, app):
    app.sources(javbus=lambda n: card(n, cover_url=""))
    path, _ = film(app, app.folder("ro", readonly=True), "RO-001")

    result = run(client, path)[0]["RO-001"]

    assert (result["success"], result["nfo_written"], result["cover_written"], result["reason"]) == (
        True, True, False, "no_cover")


def test_readonly_film_not_found_is_remembered(client, app):
    """查無 → 片庫記下「查過了」，下次待補清單和掃描不會一直重查。沒入庫的片也要建一列。"""
    app.sources(javbus=None)
    video = app.film(app.folder("ro", readonly=True) / "RO-001.mp4")

    result = run(client, str(video))[0]["RO-001"]

    assert (result["success"], result["reason"]) == (False, "not_found")
    row = app.repo().get_by_path(to_file_uri(str(video)))
    assert (row.number, row.title) == ("RO-001", "RO-001") and row.scrape_attempted_at > 0


def test_readonly_crash_is_isolated(client, app, monkeypatch):
    """唯讀片處理途中丟例外 → 只有那一部失敗，後面的可寫片和唯讀片照常做完。"""
    ro, rw = app.folder("ro", readonly=True), app.folder("rw")
    paths = [film(app, ro, "RO-111")[0], film(app, rw, "RW-222")[0], film(app, ro, "RO-333")[0]]
    original = VideoRepository.get_by_path

    def broken(repo, path):
        if "RO-111" in path:
            raise RuntimeError("injected")
        return original(repo, path)
    monkeypatch.setattr(VideoRepository, "get_by_path", broken)

    results, summary = run(client, *paths)

    assert (results["RO-111"]["success"], results["RO-111"]["reason"]) == (False, "error")
    assert results["RW-222"]["success"] and results["RO-333"]["success"]
    assert summary == {"total": 3, "success": 2, "failed": 1}


@pytest.mark.parametrize("had_cover,cover_on_disk", [(True, True), (False, False), (True, False)],
                         ids=["keep_existing", "no_cover_yet", "cover_file_lost"])
def test_readonly_fill_writes_cover_only_when_there_is_none(client, app, had_cover, cover_on_disk):
    """唯讀片一鍵補完：還看得到的舊封面不換、手動裁切留著；沒有或檔案不見了才寫新的，焦點重算。"""
    old = app.media / "old.jpg"
    old.parent.mkdir(parents=True, exist_ok=True)
    if cover_on_disk:
        old.write_bytes(jpeg("red"))
    number = "RO-001"
    path, uri = film(app, app.folder("ro", readonly=True), number,
                     cover_path=to_file_uri(str(old)) if had_cover else "")
    app.sources(javbus=lambda n: card(n, maker="HEYZO"))  # 無碼片商才排焦點
    app.repo().update_manual_focal(uri, "0.2000,0.3000", to_file_uri(str(old)) if had_cover else "")

    result = run(client, path, mode="fill_missing")[0][number]

    row = app.repo().get_by_path(uri)
    keep = had_cover and cover_on_disk
    assert result["success"], result
    assert result["cover_written"] is not keep
    assert color_of(local(row.cover_path)) == ("red" if keep else "blue")
    assert (row.crop_mode, row.auto_focal) == (("manual", "0.2000,0.3000") if keep else ("auto", ""))
    assert [j for j in app.jobs if j[0] == "focal"] == ([] if keep else [("focal", uri)])


def test_readonly_film_rejects_batch_without_nfo(client, app):
    """唯讀來源一定要寫 NFO：要求不寫就整部拒絕，不查站、不寫任何檔。"""
    path, uri = film(app, app.folder("ro", readonly=True), "RO-001")

    result = run(client, path, write_nfo=False)[0]["RO-001"]

    assert result["error"]
    assert {k: result[k] for k in ("success", "nfo_written", "cover_written", "extrafanart_written",
                                   "fields_filled", "source_used", "reason")} == {
        "success": False, "nfo_written": False, "cover_written": False, "extrafanart_written": 0,
        "fields_filled": [], "source_used": "", "reason": "error"}
    assert not app.repo().get_by_path(uri).output_dir
    assert [p.name for p in Path(path).parent.iterdir()] == ["RO-001.mp4"]
