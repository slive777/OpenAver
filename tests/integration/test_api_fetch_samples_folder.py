"""Integration tests for TASK-233a-T1: single-card folder gate for fetch_samples & enrich_single."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.config import mutate_config
from core.database import VideoRepository, get_db_path
from core.enricher import enrich_single
from core.path_utils import to_file_uri


pytestmark = pytest.mark.usefixtures("app_sandbox")


@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


def _update_library():
    from web.app import app
    assert '"type": "done"' in TestClient(app).get("/api/gallery/generate").text


def _setup_folder_env(tmp_path, monkeypatch, before_files, after_files=()):
    """建立獨立資料夾與 DB；before_files 先掃描，after_files 掃描後才建。"""
    folder = tmp_path / "lib"
    folder.mkdir()
    db_path = get_db_path()
    mutate_config(lambda config: config["gallery"].update(directories=[{"path": str(folder)}]))

    def _create(spec):
        stem, nfo_num = spec if isinstance(spec, tuple) else (spec, None)
        video = folder / f"{stem}.mp4"
        video.write_bytes(b"fake")
        if nfo_num:
            (folder / f"{stem}.nfo").write_text(
                f"<movie><num>{nfo_num}</num><title>t</title></movie>",
                encoding="utf-8",
            )
        return video

    for spec in before_files:
        _create(spec)
    _update_library()
    for spec in before_files:
        stem = spec[0] if isinstance(spec, tuple) else spec
        assert VideoRepository(db_path).get_by_path(to_file_uri(str(folder / f"{stem}.mp4"))) is not None
    for spec in after_files:
        _create(spec)

    return folder, db_path


def _mock_download(url, dest, fallback_url=""):
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    Path(dest).write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    return True


def _clean_config():
    return {
        "search": {},
        "scraper": {},
        "gallery": {"path_mappings": {}, "directories": []},
    }


@pytest.mark.parametrize(
    "before_files,after_files,target_stem,number",
    [
        (["IPX-123-cd1", "IPX-123-cd2", "IPX-123-4k"], [], "IPX-123-cd1", "IPX-123"),
        ([("合集-cd1", "IPX-123"), "合集-cd2"], [], "合集-cd2", "IPX-123"),
        (["IPX-123-cd1"], ["IPX-123-cd2"], "IPX-123-cd2", "IPX-123"),
    ],
)
def test_same_work_folder_downloads_and_updates_every_version(
    client, tmp_path, monkeypatch, mocker, before_files, after_files, target_stem, number
):
    folder, db_path = _setup_folder_env(tmp_path, monkeypatch, before_files, after_files)
    mocker.patch("web.routers.scraper.load_config", return_value=_clean_config())
    mocker.patch(
        "core.enricher.search_jav_first_with",
        return_value={
            "number": number,
            "sample_images": ["https://example.com/1.jpg", "https://example.com/2.jpg"],
            "source": "javbus",
        },
    )
    mocker.patch("core.enricher.download_image", side_effect=_mock_download)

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
    repo = VideoRepository(db_path)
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
    client, tmp_path, monkeypatch, mocker, before_files, after_files, target_stem, number, expected_count
):
    folder, _ = _setup_folder_env(tmp_path, monkeypatch, before_files, after_files)
    mocker.patch("web.routers.scraper.load_config", return_value=_clean_config())
    mocker.patch(
        "core.enricher.search_jav_first_with",
        return_value={
            "number": number,
            "sample_images": ["https://example.com/1.jpg", "https://example.com/2.jpg"],
            "source": "javbus",
        },
    )
    mock_dl = mocker.patch("core.enricher.download_image", side_effect=_mock_download)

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
    mock_dl.assert_not_called()


def test_db_error_is_generic_failure(client, tmp_path, monkeypatch, mocker):
    folder, _ = _setup_folder_env(tmp_path, monkeypatch, ["IPX-123-cd1", "IPX-123-4k"])
    mocker.patch("web.routers.scraper.load_config", return_value=_clean_config())
    mocker.patch.object(
        VideoRepository,
        "get_by_folder_uri_prefix",
        side_effect=RuntimeError("db boom"),
    )
    mock_dl = mocker.patch("core.enricher.download_image", side_effect=_mock_download)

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
    mock_dl.assert_not_called()


def test_ai_write_extrafanart_skips_mixed_folder(tmp_path, monkeypatch, mocker):
    folder, _ = _setup_folder_env(tmp_path, monkeypatch, ["SONE-205", "SSIS-001"])
    mocker.patch(
        "core.enricher.search_jav",
        return_value={
            "number": "SONE-205",
            "title": "Test Title",
            "original_title": "Test Title",
            "actresses": [],
            "maker": "TestMaker",
            "director": "",
            "series": "",
            "label": "",
            "tags": [],
            "date": "2024-01-01",
            "url": "https://example.com/SONE-205",
            "cover": "",
            "sample_images": ["https://example.com/1.jpg", "https://example.com/2.jpg"],
            "source": "javbus",
        },
    )
    mock_dl = mocker.patch("core.enricher.download_image", side_effect=_mock_download)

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
    mock_dl.assert_not_called()
