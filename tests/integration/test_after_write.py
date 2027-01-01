"""整理後的收尾（core/after_write.py）：任一件壞掉，整理照樣成功、後面的件照做。"""
import time

import pytest
from _app_sandbox import jpeg

from core import after_write as aw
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
