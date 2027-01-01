"""Integration tests for TASK-233a-T1: single-card folder gate for fetch_samples & enrich_single."""
import pytest
from fastapi.testclient import TestClient

from _app_sandbox import jpeg
from core.database import VideoRepository
from core.enricher import enrich_single
from core.path_utils import to_file_uri
from core.scrapers.models import Video



@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


def _update_library():
    from web.app import app
    assert '"type": "done"' in TestClient(app).get("/api/gallery/generate").text


def _setup_folder_env(sandbox, before_files, after_files=()):
    """建立獨立資料夾與 DB；before_files 先掃描，after_files 掃描後才建。"""
    folder = sandbox.folder()

    def _create(spec):
        stem, nfo_num = spec if isinstance(spec, tuple) else (spec, None)
        nfo = f"<num>{nfo_num}</num><title>t</title>" if nfo_num else None
        sandbox.film(folder / f"{stem}.mp4", nfo=nfo)

    for spec in before_files:
        _create(spec)
    _update_library()
    for spec in before_files:
        stem = spec[0] if isinstance(spec, tuple) else spec
        assert sandbox.repo().get_by_path(to_file_uri(str(folder / f"{stem}.mp4"))) is not None
    for spec in after_files:
        _create(spec)

    return folder


def _sources_with_samples(sandbox, number):
    """javbus 查得到、給兩張劇照；回傳「實際向圖床要過的網址」清單。"""
    sandbox.sources(javbus=lambda n: Video(
        number=number, title="Test Title", source="javbus",
        sample_images=["https://example.com/1.jpg", "https://example.com/2.jpg"]))
    requested = []
    sandbox.images(lambda url: requested.append(url) or jpeg())
    return requested


@pytest.mark.parametrize(
    "before_files,after_files,target_stem,number",
    [
        (["IPX-123-cd1", "IPX-123-cd2", "IPX-123-4k"], [], "IPX-123-cd1", "IPX-123"),
        ([("合集-cd1", "IPX-123"), "合集-cd2"], [], "合集-cd2", "IPX-123"),
        (["IPX-123-cd1"], ["IPX-123-cd2"], "IPX-123-cd2", "IPX-123"),
    ],
)
def test_same_work_folder_downloads_and_updates_every_version(
    client, app_sandbox, before_files, after_files, target_stem, number
):
    folder = _setup_folder_env(app_sandbox, before_files, after_files)
    _sources_with_samples(app_sandbox, number)

    resp = client.post(
        "/api/scraper/fetch-samples",
        json={
            "file_path": to_file_uri(str(folder / f"{target_stem}.mp4")),
            "number": number,
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["extrafanart_written"] == 2

    assert (folder / "extrafanart" / "fanart1.jpg").is_file()
    assert (folder / "extrafanart" / "fanart2.jpg").is_file()
    expected_uris = [
        to_file_uri(str(folder / "extrafanart" / "fanart1.jpg")),
        to_file_uri(str(folder / "extrafanart" / "fanart2.jpg")),
    ]
    repo = app_sandbox.repo()
    folder_prefix = to_file_uri(str(folder)) + "/"
    rows = repo.get_by_folder_uri_prefix(folder_prefix)
    assert len(rows) == len(before_files)
    for row in rows:
        assert row.sample_images == expected_uris

    _update_library()
    rows_after = repo.get_by_folder_uri_prefix(folder_prefix)
    assert len(rows_after) == len(before_files) + len(after_files)
    for row in rows_after:
        assert row.sample_images == expected_uris


@pytest.mark.parametrize(
    "before_files,after_files,target_stem,number,expected_count",
    [
        (["SONE-205", "家庭錄影"], [], "SONE-205", "SONE-205", 2),
        (["movie-cd1", "movie-cd2"], [], "movie-cd1", "SONE-205", 2),
        (["SSIS-001"], ["SONE-205"], "SONE-205", "SONE-205", 1),
        ([("合集-cd1", "IPX-123")], [("合集-cd2", "IPX-200")], "合集-cd2", "IPX-200", 1),
    ],
)
def test_other_work_or_unknown_folder_downloads_nothing(
    client, app_sandbox, before_files, after_files, target_stem, number, expected_count
):
    folder = _setup_folder_env(app_sandbox, before_files, after_files)
    requested = _sources_with_samples(app_sandbox, number)

    resp = client.post(
        "/api/scraper/fetch-samples",
        json={
            "file_path": to_file_uri(str(folder / f"{target_stem}.mp4")),
            "number": number,
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is False
    assert data["error"] == "multi_video_folder"
    assert data["count"] == expected_count
    assert data["extrafanart_written"] == 0
    assert not (folder / "extrafanart").exists()
    assert (app_sandbox.asked, requested) == ([], [])


def test_db_error_is_generic_failure(client, app_sandbox, mocker):
    folder = _setup_folder_env(app_sandbox, ["IPX-123-cd1", "IPX-123-4k"])
    requested = _sources_with_samples(app_sandbox, "IPX-123")
    mocker.patch.object(
        VideoRepository,
        "get_by_folder_uri_prefix",
        side_effect=RuntimeError("db boom"),
    )

    resp = client.post(
        "/api/scraper/fetch-samples",
        json={
            "file_path": to_file_uri(str(folder / "IPX-123-cd1.mp4")),
            "number": "IPX-123",
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is False
    assert data["error"] == "fetch_samples 處理失敗，請查閱日誌"
    assert not (folder / "extrafanart").exists()
    assert requested == []


def test_ai_write_extrafanart_skips_mixed_folder(app_sandbox):
    folder = _setup_folder_env(app_sandbox, ["SONE-205", "SSIS-001"])
    requested = _sources_with_samples(app_sandbox, "SONE-205")

    result = enrich_single(
        file_path=str(folder / "SONE-205.mp4"),
        number="SONE-205",
        mode="refresh_full",
        write_cover=False,
        write_extrafanart=True,
        overwrite_existing=True,
    )

    assert result.success is True
    assert result.extrafanart_written == 0
    assert not (folder / "extrafanart").exists()
    assert (folder / "SONE-205.nfo").exists()
    assert requested == []
