"""唯讀與一般資料夾的單片「補資料」回同一套結果（TASK-105-T8）。

畫面靠 success／reason／cover_written 決定卡片顯示什麼；兩種資料夾走兩條程式路，同樣的情況要回同樣的值。
"""
import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.path_utils import to_file_uri
from core.scrapers import models

EXPECTED = {  # (模式, 舊封面還在不在, 圖床回什麼) → (success, reason, cover_written, extrafanart_written)
    "existing_cover_kept": (("refresh_full", True, jpeg("blue")), (True, "hit", False, 0)),  # 重抓但不覆蓋
    "cover_gone_and_unreachable": (("fill_missing", False, 404), (True, "no_cover", False, 0)),
}


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
@pytest.mark.parametrize("case", EXPECTED)
def test_enrich_reports_the_same_on_both_kinds_of_folder(client, app_sandbox, case, readonly):
    (mode, cover_on_disk, answer), expected = EXPECTED[case]
    app_sandbox.sources(javbus=lambda n: models.Video(
        number=n, title="T", maker="M", source="javbus", cover_url="https://x.test/new.jpg"))
    app_sandbox.images(lambda _url: answer)
    video = app_sandbox.film(app_sandbox.folder(readonly=readonly) / "ABC-001.mp4")
    # 片庫記著的舊封面（一般資料夾的封面就在影片旁邊）
    old = app_sandbox.media / "old.jpg" if readonly else video.with_suffix(".jpg")
    if cover_on_disk:
        old.write_bytes(jpeg("red"))
    app_sandbox.repo().upsert(Video(
        path=to_file_uri(str(video)), number="ABC-001", title="Existing Real Title", cover_path=to_file_uri(str(old))))

    result = client.post("/api/enrich-single", json={
        "file_path": str(video), "number": "ABC-001", "mode": mode, "readonly_action": "ingest"}).json()

    assert tuple(result[k] for k in ("success", "reason", "cover_written", "extrafanart_written")) == expected, result
    assert not cover_on_disk or color_of(old) == "red"  # 舊圖沒被蓋掉
