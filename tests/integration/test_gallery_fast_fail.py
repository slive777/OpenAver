"""TASK-142-T3: gallery image/thumb fast-fail when source is unreachable."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from core.path_utils import to_file_uri, uri_to_fs_path
from core import thumbnail_cache


def _jpeg(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    return path


def _webp(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), (10, 200, 100)).save(path, "WEBP")
    return path


def _exists_side_effect(*existing: str):
    """Path-scoped exists mock — never blanket-True (BE-TEST-12)."""
    existing_set = {os.path.normpath(p) for p in existing}
    real = os.path.exists

    def _side(path):
        n = os.path.normpath(str(path))
        if n in existing_set:
            return True
        return real(path)

    return _side


def _configure(app_sandbox, folder: Path, mappings=None, **entry):
    app_sandbox.write_config(gallery={"directories": [{"path": str(folder), **entry}],
                                      "path_mappings": mappings or {}})


# ── DoD 1 / Integration A ──────────────────────────────────────────────


def test_unreachable_writable_source_image_fast_fails_404(
    client, tmp_path, mocker, app_sandbox
):
    """DoD 1: writable source unreachable → /image 404, no Cache-Control."""
    src = tmp_path / "writable"
    src.mkdir()
    img = _jpeg(src / "poster.jpg")
    native = uri_to_fs_path(str(src))

    _configure(app_sandbox, src)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={native: "unreachable"},
    )
    mocker.patch(
        "os.path.exists",
        side_effect=_exists_side_effect(str(img), str(src)),
    )

    resp = client.get("/api/gallery/image", params={"path": str(img)})

    assert resp.status_code == 404
    assert resp.text == "來源目前無法存取"
    assert "cache-control" not in resp.headers


# ── DoD 2 / Integration B ──────────────────────────────────────────────


def test_readonly_source_cover_not_blocked(
    client, tmp_path, mocker, app_sandbox
):
    """DoD 2: readonly source unreachable but cover on local output_path → not blocked."""
    from core.database import Video

    src = tmp_path / "ro_src"
    src.mkdir()
    out = tmp_path / "ro_out"
    out.mkdir()
    cover = _jpeg(out / "MOVIE-001" / "poster.jpg")
    native = uri_to_fs_path(str(src))
    video_uri = to_file_uri(str(src / "MOVIE-001.mp4"))
    cover_uri = to_file_uri(str(cover))

    app_sandbox.repo().upsert_batch(
        [Video(path=video_uri, mtime=100.0, cover_path=cover_uri)]
    )

    _configure(app_sandbox, src, readonly=True, output_path=str(out))
    app_sandbox.write_config(thumbnail_cache_enabled=False)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={native: "unreachable"},
    )

    resp = client.get("/api/gallery/thumb", params={"path": video_uri})

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"


# ── DoD 3 / Integration C ──────────────────────────────────────────────


def test_cached_thumb_not_blocked(client, tmp_path, mocker, app_sandbox):
    """DoD 3: cached thumb hit still 200 even when source is unreachable."""
    src = tmp_path / "cache_src"
    src.mkdir()
    native = uri_to_fs_path(str(src))
    video_uri = to_file_uri(str(src / "v1.mp4"))
    _webp(thumbnail_cache.thumb_file_for(video_uri))

    _configure(app_sandbox, src)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={native: "unreachable"},
    )
    app_sandbox.db_path.write_bytes(b"broken" * 1000)  # 有縮圖就不該碰資料庫

    resp = client.get("/api/gallery/thumb", params={"path": video_uri})

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/webp"


# ── DoD 4 / Integration D ──────────────────────────────────────────────


def test_unknown_status_not_blocked(client, tmp_path, mocker, app_sandbox):
    """DoD 4: unknown for this source → same as today (200 when file exists).

    Snapshot also carries an unrelated unreachable entry so the CD-8 healthy-path
    short-circuit does not fire — otherwise the per-source status check (M2) is
    never reached and DoD 4 cannot catch that mutation.
    """
    src = tmp_path / "unknown_src"
    src.mkdir()
    img = _jpeg(src / "poster.jpg")
    native = uri_to_fs_path(str(src))

    _configure(app_sandbox, src)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={
            native: "unknown",
            "/unrelated/decoy": "unreachable",
        },
    )
    mocker.patch(
        "os.path.exists",
        side_effect=_exists_side_effect(str(img), str(src)),
    )

    resp = client.get("/api/gallery/image", params={"path": str(img)})

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"


# ── DoD 5 / Integration E ──────────────────────────────────────────────


def test_path_mappings_still_fast_fails(
    client, tmp_path, mocker, monkeypatch, app_sandbox
):
    """DoD 5: path_mappings mapped namespace still hits fast-fail."""
    import core.path_utils as path_utils

    monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")

    nas = tmp_path / "nas"
    nas.mkdir()
    img = _jpeg(nas / "cover.jpg")
    mappings = {str(nas): "//NAS/share"}
    native = uri_to_fs_path(str(nas))

    _configure(app_sandbox, nas, mappings)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={native: "unreachable"},
    )
    mocker.patch(
        "os.path.exists",
        side_effect=_exists_side_effect(str(img), str(nas)),
    )

    # Local FS request path; get_image + _canonical_source_prefix both apply
    # path_mappings → mapped-namespace URIs must still match for fast-fail.
    resp = client.get("/api/gallery/image", params={"path": str(img)})

    assert resp.status_code == 404
    assert resp.text == "來源目前無法存取"
    assert "cache-control" not in resp.headers


# ── DoD 6 / Unit F ─────────────────────────────────────────────────────


# ── DoD 8 / Unit G ─────────────────────────────────────────────────────


# ── DoD 8 端點層（owner 明確要求的「沒斷線的使用者零影響」機械證據）──────


def test_image_fast_fail_precedes_realpath(client, tmp_path, mocker, app_sandbox):
    """PR#178 R2 缺陷C：字面式早退必須排在任何 os.path.realpath() 之前——斷線來源上的
    封面請求不能在到達 fast-fail 前就已經先付一次遠端 realpath()（safe_realpath 與
    _dir_candidate_forms 都會呼叫它）。

    patch 落在 `os.path.realpath`（而非 `web.routers.gallery_media.safe_realpath` 之類的
    wrapper），因為 safe_realpath 與 _dir_candidate_forms 都是對同一個 `os` module
    物件做 `os.path.realpath(...)` 查找，兩條路徑會同時被涵蓋。

    TASK-150a-T1：get_image() 搬到 gallery_media.py，_dir_forms_cache 隨之搬走。
    """
    import web.routers.gallery_media as gallery_media_mod

    # module-level TTL 快取，不清會讓上一支測試的白名單 dir forms 殘留 → 假綠
    gallery_media_mod._dir_forms_cache.clear()

    src = tmp_path / "unreachable_src"
    src.mkdir()
    img = src / "poster.jpg"
    native = uri_to_fs_path(str(src))

    _configure(app_sandbox, src)
    mocker.patch(
        "core.source_reachability.get_snapshot",
        return_value={native: "unreachable"},
    )

    call_count = {"n": 0}

    def _counting_realpath(p):
        call_count["n"] += str(p).startswith(str(src))  # 只數碰到斷線來源的
        return p  # 記次數＋回傳輸入值，不得一律回真（BE-TEST-12 同精神）

    mocker.patch("os.path.realpath", side_effect=_counting_realpath)

    resp = client.get("/api/gallery/image", params={"path": str(img)})

    assert call_count["n"] == 0, (
        f"os.path.realpath 被呼叫了 {call_count['n']} 次，字面式早退沒有排在它之前"
    )
    assert resp.status_code == 404
    assert resp.text == "來源目前無法存取"


