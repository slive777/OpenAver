"""Hook integration needs real filesystem and DB setup for the three write paths."""
from pathlib import Path
from unittest.mock import Mock
import os

import pytest

from core import actor_avatars, enricher, organizer, readonly_assets, readonly_paths
from core.database import Actress, ActressRepository, init_db


def _cfg(**changes):
    return {"actor_avatars": True, "external_manager": "emby", "create_folder": True,
            "folder_layers": ["{num}"], "filename_format": "{num}",
            "download_cover": False, "download_sample_images": False, **changes}


def _meta():
    return {"number": "ABC-123", "title": "Title", "actors": ["Aoi Sora", "Unknown"],
            "tags": [], "maker": "", "date": "", "cover": "", "url": ""}


def _organize(tmp_path, cfg):
    tmp_path.mkdir(exist_ok=True)
    src = tmp_path / "ABC-123.mp4"
    src.write_bytes(b"video")
    return organizer.organize_file(str(src), _meta(), cfg)


def _readonly(tmp_path, cfg):
    source = tmp_path / "source"
    source.mkdir(exist_ok=True)
    src = source / "ABC-123.mp4"
    src.write_bytes(b"video")
    before = list(os.walk(source))
    meta = _meta()
    out = tmp_path / "output"
    result = readonly_assets._write_movie_assets(str(out), meta,
        readonly_paths._format_data(meta, str(src), cfg), str(src), cfg, cover_strategy=("none",))
    assert list(os.walk(source)) == before
    return result, out


def _enrich(tmp_path):
    return enricher._write_nfo(str(tmp_path / "ABC-123.mp4"), "ABC-123",
        {"title": "Title", "actresses": ["Aoi Sora", "Unknown"]}, True, True, False,
        user_tags=[], external_manager="emby")


def test_disabled_state_short_circuits_before_any_repository(tmp_path, monkeypatch):
    import core.database as db
    import core.actor_avatar_queue as queue
    def boom(*args, **kwargs):
        raise AssertionError("disabled hook touched repository or queue")
    guards = [Mock(side_effect=boom) for _ in range(4)]
    monkeypatch.setattr(db, "ActressRepository", guards[0])
    monkeypatch.setattr(db, "AliasRepository", guards[1])
    monkeypatch.setattr(queue, "submit", guards[2])
    monkeypatch.setattr(actor_avatars, "emit_actor_avatars", guards[3])
    for cfg in (_cfg(actor_avatars=False), _cfg(external_manager="jellyfin"), _cfg(create_folder=False)):
        actor_avatars.on_nfo_written(str(tmp_path / "missing.nfo"), cfg)
    for guard in guards:
        guard.assert_not_called()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("entry", ["organizer", "enricher", "readonly"])
def test_each_write_point_calls_hook_with_written_nfo(tmp_path, monkeypatch, entry):
    import core.actor_avatar_queue as queue
    import core.config as config
    db_path = tmp_path / "test.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", photos)
    ActressRepository(db_path).save(Actress(name="Aoi Sora"))
    (photos / "Aoi Sora.jpg").write_bytes(b"photo")
    jobs = Mock()
    monkeypatch.setattr(queue, "submit", jobs)
    monkeypatch.setattr(config, "load_config", lambda: {"scraper": _cfg()})
    real = actor_avatars.on_nfo_written
    hook = Mock(wraps=real)
    monkeypatch.setattr(actor_avatars, "on_nfo_written", hook)
    if entry == "organizer":
        result = _organize(tmp_path / "library", _cfg())
        assert result["success"]
        nfo = Path(result["nfo_path"])
    elif entry == "enricher":
        assert _enrich(tmp_path)
        nfo = tmp_path / "ABC-123.nfo"
    else:
        _, out = _readonly(tmp_path, _cfg())
        nfo, = out.glob("*.nfo")
    hook.assert_called_once()
    assert hook.call_args.args[0] == str(nfo)
    assert (nfo.parent / ".actors" / "Aoi_Sora.jpg").read_bytes() == b"photo"
    assert [job.name for job in jobs.call_args.args[0]] == ["Unknown"]


def test_generate_nfo_false_means_no_hook(tmp_path, monkeypatch):
    hook = Mock()
    monkeypatch.setattr(actor_avatars, "on_nfo_written", hook)
    monkeypatch.setattr(organizer, "generate_nfo", lambda **kwargs: False)
    assert not _organize(tmp_path / "library", _cfg())["nfo_path"]
    monkeypatch.setattr(enricher, "generate_nfo", lambda **kwargs: False)
    assert _enrich(tmp_path)
    hook.assert_not_called()


def test_hook_exception_never_breaks_write(tmp_path, monkeypatch):
    import core.config as config
    monkeypatch.setattr(config, "load_config", lambda: {"scraper": _cfg()})
    def boom(*args):
        raise RuntimeError("avatar failure")
    monkeypatch.setattr(actor_avatars, "emit_actor_avatars", boom)
    assert _organize(tmp_path / "library", _cfg())["success"]
    assert _enrich(tmp_path)
    result, out = _readonly(tmp_path, _cfg())
    assert isinstance(result, dict) and list(out.glob("*.nfo"))


def test_create_folder_off_leaves_library_untouched(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)
    before = len(ActressRepository(db_path).get_all())
    result = _organize(tmp_path / "library", _cfg(create_folder=False))
    assert result["success"]
    assert not list((tmp_path / "library").rglob(".actors"))
    assert len(ActressRepository(db_path).get_all()) == before
