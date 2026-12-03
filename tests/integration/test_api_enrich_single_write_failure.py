"""K2/K3: metadata and None are placeholders; generated cover bytes exercise our writes and stamps."""
import errno
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri


@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    import core.config
    monkeypatch.setenv('OPENAVER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(core.config, 'CONFIG_PATH', tmp_path / 'isolated-settings.json')
    db = tmp_path / 'test.db'
    init_db(db)
    monkeypatch.setattr('core.database.connection.get_db_path', lambda: db)
    monkeypatch.setattr('web.routers.scanner.get_db_path', lambda: db)
    monkeypatch.setattr('core.enricher.search_jav', lambda *a, **kw: None)
    monkeypatch.setattr('core.organizer.requests.get', lambda *a, **kw: SimpleNamespace(status_code=200, content=b'x' * 1200))
    monkeypatch.setattr('core.thumbnail_cache.invalidate', lambda *a, **kw: None)
    video = tmp_path / 'ABC-123.mp4'
    video.write_bytes(b'video')
    uri = to_file_uri(str(video))
    VideoRepository(db).upsert(Video(path=uri, number='ABC-123', title='Complete title', actresses=['A'], maker='M', director='D', series='S', label='L', tags=['T'], release_date='2024-01-01'))
    return db, video, uri


def request(video, **overrides):
    payload = {'file_path': str(video), 'number': 'ABC-123', 'mode': 'refresh_full', 'overwrite_existing': True,
               'write_nfo': True, 'write_cover': True,
               'metadata': {'title': 'New title', 'source': 'javbus', 'cover': 'https://example.com/cover.jpg'}}
    payload.update(overrides)
    return payload


def inject_replace(monkeypatch, target, error):
    original = os.replace
    def replace(src, dst, *args, **kwargs):
        if Path(dst) == target:
            raise error
        return original(src, dst, *args, **kwargs)
    monkeypatch.setattr(os, 'replace', replace)
    return original


@pytest.mark.parametrize('kind,code,reason', [('nfo', errno.EROFS, '唯讀檔案系統'), ('cover', errno.ENOSPC, '磁碟已滿')])
def test_write_failure_reported_per_artifact(client, setup_env, monkeypatch, kind, code, reason):
    _, video, _ = setup_env
    target = video.with_suffix('.nfo' if kind == 'nfo' else '.jpg')
    inject_replace(monkeypatch, target, OSError(code, 'injected'))
    response = client.post('/api/enrich-single', json=request(video)).json()
    assert response['success'] is False
    assert reason in response['error']
    assert response['nfo_written' if kind == 'cover' else 'cover_written'] is True


@pytest.mark.parametrize('error', [OSError(errno.ENOSPC, 'injected'), ValueError('injected')])
def test_failed_overwrite_keeps_old_nfo_and_retry_succeeds(client, setup_env, monkeypatch, error):
    _, video, _ = setup_env
    target = video.with_suffix('.nfo')
    target.write_bytes(b'hand edited')
    assert client.post('/api/enrich-single', json=request(video)).json()['success']
    assert target.read_bytes() != b'hand edited'
    target.write_bytes(b'hand edited')
    original = inject_replace(monkeypatch, target, error)
    result = client.post('/api/enrich-single', json=request(video)).json()
    assert not result['success']
    assert ('無法寫入' in result['error']) == isinstance(error, OSError)
    assert target.read_bytes() == b'hand edited'
    assert not list(target.parent.glob('*.tmp'))
    monkeypatch.setattr(os, 'replace', original)
    assert client.post('/api/enrich-single', json=request(video)).json()['success']
    assert target.read_bytes() != b'hand edited'


@pytest.mark.parametrize('case', ['metadata_cover_fails', 'deferred_not_found'])
def test_failed_write_does_not_stamp_and_retry_converges(client, setup_env, monkeypatch, case):
    db, video, uri = setup_env
    repo = VideoRepository(db)
    before = repo.get_by_path(uri).scrape_attempted_at or 0
    target = video.with_suffix('.jpg' if case == 'metadata_cover_fails' else '.nfo')
    payload = request(video) if case == 'metadata_cover_fails' else request(video, mode='fill_missing', metadata=None)
    assert uri in {item['file_path'] for item in client.get('/api/gallery/missing-check').json()['data']['items']}
    original = inject_replace(monkeypatch, target, OSError(errno.ENOSPC, 'injected'))
    result = client.post('/api/enrich-single', json=payload).json()
    assert not result['success']
    assert (repo.get_by_path(uri).scrape_attempted_at or 0) == before
    assert uri in {item['file_path'] for item in client.get('/api/gallery/missing-check').json()['data']['items']}
    monkeypatch.setattr(os, 'replace', original)
    assert client.post('/api/enrich-single', json=payload).json()['success']
    assert repo.get_by_path(uri).scrape_attempted_at > 0
    assert uri not in {item['file_path'] for item in client.get('/api/gallery/missing-check').json()['data']['items']}


def test_readonly_existing_nfo_cannot_be_replaced(client, setup_env):
    if os.name == 'nt' or (hasattr(os, 'geteuid') and os.geteuid() == 0):
        pytest.skip('POSIX permissions require a non-root process')
    _, video, _ = setup_env
    target = video.with_suffix('.nfo')
    target.write_bytes(b'old nfo')
    target.chmod(0o644)
    assert client.post('/api/enrich-single', json=request(video)).json()['success']
    assert target.read_bytes() != b'old nfo'
    target.write_bytes(b'old nfo')
    target.chmod(0o444)
    try:
        result = client.post('/api/enrich-single', json=request(video)).json()
        assert not result['success']
        assert '無法寫入：權限不足' in result['error']
        assert target.read_bytes() == b'old nfo'
        assert target.stat().st_mode & 0o777 == 0o444
        assert not list(target.parent.glob('*.tmp'))
    finally:
        target.chmod(0o644)


def test_both_write_failures_do_not_update_metadata(client, setup_env, monkeypatch):
    db, video, uri = setup_env
    repo = VideoRepository(db)
    before = repo.get_by_path(uri)
    original = os.replace
    def fail_both(src, dst, *args, **kwargs):
        if Path(dst) in (video.with_suffix('.nfo'), video.with_suffix('.jpg')):
            raise OSError(errno.ENOSPC, 'injected')
        return original(src, dst, *args, **kwargs)
    monkeypatch.setattr(os, 'replace', fail_both)
    payload = request(video, metadata={'title': 'New title', 'source': 'javbus',
                                      'cover': 'https://example.com/cover.jpg', 'tags': ['new tag']})
    result = client.post('/api/enrich-single', json=payload).json()
    assert not result['success']
    after = repo.get_by_path(uri)
    assert (after.title, after.tags, after.maker, after.scrape_attempted_at) == (
        before.title, before.tags, before.maker, before.scrape_attempted_at)
    monkeypatch.setattr(os, 'replace', original)
    assert client.post('/api/enrich-single', json=payload).json()['success']
    assert repo.get_by_path(uri).title != before.title
