"""Integration tests for TASK-233b-T1: fetch-samples lookup & reason reporting."""
import pytest
from fastapi.testclient import TestClient

from core.scrapers.errors import SourceParseEmpty, SourceUnreachable
from core.scrapers.models import Video


@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


def _setup_video(client, sandbox, readonly, number="SONE-205"):
    folder = sandbox.folder(readonly=readonly)
    video = sandbox.film(folder / f"{number}.mp4")
    sandbox.sources()  # 唯讀來源更新片庫時會上網查，先全部查無
    assert '"type": "done"' in client.get("/api/gallery/generate").text
    return str(video)


def _raise(error):
    def search(number):
        raise error
    return search


def _found(*sample_images):
    return lambda number: Video(number=number, title="t", source="dmm", sample_images=list(sample_images))


def _post_fetch_samples(client, file_path, number="SONE-205"):
    resp = client.post("/api/scraper/fetch-samples", json={"file_path": file_path, "number": number})
    assert resp.status_code == 200
    return resp.json()


@pytest.mark.parametrize(
    "readonly,sources",
    [
        (False, {"dmm": _raise(SourceUnreachable("offline")), "jav321": None}),
        (False, {"javbus": _raise(TimeoutError("timeout"))}),
        (True, {"javbus": _raise(TimeoutError("timeout"))}),
    ],
)
def test_unreachable_source_reports_unreachable(client, app_sandbox, readonly, sources):
    file_path = _setup_video(client, app_sandbox, readonly)
    app_sandbox.sources(**sources)

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is False
    assert data["lookup"] == "unreachable"


@pytest.mark.parametrize(
    "readonly,search,expect_success,expect_reason,expect_lookup",
    [
        (False, _found(), True, "not_found", None),
        (True, _found(), True, "not_found", None),
        (False, _raise(ValueError("boom")), False, None, "unknown"),
        (False, _raise(SourceParseEmpty("empty")), False, None, "unknown"),
        (False, None, False, None, "empty"),
    ],
)
def test_no_samples_is_not_reported_as_unreachable(
    client, app_sandbox, readonly, search, expect_success, expect_reason, expect_lookup
):
    file_path = _setup_video(client, app_sandbox, readonly)
    app_sandbox.sources(dmm=search)

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is expect_success
    assert data["reason"] == expect_reason
    assert data["lookup"] == expect_lookup


@pytest.mark.parametrize("readonly", [False, True])
def test_nothing_landed_reports_error(client, app_sandbox, readonly):
    file_path = _setup_video(client, app_sandbox, readonly)
    app_sandbox.sources(dmm=_found("https://example.com/1.jpg"))
    app_sandbox.images(lambda url: 404)

    data = _post_fetch_samples(client, file_path)

    assert data["success"] is True
    assert data["reason"] == "error"
    assert data["extrafanart_written"] == 0
