import hashlib
import os
from pathlib import Path

import pytest

from core.database import Video, VideoRepository, init_db
from core.nfo_field_edit import apply_edit
from core.path_utils import to_file_uri
from core.user_tags_write import apply_user_tags
from fastapi.testclient import TestClient

pytestmark = pytest.mark.usefixtures('isolate_reconcile_db')


def _env(tmp_path, monkeypatch, link=None, cover=True):
    root = Path(os.path.realpath(tmp_path))
    source = root / 'source'
    source.mkdir()
    video = source / 'ABC-123.mp4'
    video.write_bytes(b'video')
    output = root / 'output'
    output.mkdir()
    movie = output / 'title'
    outside = root / 'outside'
    if link == 'directory':
        outside.mkdir()
        movie.symlink_to(outside, target_is_directory=True)
    else:
        movie.mkdir()
    target = outside / 'target.nfo' if link == 'directory' else movie / 'a.nfo'
    if link == 'directory':
        target = outside / 'a.nfo'
    if link == 'file':
        outside.mkdir()
        target = outside / 'target.nfo'
        (movie / 'a.nfo').symlink_to(target)
    target.write_text('<movie><title>Old</title><num>ABC-123</num><plot>Original plot</plot></movie>')
    other = movie / 'b.nfo'
    if not link:
        other.write_text('<movie><title>Other</title><num>ABC-123</num><plot>Other plot</plot></movie>')
    cover_file = movie / 'a-poster.jpg'
    if cover:
        cover_file.write_bytes(b'cover')
    uri = to_file_uri(str(video))
    db = root / 'db.sqlite'
    init_db(db)
    repo = VideoRepository(db)
    repo.upsert(Video(path=uri, number='ABC-123', title='Old', output_dir=to_file_uri(str(movie)), cover_path=to_file_uri(str(cover_file)) if cover else '', nfo_mtime=1, has_plot=True))
    config = {'gallery': {'directories': [{'path': str(source), 'readonly': True, 'output_path': str(output)}], 'path_mappings': {}}, 'scraper': {'external_manager': 'jellyfin'}}
    for module in ('web.routers.showcase', 'web.routers.showcase_plot'):
        monkeypatch.setattr(module + '.get_db_path', lambda: db)
        monkeypatch.setattr(module + '.load_config', lambda: config)
    monkeypatch.setattr('core.readonly_paths.get_db_path', lambda: db)
    from web.app import app
    return TestClient(app), repo, uri, config, movie, target, other


def _invoke(entry, client, repo, uri, config):
    if entry == 'edit':
        return apply_edit(repo, repo.get_by_path(uri), 'maker', {'value': 'Changed'}, config, {})
    if entry == 'title':
        return client.post('/api/showcase/video/title', json={'file_path': uri, 'title': 'Changed'}).json()
    if entry == 'read':
        return client.get('/api/showcase/video/plot', params={'file_path': uri}).json()
    if entry == 'plot':
        return client.post('/api/showcase/video/plot', json={'file_path': uri, 'plot': 'Changed'}).json()
    return apply_user_tags(repo, uri, '', config, add=['Changed'], remove=[])


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('entry,variant', [(e, 'normal') for e in ('edit', 'title', 'read', 'plot', 'tags')] + [('tags', 'apple'), ('edit', 'ambiguous'), ('tags', 'ambiguous')])
def test_two_sets_five_entrypoints(tmp_path, monkeypatch, entry, variant):
    client, repo, uri, config, movie, target, other = _env(tmp_path, monkeypatch, cover=variant != 'ambiguous')
    if variant == 'apple':
        (movie / '._a.nfo').write_bytes(b'apple')
    before = _sha(other)
    result = _invoke(entry, client, repo, uri, config)
    if variant == 'ambiguous':
        if entry == 'tags':
            assert result.readonly_no_output and repo.get_by_path(uri).user_tags == ['Changed']
        else:
            assert result['error'] == 'nfo_ambiguous'
    elif entry == 'tags':
        assert result.nfo_updated and b'Changed' in target.read_bytes()
    else:
        assert result['success'], result
        if entry == 'read':
            assert result['plot'] == 'Original plot'
        else:
            assert b'Changed' in target.read_bytes()
    assert _sha(other) == before


@pytest.mark.parametrize('link', ['directory', 'file'])
@pytest.mark.parametrize('entry', ['edit', 'title', 'read', 'plot', 'tags'])
def test_link_outside_zero_write(tmp_path, monkeypatch, link, entry):
    client, repo, uri, config, movie, target, _ = _env(tmp_path, monkeypatch, link=link, cover=False)
    before = _sha(target)
    result = _invoke(entry, client, repo, uri, config)
    if entry == 'tags':
        assert result.readonly_no_output and repo.get_by_path(uri).user_tags == ['Changed']
    else:
        assert result['error'] == 'nfo_link_outside'
        if entry in ('title', 'read', 'plot'):
            assert result['message']
    assert _sha(target) == before
