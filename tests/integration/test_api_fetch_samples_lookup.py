"""Integration tests for TASK-233b-T1: fetch-samples lookup & reason reporting."""
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock

import pytest
from fastapi.testclient import TestClient

import core.scraper as sc
from core.config import mutate_config
from core.database import VideoRepository
from core.path_utils import to_file_uri
from core.scrapers.errors import SourceParseEmpty, SourceUnreachable
from core.scrapers.models import Video


pytestmark = pytest.mark.usefixtures("app_sandbox")


@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


def _setup_sources(monkeypatch, sources, behaviors):
    """把 core.scraper 上指定來源鏈的全部爬蟲類別換成假類別，避免連到外站。"""
    monkeypatch.setattr(sc, "load_config", lambda: {})
    monkeypatch.setattr(sc, "is_uncensored_mode_effective", lambda config: False)
    monkeypatch.setattr(sc, "get_javbus_lang", lambda: "ja")
    monkeypatch.setattr(sc, "is_uncensored_route", lambda target: False)
    monkeypatch.setattr(sc.metatube_state, "routing_availability_map", lambda: {})
    monkeypatch.setattr(type(sc.metatube_state), "is_connected", PropertyMock(return_value=False))
    monkeypatch.setattr(sc, "get_enabled_source_ids", lambda availability_map=None: list(sources))

    class_map = {
        "dmm": "DMMScraper",
        "javbus": "JavBusScraper",
        "jav321": "JAV321Scraper",
        "javdb": "JavDBScraper",
    }

    def _make_fake(behavior):
        class FakeSource:
            def __init__(self, *args, **kwargs):
                pass

            def search(self, term):
                if isinstance(behavior, BaseException):
                    raise behavior
                if callable(behavior):
                    return behavior(term)
                return behavior

        return FakeSource

    for sid, cls_name in class_map.items():
        monkeypatch.setattr(sc, cls_name, _make_fake(behaviors.get(sid)))


def _setup_writable(tmp_path, monkeypatch, mocker, number="SONE-205"):
    folder = tmp_path / "lib"
    folder.mkdir()
    mutate_config(lambda config: config["gallery"].update(directories=[{"path": str(folder)}]))
    video = folder / f"{number}.mp4"
    video.write_bytes(b"fake")
    from web.app import app
    assert '"type": "done"' in TestClient(app).get("/api/gallery/generate").text
    assert VideoRepository().get_by_path(to_file_uri(str(video))) is not None
    config = {"search": {}, "scraper": {}, "gallery": {"path_mappings": {}, "directories": []}}
    mocker.patch("web.routers.scraper.load_config", return_value=config)
    return to_file_uri(str(video))


def _setup_readonly(tmp_path, mocker, number="SONE-205", written_count=0):
    source = MagicMock()
    source.path = str(tmp_path)
    config = {
        "gallery": {"directories": [{"path": str(tmp_path), "readonly": True}], "path_mappings": {}},
        "search": {},
        "scraper": {},
    }
    mocker.patch("web.routers.scraper.load_config", return_value=config)
    mocker.patch("web.routers.scraper.resolve_owning_output_root", return_value=(source, "/out/ro", "file:///out/ro"))
    mocker.patch(
        "web.routers.scraper._produce_one",
        return_value=(
            Path(f"/out/ro/{number}"),
            {"cover_fs": "", "sample_fs": ["image"] * written_count, "nfo_mtime": 1.0},
        ),
    )
    mocker.patch("web.routers.scraper.VideoRepository")
    mocker.patch("web.routers.scraper.os.path.exists", return_value=True)
    return str(tmp_path / f"{number}.mp4")


def _post_fetch_samples(client, file_path, number="SONE-205"):
    resp = client.post("/api/scraper/fetch-samples", json={"file_path": file_path, "number": number})
    assert resp.status_code == 200
    return resp.json()


@pytest.mark.parametrize(
    "readonly,sources,behaviors",
    [
        (False, ["dmm", "jav321"], {"dmm": SourceUnreachable("offline"), "jav321": None}),
        (False, ["javbus"], {"javbus": TimeoutError("timeout")}),
        (True, ["javbus"], {"javbus": TimeoutError("timeout")}),
    ],
)
def test_unreachable_source_reports_unreachable(
    client, tmp_path, monkeypatch, mocker, readonly, sources, behaviors
):
    file_path = _setup_readonly(tmp_path, mocker) if readonly else _setup_writable(tmp_path, monkeypatch, mocker)
    _setup_sources(monkeypatch, sources, behaviors)

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is False
    assert data["lookup"] == "unreachable"


@pytest.mark.parametrize(
    "readonly,behavior,expect_success,expect_reason,expect_lookup",
    [
        (False, lambda term: Video(number=term, title="t", source="dmm", sample_images=[]), True, "not_found", None),
        (True, lambda term: Video(number=term, title="t", source="dmm", sample_images=[]), True, "not_found", None),
        (False, ValueError("boom"), False, None, "unknown"),
        (False, SourceParseEmpty("empty"), False, None, "unknown"),
        (False, None, False, None, "empty"),
    ],
)
def test_no_samples_is_not_reported_as_unreachable(
    client, tmp_path, monkeypatch, mocker, readonly, behavior, expect_success, expect_reason, expect_lookup
):
    file_path = _setup_readonly(tmp_path, mocker) if readonly else _setup_writable(tmp_path, monkeypatch, mocker)
    _setup_sources(monkeypatch, ["dmm"], {"dmm": behavior})

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is expect_success
    assert data["reason"] == expect_reason
    assert data["lookup"] == expect_lookup


@pytest.mark.parametrize("readonly", [False, True])
def test_nothing_landed_reports_error(client, tmp_path, monkeypatch, mocker, readonly):
    if readonly:
        file_path = _setup_readonly(tmp_path, mocker, written_count=0)
    else:
        file_path = _setup_writable(tmp_path, monkeypatch, mocker)
        mocker.patch("core.enricher.download_image", return_value=False)

    _setup_sources(
        monkeypatch,
        ["dmm"],
        {"dmm": lambda term: Video(number=term, title="t", source="dmm", sample_images=["https://example.com/1.jpg"])},
    )

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is True
    assert data["reason"] == "error"
    assert data["extrafanart_written"] == 0
