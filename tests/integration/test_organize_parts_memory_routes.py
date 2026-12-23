"""TASK-227c-T2 DoD②: 兩條真實呼叫端（scrape_single / run_one_round）保持分段片在同一資料夾。"""

import os

import pytest

from core import organize_parts
from core.auto_organize import run_one_round
from core.database.connection import init_db
from core.media_probe import ProbeResult
from core.multipart_group import group_rows


def _ok_probe() -> ProbeResult:
    return ProbeResult(
        status="ok",
        reason="",
        width=1280,
        height=720,
        video_format="AVC",
        duration_ms=60 * 60_000,
        hdr_format=None,
        frame_rate=29.97,
        overall_bitrate=None,
        container="mp4",
        audio_langs=(),
        subtitle_langs=(),
        truncated=False,
    )


def _metadata(title, number="ABC-123"):
    return {
        "number": number,
        "title": title,
        "actors": [],
        "tags": [],
        "maker": "maker",
        "date": "",
        "cover": "",
        "url": "",
    }


@pytest.fixture(autouse=True)
def _clear_memory():
    tickets = getattr(organize_parts, "_TICKETS", None)
    if tickets is not None:
        tickets.clear()
    cached = getattr(organize_parts, "_probe_cached", None)
    if cached is not None:
        cached.cache_clear()


@pytest.mark.parametrize("caller", ["scrape_single", "run_one_round"])
def test_real_callers_keep_parts_together(client, tmp_path, monkeypatch, mocker, caller):
    monkeypatch.setattr("core.organize_parts.probe_file", lambda _p: _ok_probe(), raising=False)
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    db_path = tmp_path / "parts_memory.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)

    scraper_cfg = {
        "create_folder": True,
        "folder_format": "{num} {title}",
        "filename_format": "[{num}][{maker}] {title}{suffix}",
        "download_cover": False,
        "cover_filename": "poster.jpg",
        "create_nfo": True,
        "max_title_length": 50,
        "max_filename_length": 60,
        "suffix_keywords": ["-cd1", "-cd2", "-4k", "-uc"],
        "external_manager": "off",
    }

    if caller == "scrape_single":
        config = {
            "gallery": {"directories": [str(video_dir)], "path_mappings": {}, "min_size_mb": 0},
            "scraper": scraper_cfg,
        }
        monkeypatch.setattr("web.routers.scraper.load_config", lambda: config)
        monkeypatch.setattr("web.routers.showcase.load_config", lambda: config)
        monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db_path)
        monkeypatch.setattr("core.db_inflow.load_config", lambda: config)
        mocker.patch("web.routers.scraper._media_probe_after_scrape", return_value=None)
        mocker.patch("web.routers.scraper._post_ingest_after_scrape", return_value=None)

        src1 = video_dir / "ABC-123-cd1.mp4"
        src2 = video_dir / "ABC-123-cd2.mp4"
        src1.write_bytes(b"cd1-video-content")
        src2.write_bytes(b"cd2-video-content")

        r1 = client.post("/api/scrape-single", json={"file_path": str(src1), "number": "ABC-123", "metadata": _metadata("T1")})
        r2 = client.post("/api/scrape-single", json={"file_path": str(src2), "number": "ABC-123", "metadata": _metadata("T2")})
        assert r1.status_code == 200 and r1.json()["success"] is True, r1.text
        assert r2.status_code == 200 and r2.json()["success"] is True, r2.text
        assert os.path.dirname(r1.json()["new_filename"]) == os.path.dirname(r2.json()["new_filename"])
        assert os.path.relpath(r1.json()["new_filename"], video_dir).replace(os.sep, "/") == "ABC-123 T1/[ABC-123][maker] T1-cd1.mp4"
        assert os.path.relpath(r2.json()["new_filename"], video_dir).replace(os.sep, "/") == "ABC-123 T1/[ABC-123][maker] T1-cd2.mp4"

        listing = client.get("/api/showcase/videos")
        assert listing.status_code == 200, listing.text
        data = listing.json()
        assert data["total"] == 1, data
        assert len(data["videos"]) == 1, data
        assert data["videos"][0]["part_tokens"] == ["cd1", "cd2"], data["videos"][0]

    else:
        config = {
            "gallery": {
                "directories": [str(video_dir)],
                "path_mappings": {},
                "min_size_mb": 0,
            },
            "search": {
                "favorite_folder": str(video_dir),
            },
            "scraper": scraper_cfg,
            "translate": {"enabled": False},
        }
        src1 = video_dir / "ABC-123-cd1.mp4"
        src2 = video_dir / "ABC-123-cd2.mp4"
        src3 = video_dir / "ABC-123-cd3.mp4"
        src1.write_bytes(b"round-cd1-bytes")
        src2.write_bytes(b"round-cd2-bytes")
        src3.write_bytes(b"round-cd3-bytes")

        monkeypatch.setattr(
            "core.auto_organize.smart_search",
            mocker.Mock(side_effect=[[_metadata("T1")], [_metadata("T2")], [_metadata("T3")]]),
        )
        monkeypatch.setattr("core.auto_organize.reconcile_wishlist", lambda: [])
        monkeypatch.setattr("core.auto_organize.try_inflow_upsert", lambda *_a, **_kw: "not_linked")
        monkeypatch.setattr("core.auto_organize.organize_failures.should_skip", lambda *_a, **_kw: False)
        monkeypatch.setattr("core.auto_organize.organize_failures.clear_on_success", lambda *_a, **_kw: None)

        summary = run_one_round(config)
        assert summary["failed"] == [], summary
        found = sorted(
            os.path.relpath(os.path.join(root, f), video_dir).replace(os.sep, "/")
            for root, _dirs, fnames in os.walk(video_dir)
            for f in fnames
            if f.endswith(".mp4")
        )
        assert found == [
            "ABC-123 T1/[ABC-123][maker] T1-cd1.mp4",
            "ABC-123 T1/[ABC-123][maker] T1-cd2.mp4",
            "ABC-123 T1/[ABC-123][maker] T1-cd3.mp4",
        ]
        groups = group_rows([str(video_dir / rel) for rel in found], lambda p: p)
        assert len(groups) == 1
        assert len(groups[0].members) == 3
