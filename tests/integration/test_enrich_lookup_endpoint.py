import pytest

import core.scraper as scraper
from core.database import VideoRepository, init_db
from core.path_utils import to_file_uri

pytestmark = pytest.mark.usefixtures("isolate_reconcile_db")


@pytest.fixture
def endpoint_setup(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    video = src / "SONE-205.mp4"
    video.write_bytes(b"video")
    db = tmp_path / "test.db"
    init_db(db)
    monkeypatch.setattr("core.readonly_paths.get_db_path", lambda: db)
    monkeypatch.setattr("web.routers.scraper.VideoRepository", lambda: VideoRepository(db))
    monkeypatch.setattr("core.enricher.VideoRepository", lambda: VideoRepository(db))
    monkeypatch.setattr(scraper, "load_config", lambda: {})
    monkeypatch.setattr(scraper, "is_uncensored_mode_effective", lambda config: False)
    monkeypatch.setattr(scraper, "get_javbus_lang", lambda: "ja")
    monkeypatch.setattr(scraper, "is_uncensored_route", lambda target: False)
    monkeypatch.setattr(scraper.metatube_state, "routing_availability_map", lambda: {})
    monkeypatch.setattr(type(scraper.metatube_state), "is_connected", property(lambda self: False))
    monkeypatch.setattr(scraper, "get_enabled_source_ids", lambda availability_map=None: ["dmm"])

    class Fake:
        def search(self, number):
            return None

    monkeypatch.setattr(scraper, "DMMScraper", Fake)

    def configure(readonly):
        config = {"gallery": {"directories": [{"path": str(src), "readonly": readonly}],
                              "path_mappings": {}},
                  "scraper": {"external_manager": "off"}, "search": {"proxy_url": ""}}
        monkeypatch.setattr("web.routers.scraper.load_config", lambda: config)
        return {"file_path": to_file_uri(str(video)), "number": "SONE-205"}

    return configure


@pytest.mark.parametrize("action", ["ingest", "rescrape"])
def test_readonly_source_not_found_reports_lookup_empty(client, endpoint_setup, action):
    payload = endpoint_setup(True)
    payload["readonly_action"] = action
    response = client.post("/api/enrich-single", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["reason"] == "not_found"
    assert data["lookup"] == "empty"


def test_normal_source_not_found_reports_lookup_empty(client, endpoint_setup):
    response = client.post("/api/enrich-single", json=endpoint_setup(False))
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["reason"] == "not_found"
    assert data["lookup"] == "empty"
