"""
tests/unit/test_actor_avatars.py — TASK-209c-T1：scraper.actor_avatars 生效條件。

- test_avatars_enabled_truth_table：開關／manager／create_folder 維度。
- test_avatars_enabled_emby_layer_rules：Emby folder_layers／folder_format 規則。
- test_old_config_backfills_actor_avatars_on_disk：舊 config 缺 key → load_config 落盤。
"""

import json
import os
import stat

import pytest

import core.config as core_config
from core.actor_avatars import avatars_enabled
from core.config import load_config


def _write_config(path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read_config(path):
    return json.loads(path.read_text(encoding="utf-8"))


_MISSING = object()


def _mk(**kw):
    cfg = {
        "actor_avatars": True,
        "external_manager": "emby",
        "create_folder": True,
        "folder_layers": ["{actor}", "{num}"],
    }
    for key, value in kw.items():
        if value is _MISSING:
            cfg.pop(key, None)
        else:
            cfg[key] = value
    return cfg


def _emby(layers=_MISSING, folder_format=_MISSING):
    cfg = {
        "actor_avatars": True,
        "external_manager": "emby",
        "create_folder": True,
    }
    if layers is not _MISSING:
        cfg["folder_layers"] = layers
    if folder_format is not _MISSING:
        cfg["folder_format"] = folder_format
    return cfg


@pytest.mark.parametrize(
    ("scraper_cfg", "expected"),
    [
        pytest.param(_mk(actor_avatars=False), False, id="switch-off"),
        pytest.param(_mk(actor_avatars="true"), False, id="switch-string-true"),
        pytest.param(_mk(actor_avatars=_MISSING), False, id="switch-missing"),
        pytest.param(_mk(external_manager="jellyfin"), False, id="jellyfin"),
        pytest.param(_mk(external_manager="off"), False, id="manager-off"),
        pytest.param(_mk(external_manager="Emby"), False, id="manager-case"),
        pytest.param(_mk(external_manager="plex"), False, id="manager-unknown"),
        pytest.param(_mk(external_manager=None), False, id="manager-none"),
        pytest.param(_mk(external_manager=_MISSING), False, id="manager-missing"),
        pytest.param(_mk(create_folder=False), False, id="no-create-folder-emby"),
        pytest.param(
            _mk(external_manager="kodi", create_folder=False, folder_layers=["{actor}"]),
            False,
            id="no-create-folder-kodi",
        ),
        pytest.param(_mk(create_folder=_MISSING), False, id="create-folder-missing"),
        pytest.param(_mk(), True, id="emby-compliant"),
        pytest.param(
            _mk(external_manager="kodi", folder_layers=["{actor}"]),
            True,
            id="kodi-actor-only",
        ),
        pytest.param(None, False, id="scraper-none"),
        pytest.param([], False, id="scraper-list"),
        pytest.param("emby", False, id="scraper-str"),
    ],
)
def test_avatars_enabled_truth_table(scraper_cfg, expected):
    assert avatars_enabled(scraper_cfg) is expected


@pytest.mark.parametrize(
    ("scraper_cfg", "expected"),
    [
        pytest.param(_emby(["{actor}"], "{actor}"), False, id="actor-only"),
        pytest.param(_emby(["{actor}", "{num}"]), True, id="actor-num"),
        pytest.param(_emby(["{num}"]), True, id="num-only"),
        pytest.param(_emby(["{maker}", "{num} {title}"]), True, id="maker-num-title"),
        pytest.param(_emby(["{num}", "{actor}"]), False, id="num-then-actor"),
        pytest.param(_emby([], "{actor}/{num}"), True, id="empty-layers-fallback-format"),
        pytest.param(_emby([], "{actor}\\{num}"), True, id="empty-layers-backslash-format"),
        pytest.param(_emby([], ""), False, id="empty-layers-empty-format"),
        pytest.param(_emby([]), False, id="empty-layers-missing-format"),
        pytest.param(_emby(_MISSING, "{actor}/{num}"), True, id="missing-layers-fallback-format"),
        pytest.param(_emby(), False, id="missing-layers-missing-format"),
        pytest.param(_emby("{actor}/{num}", "{actor}/{num}"), False, id="str-layers-no-fallback"),
        pytest.param(_emby({"0": "{num}"}, "{actor}/{num}"), False, id="dict-layers-no-fallback"),
        pytest.param(_emby(None, "{actor}/{num}"), True, id="none-layers-fallback-format"),
        pytest.param(_emby(None, ""), False, id="none-layers-empty-format"),
        pytest.param(_emby(None, 123), False, id="none-layers-non-str-format"),
        pytest.param(_emby(["a", "b", "c", "{num}"]), False, id="fourth-layer-dead"),
        pytest.param(_emby(["", "  ", "{num}"]), True, id="blank-layers-filtered"),
        pytest.param(_emby(["  {actor} ", " {num} "]), True, id="layers-stripped"),
        pytest.param(_emby([123, "{num}"]), False, id="non-str-layer"),
    ],
)
def test_avatars_enabled_emby_layer_rules(scraper_cfg, expected):
    assert avatars_enabled(scraper_cfg) is expected


def test_old_config_backfills_actor_avatars_on_disk(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    _write_config(
        config_path,
        {
            "scraper": {
                "create_folder": True,
                "folder_layers": ["{actor}"],
                "folder_format": "{actor}",
                "download_cover": True,
                "external_manager": "emby",
            }
        },
    )
    monkeypatch.setattr(core_config, "CONFIG_PATH", config_path)
    monkeypatch.setattr(core_config, "CONFIG_DEFAULT_PATH", tmp_path / "config.default.json")

    result = load_config()

    assert result["scraper"]["actor_avatars"] is False
    persisted = _read_config(config_path)
    assert persisted["scraper"]["actor_avatars"] is False


# ---------------------------------------------------------------------------
# TASK-209c-T3：頭像檔案側（檔名、轉檔、不覆蓋、原子、別名找照片）
# ---------------------------------------------------------------------------

from PIL import Image as _Img

from core.actor_avatars import AvatarJob, emit_actor_avatars, write_avatar_jpg
from core.database import Actress, ActressRepository, AliasRepository, init_db
from core.organizer import sanitize_filename


@pytest.fixture
def _t3_env(tmp_path, monkeypatch):
    db_path = tmp_path / "t3.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)
    photo_dir = tmp_path / "Gfriends"
    photo_dir.mkdir()
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", photo_dir)
    movie_dir = tmp_path / "movie"
    movie_dir.mkdir()
    return {"db": db_path, "photos": photo_dir, "movie": movie_dir}


def _t3_photo(photo_dir, name, ext, color):
    dest = photo_dir / f"{sanitize_filename(name)}.{ext}"
    _Img.new("RGB", (32, 32), color).save(dest, {"webp": "WEBP", "png": "PNG", "jpg": "JPEG"}[ext])
    return dest


def _t3_nfo(movie_dir, names):
    actors = "".join(f"<actor><name>{n}</name></actor>" for n in names)
    nfo = movie_dir / "movie.nfo"
    nfo.write_text(f'<?xml version="1.0" encoding="utf-8"?><movie>{actors}</movie>', encoding="utf-8")
    return str(nfo)


def _t3_rgb(path):
    with _Img.open(path) as img:
        assert img.format == "JPEG"
        return img.convert("RGB").getpixel((8, 8))


def test_emit_writes_underscore_jpg_for_favorite_and_alias_and_returns_pending(_t3_env):
    db = _t3_env["db"]
    ActressRepository(db).save(Actress(name="Aoi Sora"))
    ActressRepository(db).save(Actress(name="New Name"))
    AliasRepository(db).add(primary_name="New Name", aliases=["Old Name"])
    _t3_photo(_t3_env["photos"], "Aoi Sora", "webp", (255, 0, 0))
    _t3_photo(_t3_env["photos"], "New Name", "png", (0, 0, 255))
    before = len(ActressRepository(db).get_all())
    jobs = emit_actor_avatars(_t3_nfo(_t3_env["movie"], ["Aoi Sora", "Old Name", "No Body"]), _mk())
    actors = _t3_env["movie"] / ".actors"
    assert jobs == [AvatarJob(name="No Body", dest_dir=str(actors), filename="No_Body.jpg")]
    assert sorted(p.name for p in actors.iterdir()) == ["Aoi_Sora.jpg", "Old_Name.jpg"]
    r, g, b = _t3_rgb(actors / "Aoi_Sora.jpg")
    assert r > 200 and g < 110 and b < 110
    r, g, b = _t3_rgb(actors / "Old_Name.jpg")
    assert b > 200 and r < 110 and g < 110
    assert len(ActressRepository(db).get_all()) == before


def test_existing_same_name_file_never_touched(_t3_env):
    db = _t3_env["db"]
    ActressRepository(db).save(Actress(name="Aoi Sora"))
    photo = _t3_photo(_t3_env["photos"], "Aoi Sora", "webp", (255, 0, 0))
    actors = _t3_env["movie"] / ".actors"
    actors.mkdir()
    preset = actors / "AOI_SORA.JPG"
    _Img.new("RGB", (32, 32), (0, 200, 0)).save(preset, "JPEG")
    content, mtime = preset.read_bytes(), preset.stat().st_mtime_ns
    assert write_avatar_jpg(str(photo), str(actors), "Aoi_Sora.jpg") is False
    assert emit_actor_avatars(_t3_nfo(_t3_env["movie"], ["Aoi Sora"]), _mk()) == []
    assert preset.read_bytes() == content
    assert preset.stat().st_mtime_ns == mtime
    assert [p.name for p in actors.iterdir()] == ["AOI_SORA.JPG"]


def test_failed_conversion_leaves_no_partial_or_temp_file(_t3_env):
    db = _t3_env["db"]
    ActressRepository(db).save(Actress(name="Bad Name"))
    ActressRepository(db).save(Actress(name="Good Name"))
    _t3_photo(_t3_env["photos"], "Good Name", "jpg", (0, 0, 255))
    whole = _t3_photo(_t3_env["photos"], "Bad Name", "png", (255, 0, 0)).read_bytes()
    (_t3_env["photos"] / "Bad Name.png").write_bytes(whole[:60])
    actors = _t3_env["movie"] / ".actors"
    actors.mkdir()
    with pytest.raises(OSError):
        write_avatar_jpg(str(_t3_env["photos"] / "Bad Name.png"), str(actors), "Bad_Name.jpg")
    assert list(actors.iterdir()) == []
    assert emit_actor_avatars(_t3_nfo(_t3_env["movie"], ["Bad Name", "Good Name"]), _mk()) == []
    assert [p.name for p in actors.iterdir()] == ["Good_Name.jpg"]
    assert not list(actors.glob("*.tmp"))
    r, g, b = _t3_rgb(actors / "Good_Name.jpg")
    assert b > 200 and r < 110 and g < 110


def test_disabled_returns_empty_before_touching_anything(_t3_env, monkeypatch):
    import core.actor_avatars as avatars

    def _boom(name):
        raise AssertionError("resolve must not run when disabled")

    monkeypatch.setattr(avatars, "resolve_favorite_photo", _boom)
    assert avatars.emit_actor_avatars(_t3_nfo(_t3_env["movie"], ["Aoi Sora"]), _mk(actor_avatars=False)) == []
    assert not (_t3_env["movie"] / ".actors").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
@pytest.mark.parametrize("ext", ["jpg", "png"])
def test_avatar_file_mode_follows_umask(tmp_path, ext):
    src = _t3_photo(tmp_path, "actor", ext, (255, 0, 0))
    dest_dir = tmp_path / ".actors"
    dest = dest_dir / "actor.jpg"
    old = os.umask(0o002)
    try:
        assert write_avatar_jpg(src, str(dest_dir), dest.name)
        assert stat.S_IMODE(os.stat(dest).st_mode) == 0o666 & ~0o002
    finally:
        os.umask(old)
