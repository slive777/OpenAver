"""TASK-227c-T4: 影片副檔名清單升級與掃描略過提示測試。

屬設定保留類回歸：需同時覆蓋舊清單升級、使用者自訂清單不被改寫（含磁碟標記與 GET/PUT
round-trip）、資料根未定版不建檔，以及一般／巢狀／唯讀來源與 stat 失敗時的略過回報。
"""
from __future__ import annotations

import json
import os
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import core.config as core_config
import core.gallery_scanner as gallery_scanner
from core.config import load_config
from core.database import init_db
from core.gallery_scanner import fast_scan_directory
from core.video_extensions import DEFAULT_VIDEO_EXTENSIONS

_OLD_9 = [".mp4", ".avi", ".mkv", ".wmv", ".rmvb", ".flv", ".mov", ".m4v", ".ts"]
_ADDED_8 = [".strm", ".iso", ".mpg", ".mpeg", ".webm", ".asf", ".divx", ".rm"]
_EXPECTED_17 = _OLD_9 + _ADDED_8


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _make_truncated(path: Path, size_bytes: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size_bytes)
    return path


def _parse_done_event(events: list[str]) -> dict:
    for raw in events:
        if not raw.startswith("data: "):
            continue
        payload = json.loads(raw[6:].strip())
        if payload.get("type") == "done":
            return payload
    raise AssertionError("generate_avlist() did not emit a done event")


def test_legacy_default_gets_new_formats(tmp_path, monkeypatch):
    shuffled_9 = list(reversed(_OLD_9))
    cfg_path = tmp_path / "shuffled" / "config.json"
    _write_json(cfg_path, {"scraper": {"video_extensions": shuffled_9}})
    monkeypatch.setattr(core_config, "CONFIG_PATH", cfg_path)

    loaded = load_config()
    assert loaded["scraper"]["video_extensions"] == shuffled_9 + _ADDED_8
    disk = _read_json(cfg_path)
    assert disk["scraper"]["video_extensions"] == shuffled_9 + _ADDED_8
    assert disk["scraper"].get("video_extensions_upgraded") is True

    # 真的 web/config.default.json 首次啟動 → 17 種且磁碟帶標記
    fresh_path = tmp_path / "fresh" / "config.json"
    fresh_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(core_config, "CONFIG_PATH", fresh_path)
    fresh = load_config()
    assert fresh["scraper"]["video_extensions"] == _EXPECTED_17
    fresh_disk = _read_json(fresh_path)
    assert fresh_disk["scraper"]["video_extensions"] == _EXPECTED_17
    assert fresh_disk["scraper"].get("video_extensions_upgraded") is True

    # 資料根未定版 → 回傳 17 種且設定檔不被建立
    unfinalized_dir = tmp_path / "unfinalized_root"
    unfinalized_dir.mkdir(parents=True, exist_ok=True)
    unfinalized_cfg = unfinalized_dir / "config.json"
    monkeypatch.setenv("OPENAVER_DATA_DIR", str(unfinalized_dir))
    monkeypatch.setattr(core_config, "CONFIG_PATH", unfinalized_cfg)
    unfinalized = load_config()
    assert unfinalized["scraper"]["video_extensions"] == _EXPECTED_17
    assert not unfinalized_cfg.exists()


def test_user_list_is_never_rewritten(tmp_path, monkeypatch):
    # 少一種 / 空清單 / 缺鍵 / 非 list / 含非字串 → 清單一字不動且磁碟寫入標記
    cases = [
        ("missing_one", {"video_extensions": _OLD_9[:-1]}),
        ("empty", {"video_extensions": []}),
        ("missing_key", {}),
        ("non_list", {"video_extensions": ".mp4"}),
        ("non_str_elem", {"video_extensions": [".mp4", 123]}),
    ]
    for name, scraper_in in cases:
        cfg_path = tmp_path / name / "config.json"
        _write_json(cfg_path, {"scraper": scraper_in})
        monkeypatch.setattr(core_config, "CONFIG_PATH", cfg_path)
        load_config()
        disk_scraper = _read_json(cfg_path)["scraper"]
        assert disk_scraper.get("video_extensions_upgraded") is True, name
        if "video_extensions" in scraper_in:
            assert disk_scraper["video_extensions"] == scraper_in["video_extensions"], name
        else:
            assert "video_extensions" not in disk_scraper, name

    # 補完後把新 8 種全刪（回到舊 9 種）→ 再載入不得長回來
    del_path = tmp_path / "deleted_8" / "config.json"
    _write_json(del_path, {"scraper": {"video_extensions": list(_OLD_9)}})
    monkeypatch.setattr(core_config, "CONFIG_PATH", del_path)
    upgraded = load_config()
    assert upgraded["scraper"]["video_extensions"] == _EXPECTED_17
    disk_after_upgrade = _read_json(del_path)
    assert disk_after_upgrade["scraper"]["video_extensions_upgraded"] is True

    disk_after_upgrade["scraper"]["video_extensions"] = list(_OLD_9)
    _write_json(del_path, disk_after_upgrade)
    reloaded = load_config()
    assert reloaded["scraper"]["video_extensions"] == _OLD_9
    assert _read_json(del_path)["scraper"]["video_extensions"] == _OLD_9

    # GET 的整份資料 PUT 回去後磁碟裡標記還在
    from web.app import app

    rt_path = tmp_path / "roundtrip" / "config.json"
    _write_json(rt_path, {"scraper": {"video_extensions": list(_OLD_9)}})
    monkeypatch.setattr(core_config, "CONFIG_PATH", rt_path)
    client = TestClient(app)
    resp_get = client.get("/api/config")
    assert resp_get.status_code == 200
    payload = resp_get.json()["data"]
    assert payload["scraper"]["video_extensions"] == _EXPECTED_17
    resp_put = client.put("/api/config", json=payload)
    assert resp_put.status_code == 200
    assert resp_put.json().get("success") is True
    assert _read_json(rt_path)["scraper"].get("video_extensions_upgraded") is True


