"""Integration tests for confirmed folder removal."""
import json

import pytest
from fastapi.testclient import TestClient

from core.config import iter_gallery_sources
from core.database import Video, VideoRepository, init_db
from core.folder_forget import compute_sources_hash
from core.generate_state import mark_generate_active, mark_generate_done
from core.path_utils import to_file_uri


@pytest.fixture
def setup_forget(tmp_path, monkeypatch, isolate_secret_store):
    import core.database.connection as connection
    from web.app import app

    config = tmp_path / "config.json"
    defaults = tmp_path / "default.json"
    defaults.write_text("{}")
    monkeypatch.setattr("core.config.CONFIG_PATH", config)
    monkeypatch.setattr("core.config.CONFIG_DEFAULT_PATH", defaults)
    db = tmp_path / "videos.db"
    monkeypatch.setattr(connection, "get_db_path", lambda: db)
    monkeypatch.setattr("core.folder_forget.get_db_path", lambda: db)
    init_db(db)
    repo = VideoRepository(db)
    source = str(tmp_path / "media")
    repo.upsert(Video(path=to_file_uri(source + "/movie.mp4")))
    data = {"gallery": {"directories": [{"path": source, "readonly": False}], "path_mappings": {}},
            "scraper": {"external_manager": "off"}}
    config.write_text(json.dumps(data))
    from core.config import load_config
    load_config()
    expect = {"sources_hash": compute_sources_hash(iter_gallery_sources(data["gallery"]), {}, "off"),
              "external_manager": "off"}
    return app, source, expect, repo, config


@pytest.mark.parametrize("case", ["generate_in_progress"], ids=lambda case: case)
def test_forget_refused_while_busy(setup_forget, case):
    app, source, expect, repo, config = setup_forget
    payload = {"path": source, "action": "remove", "expect": expect}
    before = config.read_bytes()
    token = object()
    with TestClient(app) as client:
        mark_generate_active(token)
        try:
            result = client.post("/api/gallery/forget-source", json=payload).json()
            assert result["reason"] == case
            assert repo.count() == 1 and config.read_bytes() == before
        finally:
            mark_generate_done(token)
        result = client.post("/api/gallery/forget-source", json=payload).json()
        assert result["success"] and result["deleted_cards"] == 1
        assert result["removed_output"] is False and result["kept_output"] is None
        assert client.get("/api/config").json()["data"]["gallery"]["directories"] == []


@pytest.mark.parametrize("reason", ["generate_in_progress", "switch_in_progress", "config_save_in_progress"])
def test_switch_refusal_reasons(setup_forget, reason):
    from core.generate_state import (
        end_config_save, end_switch, try_begin_config_save, try_begin_switch,
    )
    app, source, expect, repo, config = setup_forget
    payload = {"external_manager": "jellyfin", "expect": {
        "sources_hash": expect["sources_hash"], "from_mode": "off", "readonly_sources": []}}
    token = object()
    before = config.read_bytes()
    with TestClient(app) as client:
        if reason == "generate_in_progress":
            mark_generate_active(token)
            release = lambda: mark_generate_done(token)
        elif reason == "switch_in_progress":
            assert try_begin_switch() is None
            release = end_switch
        else:
            assert try_begin_config_save(token) is None
            release = lambda: end_config_save(token)
        try:
            result = client.post("/api/config/switch-external-manager", json=payload).json()
            assert result["reason"] == reason
            assert repo.count() == 1 and config.read_bytes() == before
        finally:
            release()


def test_unconfigured_source_is_noop(setup_forget):
    app, source, expect, repo, config = setup_forget
    before = config.read_bytes()
    with TestClient(app) as client:
        response = client.post("/api/gallery/forget-source", json={
            "path": source + "-new", "action": "remove", "expect": expect,
        })
        assert response.json() == {"success": True, "forgotten": False}
        assert config.read_bytes() == before and repo.count() == 1


def test_stale_source_refused(setup_forget):
    app, source, expect, repo, config = setup_forget
    expect["sources_hash"] = "outdated"
    before = config.read_bytes()
    with TestClient(app) as client:
        result = client.post("/api/gallery/forget-source", json={
            "path": source, "action": "remove", "expect": expect,
        }).json()
        assert result["reason"] == "stale_scope"
        assert config.read_bytes() == before and repo.count() == 1


def test_readonly_toggle_updates_saved_source(setup_forget):
    app, source, expect, repo, config = setup_forget
    with TestClient(app) as client:
        result = client.post("/api/gallery/forget-source", json={
            "path": source, "action": "readonly_on", "expect": expect,
        }).json()
        assert result["success"] and result["deleted_cards"] == 1
        assert result["directories"][0]["readonly"] is True
        saved = json.loads(config.read_text())
        gallery = saved["gallery"]
        next_expect = {"sources_hash": compute_sources_hash(iter_gallery_sources(gallery),
                       gallery.get("path_mappings", {}), "off"), "external_manager": "off"}
        result = client.post("/api/gallery/forget-source", json={
            "path": source, "action": "readonly_off", "expect": next_expect,
        }).json()
        assert result["success"] and result["directories"][0]["readonly"] is False
