import hashlib

import pytest
from PIL import Image

from core.database import Video, VideoRepository, init_db
from core.enricher import enrich_single
from core.path_utils import to_file_uri


def setup_video(tmp_path, mocker, cover_path=""):
    db = tmp_path / "library.db"
    init_db(db)
    repo = VideoRepository(db)
    video = tmp_path / "ABC-123.mp4"
    video.write_bytes(b"video")
    nfo = video.with_suffix(".nfo")
    nfo.write_text("<movie><title>Edited</title><studio>Edited maker</studio></movie>")
    uri = to_file_uri(str(video))
    repo.upsert(Video(path=uri, number="ABC-123", title="Edited title", maker="Edited maker",
                      actresses=["Actor"], tags=["Tag"], director="Director", series="Series",
                      label="Label", duration=120, release_date="2020-01-01", cover_path=cover_path))
    mocker.patch("core.enricher.VideoRepository", return_value=repo)
    calls = []

    def download(url, target, **kwargs):
        calls.append(url)
        if not url.startswith("http"):
            return False
        Image.new("RGB", (10, 10)).save(target, "JPEG")
        return True

    mocker.patch("core.enricher.download_image", side_effect=download)
    mocker.patch("core.organizer.download_image", side_effect=download)
    return repo, video, nfo, uri, calls


@pytest.mark.parametrize("found", [True, False])
def test_fill_missing_preserves_existing_metadata(tmp_path, mocker, found):
    repo, video, nfo, uri, calls = setup_video(tmp_path, mocker)
    before = hashlib.sha256(nfo.read_bytes()).digest()
    before_files = {p.name for p in tmp_path.iterdir()}
    data = {"title": "Other title", "maker": "Other maker", "cover": "https://example.com/cover.jpg"} if found else {}
    result = enrich_single(file_path=uri, number="ABC-123", mode="fill_missing", scraper_data=data,
                           write_nfo=True, write_cover=True, write_extrafanart=False)
    row = repo.get_by_path(uri)
    assert (row.title, row.maker) == ("Edited title", "Edited maker")
    assert hashlib.sha256(nfo.read_bytes()).digest() == before
    assert result.success and not result.nfo_written and result.cover_written == found
    assert result.extrafanart_written == 0
    assert {p.name for p in tmp_path.iterdir()} - before_files == ({"ABC-123.jpg"} if found else set())
    if not found:
        assert result.reason == "no_cover"
        assert row.scrape_attempted_at
        assert not calls


@pytest.mark.parametrize("exists", [False, True])
def test_fill_missing_stale_db_cover_path_redownloads_cover(tmp_path, mocker, exists):
    cover = tmp_path / "ABC-123.jpg"
    if exists:
        cover.write_bytes(b"existing cover")
    repo, video, nfo, uri, calls = setup_video(tmp_path, mocker, to_file_uri(str(cover)))
    before = hashlib.sha256(nfo.read_bytes()).digest()
    before_files = {p.name for p in tmp_path.iterdir()}
    result = enrich_single(file_path=uri, number="ABC-123", mode="fill_missing",
                           scraper_data={"cover": "https://example.com/cover.jpg"},
                           write_nfo=True, write_cover=True, write_extrafanart=False)
    row = repo.get_by_path(uri)
    assert (row.title, row.maker) == ("Edited title", "Edited maker")
    assert hashlib.sha256(nfo.read_bytes()).digest() == before
    assert result.cover_written is (not exists)
    assert calls == ([] if exists else ["https://example.com/cover.jpg"])
    assert cover.read_bytes() == b"existing cover" if exists else cover.read_bytes().startswith(b"\xff\xd8")
    assert {p.name for p in tmp_path.iterdir()} - before_files == (set() if exists else {"ABC-123.jpg"})
