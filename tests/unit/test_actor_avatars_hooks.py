"""寫完 NFO 之後替 Emby／Kodi 放女優照片：三條寫入路都真的跑。"""
from pathlib import Path
from unittest.mock import Mock

import pytest

from core import actor_avatars, organizer
from core.database import Actress, ActressRepository
from core.scrapers.models import Actress as ActressName
from core.scrapers.models import Video as ScrapedVideo


def _cfg(**changes):
    return {"actor_avatars": True, "external_manager": "emby", "create_folder": True,
            "folder_layers": ["{num}"], "filename_format": "{num}",
            "download_cover": False, "download_sample_images": False, **changes}


def _meta():
    return {"number": "ABC-123", "title": "Title", "actors": ["Aoi Sora", "Unknown"],
            "tags": [], "maker": "", "date": "", "cover": "", "url": ""}


def _organize(tmp_path, cfg):
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "ABC-123.mp4"
    src.write_bytes(b"video")
    return organizer.organize_file(str(src), _meta(), cfg)


def _enrich(client, sandbox, folder="library", **request):
    """按燈箱的重刮：來源查得到兩位女優，寫出 NFO。回那部片的 NFO 路徑。"""
    movie = sandbox.media / folder / "ABC-123.mp4"
    if not movie.exists():
        sandbox.film(movie)
    sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title="Title", actresses=[ActressName(name=n) for n in _meta()["actors"]]))
    body = client.post("/api/enrich-single", json={
        "file_path": str(movie), "number": "ABC-123", "mode": "refresh_full", "overwrite_existing": True,
        "write_cover": False, **request}).json()
    assert body["success"] is True, body
    return movie.with_suffix(".nfo")


def _readonly_rescrape(client, sandbox, tmp_path):
    source = sandbox.folder("ro", readonly=True, output_path=str(tmp_path / "output"))
    sandbox.film(source / "ABC-123.mp4")
    before = [p.name for p in source.rglob("*")]
    _enrich(client, sandbox, "ro", readonly_action="rescrape")
    assert [p.name for p in source.rglob("*")] == before
    nfo, = (tmp_path / "output").rglob("*.nfo")
    return nfo


def _favorite_with_photo(sandbox, changes=None):
    sandbox.write_config(scraper=_cfg(**(changes or {})))
    photos = sandbox.root / "Gfriends"
    photos.mkdir(exist_ok=True)
    ActressRepository(sandbox.db_path).save(Actress(name="Aoi Sora"))
    (photos / "Aoi Sora.jpg").write_bytes(b"photo")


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
def test_each_write_point_gives_actors_their_photos(client, app_sandbox, tmp_path, entry):
    """三種寫 NFO 的路（整理／重刮／唯讀產生）：收藏過的女優照片放進 .actors，沒照片的排去抓。"""
    _favorite_with_photo(app_sandbox)
    if entry == "organizer":
        result = _organize(app_sandbox.media / "library", _cfg())
        assert result["success"]
        nfo = Path(result["nfo_path"])
    elif entry == "enricher":
        nfo = _enrich(client, app_sandbox)
    else:
        nfo = _readonly_rescrape(client, app_sandbox, tmp_path)
    assert (nfo.parent / ".actors" / "Aoi_Sora.jpg").read_bytes() == b"photo"
    assert [name for kind, name in app_sandbox.jobs if kind == "avatar"] == ["Unknown"]


def test_unwritable_nfo_brings_no_photos(app_sandbox):
    """整理時 NFO 寫不進（唯讀的舊檔）→ 不照舊 NFO 去放照片。"""
    _favorite_with_photo(app_sandbox)
    library = app_sandbox.media / "library"
    old = library / "ABC-123" / "ABC-123.nfo"
    old.parent.mkdir(parents=True)
    old.write_text("<movie><actor><name>Aoi Sora</name></actor></movie>", encoding="utf-8")
    old.chmod(0o444)

    assert _organize(library, _cfg())["nfo_failed"] is True
    assert not list(library.rglob(".actors"))
    assert app_sandbox.jobs == []


def test_hook_exception_never_breaks_write(client, app_sandbox, tmp_path, monkeypatch):
    app_sandbox.write_config(scraper=_cfg())
    def boom(*args):
        raise RuntimeError("avatar failure")
    monkeypatch.setattr(actor_avatars, "emit_actor_avatars", boom)
    assert _organize(app_sandbox.media / "library", _cfg())["success"]
    assert _enrich(client, app_sandbox, "other").exists()
    assert _readonly_rescrape(client, app_sandbox, tmp_path).exists()


def test_create_folder_off_leaves_library_untouched(app_sandbox):
    before = len(ActressRepository(app_sandbox.db_path).get_all())
    result = _organize(app_sandbox.media / "library", _cfg(create_folder=False))
    assert result["success"]
    assert not list((app_sandbox.media / "library").rglob(".actors"))
    assert len(ActressRepository(app_sandbox.db_path).get_all()) == before
