"""補資料時的屬性標籤（中文字幕、無碼破解…）寫進 NFO 也寫進片庫；同番號多個檔案各用各的那一列。"""
import pytest

from core.database import Video
from core.enricher import enrich_single
from core.path_utils import to_file_uri


def _add(app, name, tags):
    video = app.film(app.media / "lib" / name)
    uri = to_file_uri(str(video))
    app.repo().upsert(Video(path=uri, number="ABC-123", title="片名", actresses=["甲"], maker="M", director="D",
                            series="S", label="L", tags=tags, release_date="2023-05-01"))
    return video, uri


def _fill(uri):
    result = enrich_single(file_path=uri, number="ABC-123", mode="fill_missing", write_cover=False)
    assert result.success, result.error
    assert result.source_used == "db"  # 資料齊全、沒查網站：片庫的標籤只靠收尾那一步寫回


@pytest.mark.parametrize("name, srt, expected", [
    ("ABC-123-C.mp4", False, {"中文字幕"}),
    ("[中字]ABC-123.mp4", False, {"中文字幕"}),
    ("ABC-123.mp4", True, {"中文字幕"}),
    ("ABC-123-UC.mp4", False, {"中文字幕", "無碼破解"}),
    ("ABC-123.mp4", False, set()),
], ids=["檔名-C", "檔名寫中字", "旁邊有srt", "UC", "沒有記號"])
def test_attribute_tags_reach_nfo_and_library(app_sandbox, name, srt, expected):
    video, uri = _add(app_sandbox, name, ["Drama"])
    if srt:
        video.with_suffix(".srt").write_text("1", encoding="utf-8")

    _fill(uri)

    nfo = video.with_suffix(".nfo").read_text(encoding="utf-8")
    assert set(app_sandbox.repo().get_by_path(uri).tags) == {"Drama"} | expected
    assert {t for t in ("中文字幕", "無碼破解") if f"<tag>{t}</tag>" in nfo} == expected


def test_second_file_of_the_same_number_keeps_its_own_tags(app_sandbox):
    """補 cd2 → 用 cd2 自己那列，不被 cd1 的標籤蓋掉，cd1 也不動。"""
    _, cd1 = _add(app_sandbox, "ABC-123-cd1.mp4", ["中文字幕", "Drama"])
    video, cd2 = _add(app_sandbox, "ABC-123-cd2.mp4", ["Drama"])

    _fill(cd2)

    repo = app_sandbox.repo()
    assert repo.get_by_path(cd2).tags == ["Drama"]
    assert "中文字幕" not in video.with_suffix(".nfo").read_text(encoding="utf-8")
    assert repo.get_by_path(cd1).tags == ["中文字幕", "Drama"]
