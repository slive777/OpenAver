"""TASK-226b-T2a：版本層讀寫一致（星、標籤、裁切、NFO、番號、-A/-B/-C）。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from core.database import Video, VideoRepository, init_db
from core.media_probe import ProbeResult
from core.path_utils import to_file_uri

_MINIMAL_NFO = """<?xml version='1.0' encoding='utf-8'?>
<movie>
  <title>{title}</title>
{user_tags}</movie>
"""


def _ok_probe(*, width=1920, height=1080, duration_ms=2_400_000) -> ProbeResult:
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


def _showcase_config(video_dir: Path) -> dict:
    return {
        "gallery": {"directories": [str(video_dir)], "path_mappings": {}, "min_size_mb": 0, "thumbnail_width": 400},
        "scraper": {"video_extensions": [".mp4"], "image_extensions": [".jpg"]},
        "database": {"path": ":memory:"},
        "translate": {"provider": "ollama", "ollama_model": "llama3"},
        "thumbnail_cache_enabled": False,
    }


def _write_nfo(video_path: Path, title: str, user_tags: tuple[str, ...] = ()) -> Path:
    nfo = video_path.with_suffix(".nfo")
    tags_xml = "".join(f"  <user_tag>{t}</user_tag>\n" for t in user_tags)
    nfo.write_text(_MINIMAL_NFO.format(title=title, user_tags=tags_xml), encoding="utf-8")
    return nfo


def _raw_row(db_path: Path, uri: str) -> tuple[int, str, str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT user_rating, user_tags, updated_at FROM videos WHERE path = ?",
            (uri,),
        ).fetchone()
    finally:
        conn.close()


def _seed_video(repo: VideoRepository, path: str, **kwargs) -> Video:
    defaults = dict(
        path=path,
        number="ZZZ-000",
        title="Raw Title",
        actresses=[],
        maker="",
        release_date="",
        tags=[],
        user_tags=[],
        user_rating=0,
        duration=120,
        size_bytes=1_000_000,
        mtime=1700000000.0,
        nfo_mtime=0.0,
        crop_mode="default",
        auto_focal="",
    )
    defaults.update(kwargs)
    v = Video(**defaults)
    repo.upsert(v)
    if defaults["user_rating"]:
        assert repo.set_user_rating_bulk([path], defaults["user_rating"]).get(path) is True
    return v


def test_merged_parts_keep_pick_tags_crop_and_nfo(client, tmp_path, mocker):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    db_path = tmp_path / "t1.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    cover_uri = to_file_uri(str(video_dir / "ZZZ-100-poster.jpg"), {})

    # 單版本四段：cd1 無 NFO/無番號；cd2 有 NFO/番號/封面；cd3 有星/標籤/手動裁切
    (video_dir / "ZZZ-100-cd1.mp4").write_bytes(b"fake-video")
    p1, p2, p3, p4 = [to_file_uri(str(video_dir / f"ZZZ-100-cd{i}.mp4"), {}) for i in range(1, 5)]
    _seed_video(repo, p1, number=None, title="cd1-raw")
    _seed_video(repo, p2, number="ZZZ-100", title="NFO Title", cover_path=cover_uri, nfo_mtime=1700000500.0, crop_mode="auto", auto_focal="0.2000,0.3000")
    _seed_video(repo, p3, number="", user_rating=2, user_tags=["喜愛"], crop_mode="manual", auto_focal="0.7000,0.8000")
    _seed_video(repo, p4, number="")

    # 兩版本，其中一般版兩段（cd2 持有 NFO/星/標籤/手動裁切）
    m1, m2, mc = [to_file_uri(str(video_dir / name), {}) for name in ("ZZZ-200-cd1.mp4", "ZZZ-200-cd2.mp4", "ZZZ-200-C.mp4")]
    _seed_video(repo, m1, number="ZZZ-200", title="m1-raw")
    _seed_video(repo, m2, number="ZZZ-200", title="Multi NFO", nfo_mtime=1700000500.0, user_rating=3, user_tags=["收藏"], crop_mode="manual", auto_focal="0.4000,0.5000")
    _seed_video(repo, mc, number="ZZZ-200", title="mc-raw")

    config = _showcase_config(video_dir)
    mocker.patch("web.routers.showcase.get_db_path", return_value=db_path)
    mocker.patch("web.routers.showcase.load_config", return_value=config)
    mocker.patch("web.routers.gallery_media.get_db_path", return_value=db_path)
    mocker.patch("web.routers.gallery_media.load_config", return_value=config)

    resp = client.get("/api/showcase/videos")
    assert resp.status_code == 200
    videos = resp.json()["videos"]

    single = next(v for v in videos if v["path"] == p1)
    assert single["part_tokens"] == ["cd1", "cd2", "cd3", "cd4"]
    assert single["versions"] == []
    assert single["user_rating"] == 2
    assert single["user_tags"] == ["喜愛"]
    assert single["crop_mode"] == "manual"
    assert single["auto_focal"] == "0.7000,0.8000"
    assert single["title"] == "NFO Title"
    assert "ZZZ-100-poster.jpg" in single["cover_url"]
    assert single["borrowed_from"] == p2
    assert single["number"] == "ZZZ-100"

    parts_resp = client.get("/api/gallery/video/parts", params={"path": p1})
    assert parts_resp.status_code == 200
    pdata = parts_resp.json()
    assert len(pdata["parts"]) == 4
    assert pdata["user_rating"] == 2
    assert pdata["number"] == "ZZZ-100"

    multi = next(v for v in videos if v["number"] == "ZZZ-200")
    assert len(multi["versions"]) == 2
    assert multi["user_rating"] == 3
    assert multi["user_tags"] == ["收藏"]
    assert multi["borrowed_from"] == m1
    grp_ver = next(v for v in multi["versions"] if v["path"] == m1)
    assert grp_ver["part_tokens"] == ["cd1", "cd2"]
    assert grp_ver["borrowed_from"] == m2
    assert grp_ver["title"] == "Multi NFO"
    assert grp_ver["crop_mode"] == "manual"
    assert grp_ver["auto_focal"] == "0.4000,0.5000"
    assert grp_ver["user_rating"] == 3
    assert grp_ver["user_tags"] == ["收藏"]


def test_unpick_and_untag_do_not_resurface_and_untouched_rows_stay_untouched(client, tmp_path, mocker):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    db_path = tmp_path / "t2.db"
    init_db(db_path)
    repo = VideoRepository(db_path)

    paths = [video_dir / f"ZZZ-300-cd{i}.mp4" for i in range(1, 5)]
    uris = [to_file_uri(str(p), {}) for p in paths]
    nfos = []
    for i, (p, uri) in enumerate(zip(paths, uris), start=1):
        p.write_bytes(b"fake-video")
        tags = ("喜愛",) if i == 3 else (("保留",) if i == 1 else ())
        nfo = _write_nfo(p, f"ZZZ-300 part {i}", user_tags=tags)
        nfos.append(nfo)
        _seed_video(repo, uri, number="ZZZ-300", user_rating=2 if i == 3 else 0, user_tags=list(tags), nfo_mtime=nfo.stat().st_mtime)

    config = _showcase_config(video_dir)
    for mod in ("web.routers.collection", "web.routers.showcase"):
        mocker.patch(f"{mod}.get_db_path", return_value=db_path)
        mocker.patch(f"{mod}.load_config", return_value=config)

    # 先斷言合併成立
    listed = client.get("/api/showcase/videos").json()["videos"]
    assert next(v for v in listed if v["path"] == uris[0])["part_tokens"] == ["cd1", "cd2", "cd3", "cd4"]

    nfo1_bytes = nfos[0].read_bytes()
    nfo1_mtime_ns = os.stat(nfos[0]).st_mtime_ns
    _, _, db1_updated_at = _raw_row(db_path, uris[0])

    # 從第 1 段移除只有第 3 段持有的標籤
    rm_resp = client.post("/api/user-tags", json={"file_path": uris[0], "remove": ["喜愛"]})
    assert rm_resp.status_code == 200
    rm = rm_resp.json()
    assert rm["success"] is True
    assert rm["user_tags"] == ["保留"]
    assert rm["nfo_updated"] is False
    assert "喜愛" not in rm["work_user_tags"]
    assert nfos[0].read_bytes() == nfo1_bytes
    assert os.stat(nfos[0]).st_mtime_ns == nfo1_mtime_ns
    assert _raw_row(db_path, uris[0])[2] == db1_updated_at
    assert "喜愛" not in nfos[2].read_text(encoding="utf-8")
    assert "喜愛" not in _raw_row(db_path, uris[2])[1]

    # 從第 1 段取消精選 → 四列全 0、列表無星
    unpick = client.post("/api/user-rating", json={"file_path": uris[0], "picked": False})
    assert unpick.status_code == 200
    assert unpick.json()["success"] is True
    assert [_raw_row(db_path, u)[0] for u in uris] == [0, 0, 0, 0]
    after = client.get("/api/showcase/videos").json()["videos"]
    assert next(v for v in after if v["path"] == uris[0])["user_rating"] == 0


def test_abc_parts_have_no_subtitle_kind_while_c_original_stays_two_versions(client, tmp_path, mocker):
    video_dir = tmp_path / "videos"
    video_dir.mkdir()
    db_path = tmp_path / "t3.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    mtime, size = 1700000000.0, 1_000_000

    # 推斷組 -A/-B/-C：同解析度、片長各 40 分、來源 120 分；-C 帶中文字幕標籤且為唯一 NFO
    a, b, c = [to_file_uri(str(video_dir / f"ZZZ-400-{ch}.mp4"), {}) for ch in ("A", "B", "C")]
    _seed_video(repo, a, number="ZZZ-400", title="A raw", duration=120, mtime=mtime, size_bytes=size)
    _seed_video(repo, b, number="ZZZ-400", title="B raw", duration=120, mtime=mtime, size_bytes=size)
    _seed_video(repo, c, number="ZZZ-400", title="C NFO", tags=["中文字幕", "巨乳"], duration=120, nfo_mtime=mtime, mtime=mtime, size_bytes=size)
    for uri in (a, b, c):
        assert repo.update_media_probe(uri, _ok_probe(duration_ms=2_400_000), mtime, size) is True

    # 對照組 NAME-C + NAME：兩個完整 120 分單檔
    d_orig = to_file_uri(str(video_dir / "ZZZ-500.mp4"), {})
    d_sub = to_file_uri(str(video_dir / "ZZZ-500-C.mp4"), {})
    _seed_video(repo, d_orig, number="ZZZ-500", title="orig", duration=120, nfo_mtime=mtime, mtime=mtime, size_bytes=size)
    _seed_video(repo, d_sub, number="ZZZ-500", title="sub", tags=["中文字幕"], duration=120, nfo_mtime=mtime, mtime=mtime, size_bytes=size)
    for uri in (d_orig, d_sub):
        assert repo.update_media_probe(uri, _ok_probe(duration_ms=7_200_000), mtime, size) is True

    config = _showcase_config(video_dir)
    mocker.patch("web.routers.showcase.get_db_path", return_value=db_path)
    mocker.patch("web.routers.showcase.load_config", return_value=config)

    videos = client.get("/api/showcase/videos").json()["videos"]
    abc = next(v for v in videos if v["number"] == "ZZZ-400")
    assert abc["part_tokens"] == ["A", "B", "C"]
    assert abc["versions"] == []
    assert abc.get("version_kinds", []) == []
    assert "中文字幕" not in abc["tags"]
    assert "巨乳" in abc["tags"]
    assert abc["borrowed_from"] == c

    ctrl = next(v for v in videos if v["number"] == "ZZZ-500")
    assert len(ctrl["versions"]) == 2
    sub_ver = next(v for v in ctrl["versions"] if v["path"] == d_sub)
    assert "subtitle" in sub_ver["version_kinds"]
    assert "中文字幕" in sub_ver["tags"]
