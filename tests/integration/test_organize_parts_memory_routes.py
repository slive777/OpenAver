"""TASK-227c-T2 DoD②: 兩條真實呼叫端（scrape_single / run_one_round）保持分段片在同一資料夾。"""

import os

import pytest

from core import organize_parts
from core.auto_organize import run_one_round
from core.config import load_config
from core.media_probe import ProbeResult
from core.multipart_group import group_rows
from core.scrapers.models import Video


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


@pytest.fixture(autouse=True)
def _clear_memory():
    tickets = getattr(organize_parts, "_TICKETS", None)
    if tickets is not None:
        tickets.clear()
    cached = getattr(organize_parts, "_probe_cached", None)
    if cached is not None:
        cached.cache_clear()


@pytest.mark.parametrize("caller", ["scrape_single", "run_one_round"])
def test_real_callers_keep_parts_together(client, app_sandbox, monkeypatch, caller):
    monkeypatch.setattr("core.organize_parts.probe_file", lambda _p: _ok_probe(), raising=False)
    video_dir = app_sandbox.media / "videos"
    app_sandbox.write_config(scraper={
        "folder_layers": ["{num} {title}"], "filename_format": "[{num}][{maker}] {title}{suffix}",
        "download_cover": False,
    })
    titles = iter(["T1", "T2", "T3"])
    app_sandbox.sources(javbus=lambda number: Video(number=number, title=next(titles), maker="maker"))
    names = ["cd1", "cd2"] if caller == "scrape_single" else ["cd1", "cd2", "cd3"]
    for part in names:
        app_sandbox.film(video_dir / f"ABC-123-{part}.mp4")
    expected = [f"ABC-123 T1/[ABC-123][maker] T1-{part}.mp4" for part in names]

    if caller == "scrape_single":
        app_sandbox.write_config(gallery={"directories": [{"path": str(video_dir)}]})
        results = [client.post("/api/scrape-single", json={
            "file_path": str(video_dir / f"ABC-123-{part}.mp4"), "number": "ABC-123",
            "metadata": {"title": next(titles), "maker": "maker"},
        }).json() for part in names]
        assert all(r["success"] for r in results), results
        assert [os.path.relpath(r["new_filename"], video_dir).replace(os.sep, "/") for r in results] == expected

        listing = client.get("/api/showcase/videos")
        assert listing.status_code == 200, listing.text
        data = listing.json()
        assert data["total"] == 1, data
        assert len(data["videos"]) == 1, data
        assert data["videos"][0]["part_tokens"] == ["cd1", "cd2"], data["videos"][0]

    else:
        # 這個資料夾不在片庫清單裡＝整理完沒有資料列，只能靠這一輪自己記得
        app_sandbox.write_config(search={"favorite_folder": str(video_dir)})
        summary = run_one_round(load_config())
        assert summary["failed"] == [], summary
        found = sorted(p.relative_to(video_dir).as_posix() for p in video_dir.rglob("*.mp4"))
        assert found == expected
        groups = group_rows([str(video_dir / rel) for rel in found], lambda p: p)
        assert len(groups) == 1
        assert len(groups[0].members) == 3
