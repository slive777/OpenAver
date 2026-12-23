import io
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from PIL import Image

from core import cover_prefetch, organizer


def _make_jpeg(seed: int) -> bytes:
    buf = io.BytesIO()
    raw = bytes(((i * 37 + seed * 97) % 256) for i in range(64 * 64 * 3))
    Image.frombytes("RGB", (64, 64), raw).save(buf, format="JPEG", quality=90)
    data = buf.getvalue()
    assert len(data) > 1000
    return data


def _make_config() -> dict:
    return {
        "create_folder": False, "filename_format": "[{num}] {title}{suffix}",
        "download_cover": True, "cover_filename": "poster.jpg", "create_nfo": True,
        "max_title_length": 50, "max_filename_length": 60, "suffix_keywords": [],
    }


def _make_metadata(number: str, cover: str, preview: str = "") -> dict:
    return {
        "number": number, "title": f"Title {number}", "actors": [], "tags": [],
        "maker": "S1", "date": "2024-01-15", "cover": cover,
        "preview_cover_url": preview, "url": "",
    }


def _join_prefetch_threads() -> None:
    for t in list(threading.enumerate()):
        if t.name == "cover-prefetch" and t is not threading.current_thread():
            t.join(timeout=3.0)


@pytest.fixture(autouse=True)
def _reset_prefetch_and_hosts(monkeypatch):
    events = []
    cover_prefetch.reset()
    with organizer._failed_hosts_lock:
        organizer._failed_hosts.clear()
    yield events
    for ev in events:
        ev.set()
    _join_prefetch_threads()
    cover_prefetch.reset()
    with organizer._failed_hosts_lock:
        organizer._failed_hosts.clear()


def test_prefetched_cover_is_written_once_even_while_still_downloading(
    tmp_path: Path, monkeypatch, _reset_prefetch_and_hosts
):
    img_a, img_b, img_other = _make_jpeg(1), _make_jpeg(2), _make_jpeg(3)
    url_a, url_b = "https://orig.example/a.jpg", "https://orig.example/b.jpg"
    started, release = threading.Event(), threading.Event()
    _reset_prefetch_and_hosts.append(release)
    calls, lock = [], threading.Lock()

    def fake_get(url, **kwargs):
        with lock:
            calls.append(url)
            count = calls.count(url)
        if url == url_a and count == 1:
            started.set()
            release.wait(timeout=3.0)
            return SimpleNamespace(status_code=200, content=img_a)
        if url == url_b and count == 1:
            return SimpleNamespace(status_code=200, content=img_b)
        return SimpleNamespace(status_code=200, content=img_other)

    monkeypatch.setattr(organizer.requests, "get", fake_get)
    cover_prefetch.submit(
        [{"cover": url_a, "preview_cover_url": ""}, {"cover": url_b, "preview_cover_url": ""}],
        organizer.fetch_cover_for_prefetch,
    )
    assert started.wait(timeout=2.0)
    timer = threading.Timer(0.2, release.set)
    timer.start()
    try:
        file_a, file_b = tmp_path / "ABC-001.mp4", tmp_path / "ABC-002.mp4"
        file_a.write_bytes(b"video-a")
        file_b.write_bytes(b"video-b")
        res_a = organizer.organize_file(str(file_a), _make_metadata("ABC-001", url_a), _make_config())
        res_b = organizer.organize_file(str(file_b), _make_metadata("ABC-002", url_b), _make_config())
    finally:
        timer.cancel()
        release.set()

    assert res_a["success"] is True
    assert res_b["success"] is True
    assert Path(res_a["cover_path"]).read_bytes() == img_a
    assert Path(res_b["cover_path"]).read_bytes() == img_b
    assert calls.count(url_a) == 1
    assert calls.count(url_b) == 1


