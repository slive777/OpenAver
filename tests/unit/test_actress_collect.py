import pytest

import core.actress_collect as collect
from core.database.actress import Actress, ActressRepository
from core.database.alias import AliasRepository
from core.database.connection import init_db


@pytest.fixture
def context(tmp_path, monkeypatch):
    db = tmp_path / 'test.db'
    init_db(db)
    repo = ActressRepository(db)
    monkeypatch.setattr(collect, 'ActressRepository', lambda: repo, raising=False)
    monkeypatch.setattr(collect, 'AliasRepository', lambda: AliasRepository(db), raising=False)
    monkeypatch.setattr(collect, 'get_local_photo_path', lambda name: (tmp_path / name) if (tmp_path / name).exists() else None, raising=False)
    monkeypatch.setattr(collect, 'invalidate_actress', lambda name: None, raising=False)
    def download(name, url, source):
        (tmp_path / name).write_bytes(b'photo')
        return True
    monkeypatch.setattr(collect, 'download_actress_photo', download, raising=False)
    return repo, tmp_path


def test_existing_row_custom_fields_untouched(context):
    repo, _ = context
    repo.save(Actress(name='primary', tags=['mine'], nickname='mine'))
    outcome = collect.auto_collect_actress('old', fetch=lambda name: collect.CollectedProfile(name='primary', aliases=['old']))
    assert outcome.status == 'no_data'
    assert repo.get_by_name('primary').tags == ['mine']
    assert repo.get_by_name('primary').nickname == 'mine'
    assert len(repo.get_all()) == 1


def test_existing_with_photo_no_fetch(context, monkeypatch):
    repo, path = context
    repo.save(Actress(name='primary', tags=['mine'], nickname='mine'))
    before = repo.get_by_name('primary')
    (path / 'primary').write_bytes(b'photo')
    def forbidden(*args):
        pytest.fail('unexpected network call')
    monkeypatch.setattr(collect, 'download_actress_photo', forbidden)
    assert collect.auto_collect_actress('primary', fetch=forbidden).status == 'existing_with_photo'
    (path / 'primary').unlink()
    assert collect.auto_collect_actress('primary', fetch=lambda name: None).status == 'no_data'
    assert repo.get_by_name('primary') == before
    def download(name, url, source):
        (path / name).write_bytes(b'photo')
        return True
    monkeypatch.setattr(collect, 'download_actress_photo', download)
    result = collect.auto_collect_actress('primary', fetch=lambda name: collect.CollectedProfile(name='primary', photo_url='photo', photo_source='wiki'))
    assert result.status == 'photo_added'
    assert (path / 'primary').exists()
    after = repo.get_by_name('primary')
    assert after.photo_source == 'wiki'
    before.photo_source = after.photo_source
    before.updated_at = after.updated_at
    assert after == before
    assert len(repo.get_all()) == 1


def test_no_data_creates_no_card(context):
    repo, _ = context
    assert collect.auto_collect_actress('unknown', fetch=lambda name: None).status == 'no_data'
    assert repo.get_all() == []
