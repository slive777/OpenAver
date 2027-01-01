"""補資料做完後回給畫面的 `reason`：寫不進去說失敗；`hit` 只在牆上真的拿得到封面時才給（封面飛入用它）。"""
import os

import pytest
from _app_sandbox import jpeg

from core.database import Video
from core.enricher import enrich_single
from core.path_utils import to_file_uri


def _enrich(app, *, cover_path, overwrite=False):
    video = app.film(app.media / "lib" / "SONE-205.mp4")
    uri = to_file_uri(str(video))
    app.repo().upsert(Video(path=uri, number="SONE-205", title="片名", cover_path=cover_path(video)))
    return video, enrich_single(file_path=uri, number="SONE-205", mode="db_to_sidecar",
                                overwrite_existing=overwrite)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="靠檔案權限擋寫入")
def test_unwritable_nfo_is_reported_even_though_the_cover_was_saved(app_sandbox):
    app_sandbox.images(lambda _url: jpeg("blue"))
    video = app_sandbox.film(app_sandbox.media / "lib" / "SONE-205.mp4", nfo="<title>t</title>")
    video.with_suffix(".nfo").chmod(0o444)

    result = enrich_single(file_path=to_file_uri(str(video)), number="SONE-205", mode="refresh_full",
                           overwrite_existing=True, scraper_data={"title": "新", "cover": "https://x.test/c.jpg"})

    assert (result.success, result.cover_written, result.reason) == (False, True, "error")
    assert "權限" in result.error


@pytest.mark.parametrize("disk_cover, tracked, reason", [
    (True, "SONE-205.jpg", "hit"),      # 只補了 NFO，封面本來就在、片庫也記著
    (True, "", "no_cover"),             # 磁碟有圖、片庫沒記 → 牆上拿不到
    (False, "gone.jpg", "no_cover"),    # 片庫記著、檔案沒了
], ids=["tracked", "untracked", "missing-file"])
def test_hit_only_when_the_wall_can_show_the_cover(app_sandbox, disk_cover, tracked, reason):
    app_sandbox.images(lambda _url: None)
    if disk_cover:
        app_sandbox.film(app_sandbox.media / "lib" / "SONE-205.mp4", cover=jpeg())

    _video, result = _enrich(app_sandbox, cover_path=lambda v: to_file_uri(str(v.with_name(tracked))) if tracked else "")

    assert (result.success, result.nfo_written, result.cover_written, result.reason) == (True, True, False, reason)
