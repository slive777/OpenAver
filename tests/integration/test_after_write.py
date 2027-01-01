"""整理後的收尾（core/after_write.py）：任一件壞掉，整理照樣成功、後面的件照做。"""
import json
import time

import pytest
from _app_sandbox import jpeg

from core import after_write as aw
from core import thumbnail_cache
from core.auto_organize import run_one_round
from core.config import load_config
from core.database import organize_failures
from core.path_utils import to_file_uri
from core.scrapers.models import Video as ScrapedVideo

NUM, JP, ZH, UNCENSORED = "ABC-001", "あおいの作品", "機器翻的片名", "10musume"
CHORES = [(name, field) for name in ("organize", "auto_organize")
          for field, _step in aw._STEPS if getattr(aw.ROUTES[name], field)]


def _manual(client, app_sandbox):
    resp = client.post("/api/scrape-single", json={
        "file_path": str(app_sandbox.film(app_sandbox.folder("lib") / f"{NUM}.mp4")), "number": NUM,
        "metadata": {"title": JP, "maker": UNCENSORED, "cover": "https://img.test/c.jpg"}})
    body = resp.json()
    assert (resp.status_code, body["success"], body["db_sync_status"]) == (200, True, "synced"), body
    return body["new_filename"]


def _auto(app_sandbox):
    fav = app_sandbox.folder("fav")
    app_sandbox.write_config(search={"favorite_folder": str(fav)}, gallery={"min_size_mb": 0})
    app_sandbox.film(fav / f"{NUM}.mp4", size=1024)
    result = run_one_round(load_config())
    assert (result["added"], result["failed"]) == ([NUM], []), result


@pytest.mark.parametrize("route,broken", CHORES)
def test_one_broken_chore_does_not_fail_organize(client, app_sandbox, monkeypatch, route, broken):
    app_sandbox.translates(lambda text: ZH)
    app_sandbox.images(lambda url: jpeg())
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title=JP, maker=UNCENSORED, cover_url="https://img.test/c.jpg"))
    long_ago = time.time() - 2 * 86400   # 過了一天的失敗記憶：定時整理不會跳過，但還在
    organize_failures.record_failure("not_found", NUM, NUM, now=long_ago)
    hit = []

    def boom(_route, _written):
        hit.append(True)
        raise RuntimeError("這件收尾壞了")

    monkeypatch.setattr(aw, "_STEPS", tuple((f, boom if f == broken else step) for f, step in aw._STEPS))

    new_file = _manual(client, app_sandbox) if route == "organize" else _auto(app_sandbox)
    app_sandbox.finish_background()

    assert hit
    if broken != "memory":
        assert organize_failures.should_skip("not_found", NUM, now=long_ago + 1) is False
    if broken != "ai" and route == "organize":   # AI 有做：片名翻好了
        assert app_sandbox.repo().get_by_path(to_file_uri(new_file)).title == ZH
    if broken != "ai" and route == "auto_organize":   # AI 有做：人臉對焦排了
        assert [kind for kind, _uri in app_sandbox.jobs if kind == "focal"] == ["focal"]


# 補完與唯讀六條：路名 -> (唯讀來源, 補完模式)
ENRICH = {"rescrape": (False, "refresh_full"), "fill": (False, "fill_missing"),
          "readonly_rescrape": (True, "refresh_full"), "readonly_fill": (True, "fill_missing")}
BATCH = {"batch": False, "readonly_batch": True}


def _cases(routes):
    return [(name, field) for name in routes
            for field, _step in aw._STEPS if getattr(aw.ROUTES[name], field)]


def _film(app_sandbox, readonly):
    app_sandbox.images(lambda url: jpeg())
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title=JP, maker="S1", cover_url="https://img.test/c.jpg"))
    out = {"output_path": str(app_sandbox.media / "out")} if readonly else {}
    folder = app_sandbox.folder("lib", readonly=readonly, **out)
    return {"file_path": to_file_uri(str(app_sandbox.film(folder / f"{NUM}.mp4"))), "number": NUM}


def _break(monkeypatch, broken):
    """弄壞一件收尾；回 (跑到的收尾, 故障有沒有叫到)。清縮圖壞在最底層的 invalidate。"""
    ran, hit = [], []

    def boom(*_args):
        hit.append(True)
        raise OSError("這件收尾壞了")

    def traced(field, step):
        def run(route, written):
            ran.append(field)
            (boom if field == broken and field != "thumb" else step)(route, written)
        return field, run

    monkeypatch.setattr(aw, "_STEPS", tuple(traced(*pair) for pair in aw._STEPS))
    if broken == "thumb":
        monkeypatch.setattr(thumbnail_cache, "invalidate", boom)
    return ran, hit


@pytest.mark.parametrize("route,broken", _cases(ENRICH))
def test_broken_chore_does_not_fail_enrich(client, app_sandbox, monkeypatch, route, broken):
    readonly, mode = ENRICH[route]
    body = {**_film(app_sandbox, readonly), "mode": mode, "overwrite_existing": mode == "refresh_full"}
    if readonly:
        body["readonly_action"] = "rescrape" if mode == "refresh_full" else "ingest"
    ran, hit = _break(monkeypatch, broken)

    data = client.post("/api/enrich-single", json=body).json()

    assert data["success"] is True, data
    assert hit and ran == [field for _name, field in _cases([route])]


@pytest.mark.parametrize("route,broken", _cases(BATCH))
def test_broken_chore_counts_batch_item_once(client, app_sandbox, monkeypatch, route, broken):
    item = _film(app_sandbox, BATCH[route])
    ran, hit = _break(monkeypatch, broken)

    resp = client.post("/api/batch-enrich", json={"items": [item], "mode": "refresh_full", "overwrite_existing": True})

    done = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")][-1]
    assert done["summary"] == {"total": 1, "success": 1, "failed": 0}, resp.text
    assert hit and ran == [field for _name, field in _cases([route])]
