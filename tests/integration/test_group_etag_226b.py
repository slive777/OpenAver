"""TASK-226b-T4：探針與來源片長寫入後重新分組並更新 ETag。"""

from __future__ import annotations

from pathlib import Path

from core.database import Video, VideoRepository, init_db
from core.media_probe import ProbeResult
from core.path_utils import to_file_uri

_MTIME = 1700000000.0
_NFO_MTIME = 1700000500.0
_SIZE = 1_000_000


def _ok_probe(*, width=1920, height=1080, duration_ms=60 * 60_000) -> ProbeResult:
    return ProbeResult(
        status="ok",
        reason="",
        width=width,
        height=height,
        video_format="AVC",
        duration_ms=duration_ms,
        hdr_format=None,
        frame_rate=23.976,
        overall_bitrate=5_000_000,
        container="MPEG-4",
        audio_langs=("ja",),
        subtitle_langs=(),
        truncated=False,
    )


def _setup_pair(tmp_path: Path, monkeypatch) -> tuple[VideoRepository, list[str]]:
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    db_path = tmp_path / "etag.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    uris = []
    for name in ("ETG-100-A.mp4", "ETG-100-B.mp4"):
        p = videos_dir / name
        p.write_bytes(b"\0")
        uri = to_file_uri(str(p), {})
        repo.upsert(Video(path=uri, number="ETG-100", title="t", duration=120, size_bytes=_SIZE, mtime=_MTIME, nfo_mtime=_NFO_MTIME))
        uris.append(uri)
    config = {"gallery": {"directories": [str(videos_dir)], "path_mappings": {}, "min_size_mb": 0}, "thumbnail_cache_enabled": False}
    monkeypatch.setattr("web.routers.showcase.load_config", lambda: config)
    monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.showcase.compute_db_fingerprint", lambda p: "fixed")
    return repo, uris


def test_probe_write_regroups_and_changes_etag(client, tmp_path, monkeypatch):
    repo, uris = _setup_pair(tmp_path, monkeypatch)

    resp1 = client.get("/api/showcase/videos?for=web")
    assert resp1.status_code == 200
    etag1 = resp1.headers["etag"]
    videos1 = resp1.json()["videos"]
    assert len(videos1) == 1
    assert len(videos1[0]["versions"]) == 2

    for uri in uris:
        assert repo.update_media_probe(uri, _ok_probe(), _MTIME, _SIZE) is True

    resp2 = client.get("/api/showcase/videos?for=web", headers={"If-None-Match": etag1})
    assert resp2.status_code == 200
    assert resp2.headers["etag"] != etag1
    videos2 = resp2.json()["videos"]
    assert len(videos2) == 1
    assert videos2[0]["versions"] == []
    assert videos2[0]["part_tokens"] == ["A", "B"]


def test_source_duration_write_regroups_and_changes_etag(client, tmp_path, monkeypatch):
    repo, uris = _setup_pair(tmp_path, monkeypatch)
    for uri in uris:
        assert repo.update_media_probe(uri, _ok_probe(), _MTIME, _SIZE) is True

    resp1 = client.get("/api/showcase/videos?for=web")
    assert resp1.status_code == 200
    etag2 = resp1.headers["etag"]
    videos1 = resp1.json()["videos"]
    assert len(videos1) == 1
    assert videos1[0]["part_tokens"] == ["A", "B"]

    for uri in uris:
        repo.upsert(Video(path=uri, number="ETG-100", title="t", duration=60, size_bytes=_SIZE, mtime=_MTIME, nfo_mtime=_NFO_MTIME))
        row = repo.get_by_path(uri)
        assert row is not None and row.probe is not None and row.probe.is_ok_current

    resp2 = client.get("/api/showcase/videos?for=web", headers={"If-None-Match": etag2})
    assert resp2.status_code == 200
    assert resp2.headers["etag"] != etag2
    videos2 = resp2.json()["videos"]
    assert len(videos2) == 1
    assert len(videos2[0]["versions"]) == 2
