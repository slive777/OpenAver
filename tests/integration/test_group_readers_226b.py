"""TASK-226b-T2b：跨讀取端 oracle、相似片二次去重、同組 NFO 借用理由。"""
from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.database import Video, VideoRepository, init_db
from core.media_probe import ProbeResult
from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.similar.ranker_cache import SimilarRankerCache

_MTIME, _SIZE = 1700000000.0, 1_000_000
_SH = ["zzsimaret", "zzsimbret", "zzsimcret"]
_D3_SEEDS = [
    ("ZZX-101", 120, [
        ("ZZX-101-480p", 720, 480, 120, "ZZX-101"),
        ("ZZX-101-part1", 1280, 720, 40, "ZZX-101"), ("ZZX-101-part2", 1280, 720, 40, None), ("ZZX-101-part3", 1280, 720, 40, None),
        ("ZZX-101-4K", 3840, 2160, 120, "ZZX-101"),
        ("ZZX-101-partA", 7680, 4320, 30, "ZZX-101"), ("ZZX-101-partB", 7680, 4320, 30, None),
        ("ZZX-101-partC", 7680, 4320, 30, None), ("ZZX-101-partD", 7680, 4320, 30, None),
    ]),
    ("ZZX-102", 120, [("ZZX-102-R1", 3840, 2160, 30, "ZZX-102"), ("ZZX-102-R2", 3840, 2160, 30, None), ("ZZX-102-R3", 3840, 2160, 30, None), ("ZZX-102-R4", 3840, 2160, 30, None)]),
    ("ZZX-103", 80, [("ZZX-103_1_8K", 7680, 4320, 40, "ZZX-103"), ("ZZX-103_2_8K", 7680, 4320, 40, None)]),
    ("ZZX-104", 120, [("ZZX-104-A", 1920, 1080, 40, "ZZX-104"), ("ZZX-104-B", 1920, 1080, 40, None), ("ZZX-104-C", 1920, 1080, 40, None)]),
    ("ZZX-105", 120, [("ZZX-105-1", 1920, 1080, 120, "ZZX-105"), ("ZZX-105-2", 1920, 1080, 120, "ZZX-105")]),
    ("ZZX-106", 120, [("ZZX-106-C", 1920, 1080, 120, "ZZX-106"), ("ZZX-106", 1920, 1080, 120, "ZZX-106")]),
    ("ZZX-107", 120, [("ZZX-107R2", 1920, 1080, 60, "ZZX-107"), ("ZZX-107R3", 1920, 1080, 60, "ZZX-107")]),
    ("ZZX-108", 80, [("ZZX-108.PART1_8K", 7680, 4320, 40, "ZZX-108"), ("ZZX-108.PART2_8K", 7680, 4320, 40, "ZZX-108")]),
]
_EXPECTED = {
    "ZZX-101": ("ZZX-101-partA.mp4", 4, ["partA", "partB", "partC", "partD"]),
    "ZZX-102": ("ZZX-102-R1.mp4", 0, ["part1", "part2", "part3", "part4"]),
    "ZZX-103": ("ZZX-103_1_8K.mp4", 0, ["part1", "part2"]),
    "ZZX-104": ("ZZX-104-A.mp4", 0, ["A", "B", "C"]),
    "ZZX-105": ("ZZX-105-1.mp4", 2, []),
    "ZZX-106": ("ZZX-106-C.mp4", 2, []),
    "ZZX-107": ("ZZX-107R2.mp4", 2, []),
    "ZZX-108": ("ZZX-108.PART1_8K.mp4", 0, ["part1", "part2"]),
}


def _ok_probe(width: int, height: int, minutes: int) -> ProbeResult:
    return ProbeResult(
        status="ok", reason="", width=width, height=height, video_format="AVC",
        duration_ms=minutes * 60_000, hdr_format=None, frame_rate=23.976,
        overall_bitrate=5_000_000, container="MPEG-4", audio_langs=("ja",),
        subtitle_langs=(), truncated=False,
    )


def _cfg(root: Path) -> dict:
    return {
        "gallery": {"directories": [str(root)], "path_mappings": {}, "min_size_mb": 0, "thumbnail_width": 400},
        "scraper": {"video_extensions": [".mp4"], "image_extensions": [".jpg"]},
        "database": {"path": ":memory:"},
        "translate": {"provider": "ollama", "ollama_model": "llama3"},
        "thumbnail_cache_enabled": False,
    }


def _scan_guess(stem: str) -> str | None:
    from core.gallery_scanner import VideoScanner

    return VideoScanner().find_num_from_filename(stem) or None