def test_failed_prefetch_keeps_cover_and_original_for_same_host(
    tmp_path: Path, monkeypatch, _reset_prefetch_and_hosts
):
    img_orig2, img_proxy2, img_stuck_live = _make_jpeg(11), _make_jpeg(12), _make_jpeg(13)
    img_stuck_stale = _make_jpeg(14)
    url_1, proxy_1 = "https://samehost.example/1.jpg", "https://proxy.example/1.jpg"
    url_2, proxy_2 = "https://samehost.example/2.jpg", "https://proxy.example/2.jpg"
    url_stuck = "https://stuck.example/s.jpg"
    stuck_started, stuck_release = threading.Event(), threading.Event()
    _reset_prefetch_and_hosts.append(stuck_release)
    calls, lock = [], threading.Lock()

    def fake_get(url, **kwargs):
        with lock:
            calls.append(url)
            count = calls.count(url)
        if url == url_1:
            raise requests.exceptions.ConnectionError("boom")
        if url == url_2:
            return SimpleNamespace(status_code=200, content=img_orig2)
        if url == proxy_2:
            return SimpleNamespace(status_code=200, content=img_proxy2)
        if url == url_stuck:
            if count == 1:
                stuck_started.set()
                stuck_release.wait(timeout=3.0)
                return SimpleNamespace(status_code=200, content=img_stuck_stale)
            return SimpleNamespace(status_code=200, content=img_stuck_live)
        return SimpleNamespace(status_code=404, content=b"")

    monkeypatch.setattr(organizer.requests, "get", fake_get)
    monkeypatch.setattr(organizer, "REQUEST_TIMEOUT", 0.2)

    cover_prefetch.submit([{"cover": url_1, "preview_cover_url": proxy_1}], organizer.fetch_cover_for_prefetch)
    _join_prefetch_threads()
    assert url_1 in calls

    file_2 = tmp_path / "DEF-002.mp4"
    file_2.write_bytes(b"video-2")
    res_2 = organizer.organize_file(str(file_2), _make_metadata("DEF-002", url_2, proxy_2), _make_config())
    assert res_2["success"] is True
    assert url_2 in calls
    assert Path(res_2["cover_path"]).read_bytes() == img_orig2

    cover_prefetch.submit([{"cover": url_stuck, "preview_cover_url": ""}], organizer.fetch_cover_for_prefetch)
    assert stuck_started.wait(timeout=2.0)

    file_s = tmp_path / "DEF-003.mp4"
    file_s.write_bytes(b"video-s")
    res_s = organizer.organize_file(str(file_s), _make_metadata("DEF-003", url_stuck), _make_config())
    assert res_s["success"] is True
    assert Path(res_s["cover_path"]).read_bytes() == img_stuck_live
    assert calls.count(url_stuck) == 2


def test_prefetched_cover_write_error_still_organizes_with_nfo(tmp_path: Path, monkeypatch):
    img_ok = _make_jpeg(21)
    url = "https://writeerr.example/cover.jpg"
    calls, real_land, raised = [], organizer._land_image, False

    def fake_get(u, **kwargs):
        calls.append(u)
        return SimpleNamespace(status_code=200, content=img_ok)

    def flaky_land(save_path, payload):
        nonlocal raised
        if not raised and Path(save_path).resolve().is_relative_to(tmp_path.resolve()):
            raised = True
            raise OSError("disk full")
        return real_land(save_path, payload)

    monkeypatch.setattr(organizer.requests, "get", fake_get)
    monkeypatch.setattr(organizer, "_land_image", flaky_land)

    cover_prefetch.submit([{"cover": url, "preview_cover_url": ""}], organizer.fetch_cover_for_prefetch)
    _join_prefetch_threads()

    file_path = tmp_path / "GHI-001.mp4"
    file_path.write_bytes(b"video-g")
    res = organizer.organize_file(str(file_path), _make_metadata("GHI-001", url), _make_config())

    assert res["success"] is True
    assert raised is True
    assert Path(res["nfo_path"]).exists()
    assert Path(res["cover_path"]).exists()
    assert calls.count(url) == 2