def test_skipped_formats_are_reported(tmp_path, monkeypatch):
    from web.routers.scanner import generate_avlist

    normal_dir = tmp_path / "normal"
    nested_dir = normal_dir / "nested"
    ro_dir = tmp_path / "readonly"
    out_dir = tmp_path / "output"
    db_path = tmp_path / "gallery.db"
    init_db(db_path)

    _make_truncated(normal_dir / "a.vob", 2 * 1024 * 1024)
    _make_truncated(normal_dir / "b.strm", 10)  # 豁免門檻
    _make_truncated(normal_dir / "small.iso", 10)  # 小於門檻，不算
    _make_truncated(normal_dir / "._hidden.vob", 2 * 1024 * 1024)  # AppleDouble，不算
    _make_truncated(nested_dir / "dup.vob", 2 * 1024 * 1024)  # 巢狀重複，去重後只算一次
    # 唯讀來源只放清單外檔案（避免刮削連外網）
    _make_truncated(ro_dir / "ro_only.iso", 2 * 1024 * 1024)
    _make_truncated(ro_dir / "ro_only.vob", 2 * 1024 * 1024)

    dirs = [
        {"path": str(normal_dir), "readonly": False, "output_path": ""},
        {"path": str(nested_dir), "readonly": False, "output_path": ""},
        {"path": str(ro_dir), "readonly": True, "output_path": str(out_dir)},
    ]
    config = {
        "gallery": {
            "directories": dirs,
            "output_dir": str(out_dir),
            "output_filename": "gallery_output.html",
            "path_mappings": {},
            "min_size_mb": 1,
            "default_mode": "image",
            "default_sort": "date",
            "default_order": "descending",
            "items_per_page": 90,
        },
        "general": {"theme": "light"},
        "search": {"proxy_url": ""},
        "scraper": {
            "video_extensions": [".mp4"],
            "nfo_title_format": "[{num}]{title}",
            "external_manager": "off",
        },
    }

    with ExitStack() as stack:
        stack.enter_context(patch("web.routers.scanner.load_config", return_value=config))
        stack.enter_context(patch("web.routers.scanner.get_db_path", return_value=db_path))
        stack.enter_context(patch("core.database.connection.get_db_path", return_value=db_path))
        stack.enter_context(patch("web.routers.scanner.HTMLGenerator"))
        stack.enter_context(patch("web.routers.scanner._run_sample_images_cleanup_pass", return_value=0))
        stack.enter_context(patch("web.routers.scanner._emit_notif"))
        stack.enter_context(patch("core.similar.ranker_cache.SimilarRankerCache"))
        stack.enter_context(patch("web.routers.scanner._schedule_ai_incremental"))
        stack.enter_context(patch("web.routers.scanner.maybe_submit_video_focal"))
        stack.enter_context(patch("web.routers.scanner.reconcile_wishlist", return_value=[]))
        events = list(generate_avlist())

    done = _parse_done_event(events)
    assert done.get("unlisted_extensions") == {".iso": 1, ".strm": 1, ".vob": 3}

    # stat 失敗不得進 on_skip，也不得進 on_unlisted
    stat_dir = tmp_path / "stat_fail_dir"
    bad_file = _make_truncated(stat_dir / "stat_fail.vob", 2 * 1024 * 1024)
    real_scandir = os.scandir
    stat_called: list[bool] = []
    skipped: list[tuple[str, Exception]] = []
    unlisted: list[str] = []

    class _BadEntry:
        def __init__(self, real_entry):
            self._real = real_entry
            self.name = real_entry.name
            self.path = real_entry.path

        def is_dir(self, follow_symlinks=False):
            return self._real.is_dir(follow_symlinks=follow_symlinks)

        def is_file(self, follow_symlinks=False):
            return self._real.is_file(follow_symlinks=follow_symlinks)

        def stat(self):
            stat_called.append(True)
            raise OSError("stat failed")

    class _WrappedScandir:
        def __init__(self, target):
            self._cm = real_scandir(target)

        def __enter__(self):
            return [
                _BadEntry(e) if e.name == bad_file.name else e
                for e in self._cm.__enter__()
            ]

        def __exit__(self, exc_type, exc, tb):
            return self._cm.__exit__(exc_type, exc, tb)

    with monkeypatch.context() as mp:
        mp.setattr(gallery_scanner.os, "scandir", _WrappedScandir)
        fast_scan_directory(
            str(stat_dir),
            {".mp4"},
            min_size_bytes=0,
            on_skip=lambda p, e: skipped.append((p, e)),
            on_unlisted=unlisted.append,
        )

    assert ".vob" in DEFAULT_VIDEO_EXTENSIONS
    assert stat_called == [True]
    assert skipped == []
    assert str(bad_file) not in unlisted
