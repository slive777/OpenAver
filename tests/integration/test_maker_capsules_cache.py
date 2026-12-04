"""test_maker_capsules_cache.py — 片商膠囊片單快取（TASK-213c-T2）。"""
import datetime

import pytest

from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri
from core.search_providers.relay import MakerCapsulePolicy

import web.routers.search as search

TODAY = datetime.date(2026, 10, 21)
CAPS = "/api/search/maker-capsules"


@pytest.fixture(autouse=True)
def _clear_titles_cache(monkeypatch):
    monkeypatch.setattr("web.routers.search._titles_cache", None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    db = tmp_path / "t.db"
    init_db(db)
    monkeypatch.setattr("web.routers.search.get_db_path", lambda: db)
    monkeypatch.setattr("web.routers.search._today", lambda: TODAY)
    monkeypatch.setattr("web.routers.search.maker_capsule_policy", lambda: MakerCapsulePolicy(True, True))
    monkeypatch.setattr(
        "web.routers.search.get_configured_gallery_dirs",
        lambda cfg: ({to_file_uri(str(video_dir), {})}, {}),
    )
    return type("Env", (), {"db": db, "dir": video_dir, "tmp": tmp_path})()


def add_videos(env, rows):
    VideoRepository(env.db).upsert_batch([
        Video(path=to_file_uri(str(env.dir / fn), {}), number=num, title=num, maker=maker,
              release_date=date, size_bytes=1, mtime=1.0)
        for fn, num, maker, date in rows
    ])


def add_new_maker(env):
    add_videos(env, [("N-001.mp4", "NNN-001", "NewMaker", "2026-03-05")])


def caps(client):
    r = client.get(CAPS)
    assert r.status_code == 200
    return r.json()


def by_maker(data):
    return {m["maker"]: m for m in data["makers"]}


def test_new_video_shows_up_in_next_capsules(client, env, monkeypatch):
    monkeypatch.setattr("web.routers.search.compute_db_fingerprint", lambda p: ())
    add_videos(env, [("S-001.mp4", "SSS-001", "Seed", "2026-03-05")])
    first = caps(client)
    assert caps(client) == first
    add_new_maker(env)
    third = caps(client)
    assert by_maker(third)["Seed"]["total"] == 1
    assert "NewMaker" in by_maker(third)


def test_changed_gallery_dirs_refresh_capsules(client, env, monkeypatch):
    add_videos(env, [("S-001.mp4", "SSS-001", "Seed", "2026-03-05")])
    assert "Seed" in by_maker(caps(client))
    elsewhere = env.tmp / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setattr(
        "web.routers.search.get_configured_gallery_dirs",
        lambda cfg: ({to_file_uri(str(elsewhere), {})}, {}),
    )
    assert caps(client)["makers"] == []


def test_next_year_recounts_since_and_recent(client, env, monkeypatch):
    add_videos(env, [("S-001.mp4", "SSS-001", "Seed", "2026-03-05")])
    first = caps(client)
    assert first["since"] == "2025-10-21"
    assert by_maker(first)["Seed"] == {"maker": "Seed", "total": 1, "recent": 1}
    monkeypatch.setattr("web.routers.search._today", lambda: datetime.date(2027, 10, 21))
    second = caps(client)
    assert second["since"] == "2026-10-21"
    assert by_maker(second)["Seed"] == {"maker": "Seed", "total": 1, "recent": 0}


def test_write_during_compute_visible_on_next_request(client, env, monkeypatch):
    add_videos(env, [("S-001.mp4", "SSS-001", "Seed", "2026-03-05")])
    orig = search.logical_title_firsts

    def spy(rows, dirs, mappings, tier_of=None):
        out = orig(rows, dirs, mappings, tier_of=tier_of)
        add_new_maker(env)
        return out

    monkeypatch.setattr("web.routers.search.logical_title_firsts", spy)
    assert "NewMaker" not in by_maker(caps(client))
    assert "NewMaker" in by_maker(caps(client))
