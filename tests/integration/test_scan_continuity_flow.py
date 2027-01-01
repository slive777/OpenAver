import os

import pytest
from _app_sandbox import jpeg

from core import thumbnail_cache
from core.gallery_scanner import VideoScanner
from core.media_probe import ProbeResult
from core.path_utils import to_file_uri


def _run_generate(client):
    assert '"type": "done"' in client.get('/api/gallery/generate').text


@pytest.fixture
def lib(app_sandbox, client):
    directory = app_sandbox.folder('lib')
    old = app_sandbox.film(directory / 'ABF-348.mp4', cover=jpeg())
    os.utime(old, (1700000000, 1700000000))
    _run_generate(client)
    return directory, app_sandbox.repo(), old


def _thumb(uri):
    """這部片現在有一張縮圖；回檔案路徑。"""
    thumb = thumbnail_cache.thumb_file_for(uri)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b'thumb')
    return thumb


def _replace(old):
    old.unlink()
    new = old.with_suffix('.mkv')
    new.write_bytes(b'new video with different size')
    os.utime(new, (1700000100, 1700000100))
    return new


def test_continuation_keeps_user_data(lib, client):
    directory, repo, old = lib
    old_uri = to_file_uri(str(old))
    assert repo.set_user_rating(old_uri, 5)
    assert repo.update_user_tags(old_uri, ['kept'], ai_tagged=True)
    row = repo.get_by_path(old_uri)
    assert row.cover_path
    assert repo.update_manual_focal(old_uri, '0.4000', expected_cover_path=row.cover_path)
    st = old.stat()
    probe = ProbeResult(status='ok', reason='', width=1920, height=1080, video_format='AVC', duration_ms=1000, hdr_format=None, frame_rate=24.0, overall_bitrate=1000, container='MPEG-4', audio_langs=(), subtitle_langs=(), truncated=False)
    assert repo.update_media_probe(old_uri, probe, st.st_mtime, st.st_size)
    before = repo.get_by_path(old_uri)
    ai_before = repo.get_ai_tagged_at(old_uri)
    assert ai_before is not None
    thumb = _thumb(old_uri)
    new_uri = to_file_uri(str(_replace(old)))
    _run_generate(client)
    after = repo.get_by_path(new_uri)
    assert after.id == before.id
    assert repo.get_by_path(old_uri) is None
    assert (after.user_rating, after.user_tags, after.auto_focal, after.crop_mode) == (before.user_rating, before.user_tags, before.auto_focal, before.crop_mode)
    assert (before.auto_focal, before.crop_mode) == ('0.4000', 'manual')
    assert repo.get_ai_tagged_at(new_uri) == ai_before
    assert repo.count() == 1
    assert not repo.get_media_probe_view(new_uri).key_matches
    assert not thumb.exists()


def test_skipped_paths_block_continuation(lib, client):
    directory, repo, old = lib
    old_uri = to_file_uri(str(old))
    old_id = repo.get_by_path(old_uri).id
    new_uri = to_file_uri(str(_replace(old)))
    locked = directory / 'locked'
    locked.mkdir(mode=0o000)
    if os.access(locked, os.R_OK):
        pytest.skip('需要讀不到的資料夾（root／Windows 做不出來）')
    try:
        _run_generate(client)
    finally:
        locked.chmod(0o700)
    assert repo.get_by_path(old_uri) is not None
    assert repo.get_by_path(new_uri).id != old_id


def test_coexisting_files_not_continued(lib, client):
    directory, repo, old = lib
    old_uri = to_file_uri(str(old))
    assert repo.set_user_rating(old_uri, 5)
    assert repo.update_user_tags(old_uri, ['old'])
    before = repo.get_by_path(old_uri)
    thumb = _thumb(old_uri)
    new = old.with_suffix('.mkv')
    new.write_bytes(b'new video')
    _run_generate(client)
    new_uri = to_file_uri(str(new))
    assert repo.get_by_path(old_uri).id == before.id
    assert repo.get_by_path(new_uri).id != before.id
    assert repo.get_by_path(old_uri).user_tags == before.user_tags
    assert repo.get_by_path(old_uri).user_rating == before.user_rating
    assert repo.get_by_path(new_uri).user_tags != before.user_tags
    assert thumb.exists()


@pytest.mark.parametrize('tags,concurrent', [(['nfo', 'extra'], False), (['other'], False), ([], False), (['other'], True)])
def test_continued_row_tags_follow_db_not_nfo(lib, client, monkeypatch, tags, concurrent):
    directory, repo, old = lib
    old_uri = to_file_uri(str(old))
    assert repo.update_user_tags(old_uri, tags)
    before = repo.get_by_path(old_uri).user_tags
    (directory / 'ABF-348.nfo').write_text('<movie><user_tag>nfo</user_tag></movie>', encoding='utf-8')
    new_uri = to_file_uri(str(_replace(old)))
    if concurrent:
        original = VideoScanner.scan_file
        def scan(self, path, base_path=None):  # 掃描途中使用者剛好加了標籤
            info = original(self, path, base_path)
            assert repo.update_user_tags(new_uri, before + ['concurrent'])
            return info
        monkeypatch.setattr(VideoScanner, 'scan_file', scan)
    _run_generate(client)
    assert repo.get_by_path(new_uri).user_tags == before + (['concurrent'] if concurrent else [])
