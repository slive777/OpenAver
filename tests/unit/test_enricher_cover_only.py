"""片庫資料齊全、只缺封面的片按補資料：去網站拿封面，文字和 NFO 不動；拿不到也不算失敗。"""
import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.enricher import enrich_single
from core.path_utils import to_file_uri
from core.scrapers import models


@pytest.mark.parametrize("has_nfo", [True, False], ids=["有NFO", "沒NFO"])
@pytest.mark.parametrize("found", [True, False], ids=["查得到", "查無"])
def test_fill_gets_the_missing_cover_and_keeps_the_text(app_sandbox, found, has_nfo):
    app_sandbox.images(lambda _url: jpeg("blue"))
    app_sandbox.sources(javbus=lambda number: models.Video(
        number=number, source="javbus", title="網站片名", maker="網站片商",
        cover_url="https://x.test/blue.jpg") if found else None)
    mine = "<title>我改的片名</title><studio>我改的片商</studio>"
    video = app_sandbox.film(app_sandbox.media / "lib" / "ABC-123.mp4", nfo=mine if has_nfo else None)
    # 片庫記的封面檔已經不在，也算缺封面
    uri = to_file_uri(str(video))
    app_sandbox.repo().upsert(Video(path=uri, number="ABC-123", title="我改的片名", maker="我改的片商",
                                    actresses=["甲"], tags=["T"], director="D", series="S", label="L",
                                    release_date="2020-01-01", cover_path=to_file_uri(str(video) + ".gone.jpg")))

    result = enrich_single(file_path=uri, number="ABC-123", mode="fill_missing")

    row = app_sandbox.repo().get_by_path(uri)
    assert result.success, result.error
    assert (row.title, row.maker, result.fields_filled) == ("我改的片名", "我改的片商", [])
    assert result.cover_written is found and app_sandbox.asked
    assert result.nfo_written is (not has_nfo)
    nfo = video.with_suffix(".nfo").read_text(encoding="utf-8")
    assert "我改的片名" in nfo and "網站片名" not in nfo
    assert sorted(p.name for p in video.parent.glob("*.jpg")) == (["ABC-123.jpg"] if found else [])  # 沒開媒體伺服器模式，不多產圖
    if found:
        assert color_of(video.with_suffix(".jpg")) == "blue"
    else:
        assert result.reason == "no_cover" and row.scrape_attempted_at