def _seed_d3(tmp_path: Path):
    root = tmp_path / "videos"
    db = tmp_path / "readers.db"
    init_db(db)
    repo = VideoRepository(db)
    entries = {}
    for folder_num, src_min, files in _D3_SEEDS:
        folder = root / folder_num
        folder.mkdir(parents=True, exist_ok=True)
        for stem, w, h, pmin, db_num in files:
            p = folder / f"{stem}.mp4"
            p.write_bytes(b"\0")
            uri = to_file_uri(str(p), {})
            repo.upsert(Video(path=uri, number=db_num or _scan_guess(stem), title=stem, duration=src_min, size_bytes=_SIZE, mtime=_MTIME, nfo_mtime=_MTIME if db_num else 0.0))
            assert repo.update_media_probe(uri, _ok_probe(w, h, pmin), _MTIME, _SIZE) is True
            entries[p.name] = uri
    return root, db, entries


@pytest.mark.parametrize("reader_id", ["R4", "R5", "R6", "R7", "R8", "R10", "R11", "R12"])
def test_every_reader_sees_the_same_works(client, tmp_path, monkeypatch, reader_id):
    root, db, entries = _seed_d3(tmp_path)
    cfg = _cfg(root)
    for mod in ("showcase", "insights", "gallery_media", "search"):
        monkeypatch.setattr(f"web.routers.{mod}.load_config", lambda: cfg)
    for mod in ("showcase", "insights", "gallery_media"):
        monkeypatch.setattr(f"web.routers.{mod}.get_db_path", lambda: db)
    monkeypatch.setattr("core.thumbnail_cache.get_db_path", lambda: db)

    if reader_id == "R4":
        body = client.get("/api/showcase/videos").json()
        assert body["total"] == 8
        by_num = {v["number"]: v for v in body["videos"]}
        for num, (entry, ver_cnt, tokens) in _EXPECTED.items():
            v = by_num[num]
            assert os.path.basename(uri_to_local_fs_path(v["path"], {})) == entry
            assert len(v["versions"]) == ver_cnt and v["part_tokens"] == tokens
    elif reader_id == "R5":
        for num, (entry, ver_cnt, tokens) in _EXPECTED.items():
            v = client.get("/api/showcase/video", params={"path": entries[entry]}).json()["video"]
            assert v["number"] == num and len(v["versions"]) == ver_cnt and v["part_tokens"] == tokens
    elif reader_id == "R6":
        d = client.delete("/api/showcase/video", params={"path": entries["ZZX-102-R1.mp4"]}).json()
        body = client.get("/api/showcase/videos").json()
        assert d["deleted"] == 4 and body["total"] == 7
        assert "ZZX-102" not in {v["number"] for v in body["videos"]}
    elif reader_id == "R7":
        for num, (entry, _, tokens) in _EXPECTED.items():
            if not tokens:
                continue
            page = client.get("/api/gallery/player", params={"path": entries[entry]}).text
            m = re.search(r'data-parts="([^"]*)"', page)
            assert m is not None, num
            assert len(json.loads(html.unescape(m.group(1)))) == len(tokens)
        single = client.get("/api/gallery/player", params={"path": entries["ZZX-105-1.mp4"]}).text
        assert "data-parts=" not in single  # [lint-guard: pytest-justified] server 回應契約
    elif reader_id == "R8":
        for num, (entry, _, tokens) in _EXPECTED.items():
            body = client.get("/api/gallery/video/parts", params={"path": entries[entry]}).json()
            assert body["number"] == num
            assert [p["token"] for p in body["parts"]] == (tokens or [""])
    elif reader_id == "R10":
        body = client.get("/api/insights/snapshot").json()
        assert body["logicalTitles"] == 8 and body["physicalRows"] == 26
    elif reader_id == "R11":
        import web.routers.search as search_mod
        monkeypatch.setattr(search_mod, "get_configured_gallery_dirs", lambda _: ({to_file_uri(str(root), {})}, {}))
        monkeypatch.setattr(search_mod, "_titles_cache", None)
        monkeypatch.setattr(search_mod, "get_db_path", lambda: db)
        assert len(search_mod._library_titles(db)) == 8
    elif reader_id == "R12":
        import core.scraper as scraper_mod
        monkeypatch.setattr("core.config.get_configured_gallery_dirs", lambda _: ({to_file_uri(str(root), {})}, {}))
        monkeypatch.setattr(scraper_mod, "load_config", lambda: cfg)
        assert len(scraper_mod._library_title_list(db)) == 8


def test_similar_hides_other_parts_and_uses_group_number(tmp_path, monkeypatch):
    from core.similar.canonicalize import _invalidate_cache
    from web.routers.showcase import router as showcase_router
    from web.routers.similar import router as similar_router

    db = tmp_path / "sim.db"
    init_db(db)
    repo = VideoRepository(db)
    specs = [
        ("/fake/t/ZZS-201-R1.mp4", "ZZS-201", _SH, 3840, 2160, 30),
        ("/fake/t/ZZS-201-R2.mp4", None, _SH, 3840, 2160, 30),
        ("/fake/t/ZZS-201-R3.mp4", None, _SH, 3840, 2160, 30),
        ("/fake/o/ZZS-202-A.mp4", "ZZS-202", _SH, 3840, 2160, 30),
        ("/fake/o/ZZS-202-B.mp4", None, _SH, 3840, 2160, 30),
        ("/fake/o/ZZS-202-C.mp4", None, _SH, 3840, 2160, 30),
        ("/fake/p/ZZS-203.mp4", "ZZS-203", _SH[:2] + ["zzsimdret"], 1920, 1080, 90),
        *[(f"/fake/pad/ZZSPAD-{i:03d}.mp4", f"ZZSPAD-{i:03d}", [f"zzpadtag{i:03d}"], 1920, 1080, 90) for i in range(40)],
    ]
    for path, num, tags, w, h, pmin in specs:
        uri = to_file_uri(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        repo.upsert(Video(path=uri, number=num or _scan_guess(stem), title=os.path.basename(path), maker="SimMaker", tags=list(tags),
                          release_date="2023-01-01", duration=90, size_bytes=_SIZE, mtime=_MTIME, nfo_mtime=_MTIME if num else 0.0))
        assert repo.update_media_probe(uri, _ok_probe(w, h, pmin), _MTIME, _SIZE) is True

    class _Repo(VideoRepository):
        def __init__(self, _=None):
            super().__init__(db)

    cfg = {"gallery": {"directories": ["/fake"], "path_mappings": {}, "min_size_mb": 0},
           "scraper": {"video_extensions": [".mp4"]}, "thumbnail_cache_enabled": False}
    monkeypatch.setattr("web.routers.similar.VideoRepository", _Repo)
    monkeypatch.setattr("core.similar.ranker_cache.VideoRepository", _Repo)
    monkeypatch.setattr("web.routers.similar.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db)
    monkeypatch.setattr("web.routers.showcase.load_config", lambda: cfg)
    SimilarRankerCache._instance = None
    _invalidate_cache()
    alias_repo = MagicMock(**{"get_all.return_value": []})
    black_repo = MagicMock(**{"get_all.return_value": []})
    try:
        with patch("core.database.TagAliasRepository", return_value=alias_repo), \
             patch("core.database.TagBlacklistRepository", return_value=black_repo):
            app = FastAPI()
            app.include_router(similar_router)
            app.include_router(showcase_router)
            c = TestClient(app)
            results = c.get("/api/similar-covers/by-number/ZZS-201?limit=5").json()["results"]
            wall_numbers = {v["number"] for v in c.get("/api/showcase/videos").json()["videos"]}
    finally:
        SimilarRankerCache._instance = None
        _invalidate_cache()

    assert len(results) == 5
    names = [os.path.basename(uri_to_local_fs_path(r["path"], {})) for r in results]
    assert not any(n.startswith("ZZS-201") for n in names)
    z202 = [r for r, n in zip(results, names, strict=True) if n == "ZZS-202-A.mp4"]
    assert len(z202) == 1 and z202[0]["number"] == "ZZS-202"
    assert all(r["number"] and r["number"] in wall_numbers for r in results)


@pytest.mark.usefixtures("isolate_reconcile_db")
def test_edit_data_says_borrowed_when_only_a_later_part_has_nfo(client, tmp_path, monkeypatch):
    folder = tmp_path / "source"
    folder.mkdir()
    db = tmp_path / "nfo.db"
    init_db(db)
    repo = VideoRepository(db)
    cd1, cd2 = folder / "ZZN-301-cd1.mp4", folder / "ZZN-301-cd2.mp4"
    cd1.write_bytes(b"v1")
    cd2.write_bytes(b"v2")
    nfo2 = cd2.with_suffix(".nfo")
    nfo2.write_text("<movie><title>T</title><num>ZZN-301</num></movie>", encoding="utf-8")
    uri1, uri2 = to_file_uri(str(cd1), {}), to_file_uri(str(cd2), {})
    repo.upsert(Video(path=uri1, number="ZZN-301", title="cd1", mtime=1.0, size_bytes=1, nfo_mtime=0.0))
    repo.upsert(Video(path=uri2, number="ZZN-301", title="cd2", mtime=1.0, size_bytes=1, nfo_mtime=nfo2.stat().st_mtime))
    cfg = {"gallery": {"directories": [{"path": str(folder), "readonly": False, "output_path": ""}], "path_mappings": {}},
           "scraper": {"nfo_title_format": "[{num}]{title}"}}
    for target in ("web.routers.showcase_files.get_db_path", "core.readonly_paths.get_db_path", "core.database.connection.get_db_path"):
        monkeypatch.setattr(target, lambda: db)
    monkeypatch.setattr("web.routers.showcase_files.load_config", lambda: cfg)

    b1 = client.get("/api/showcase/video/edit-data", params={"path": uri1}).json()
    b2 = client.get("/api/showcase/video/edit-data", params={"path": uri2}).json()
    assert b1["state"] == "blocked" and b1["reason"] == "borrowed"
    assert b2["state"] == "ok"
