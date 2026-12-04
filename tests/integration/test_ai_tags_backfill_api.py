"""Integration tests for AI tags backfill routes + scan hook (TASK-188c-T5)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from core.ai_services import tags_backfill, tags_state
from core.ai_services.tagging_vocab import load_builtin
from core.config import load_config, save_config
from core.database import Video, VideoRepository
from core.path_utils import to_file_uri
from tests.unit._custom_source_fake import finalize_root  # noqa: PLC2701
from web.app import app

pytestmark = pytest.mark.usefixtures("isolate_reconcile_db")


def _reset_state(monkeypatch) -> None:
    for name, val in (
        ("job_lock", threading.Lock()),
        ("state_lock", threading.Lock()),
        ("stop", threading.Event()),
        ("rerun", False),
    ):
        monkeypatch.setattr(tags_backfill._SHELL, name, val)
    for name, val in (
        ("unreachable", False),
        ("last_success_at", None),
        ("last_persist_mono", None),
        ("notified", False),
        ("notification_sink", None),
        (
            "job",
            {
                "kind": None,
                "done": 0,
                "skipped": 0,
                "slow": False,
                "waiting": False,
                "stop_reason": None,
                "outcome": None,
            },
        ),
    ):
        monkeypatch.setattr(tags_state._STATE, name, val)


def _workers() -> list:
    return [t for t in threading.enumerate() if t.name == tags_backfill.THREAD_NAME]


def _join_workers(timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    for t in _workers():
        t.join(max(0.0, deadline - time.monotonic()))
        if t.is_alive():
            pytest.fail("tags-backfill worker did not finish in time")


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    _reset_state(monkeypatch)
    yield
    tags_backfill.request_stop()
    _join_workers()


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("OPENAVER_DATA_DIR", str(root))
    save_config(load_config())
    finalize_root(root)
    return root


def _enable_ollama_tags(*dirs: str):
    cfg = load_config()
    tags = cfg.setdefault("ai_services", {}).setdefault("tags", {})
    tags["enabled"] = True
    tags["provider"] = "ollama"
    tags["model"] = "m"
    if dirs:
        cfg.setdefault("gallery", {})["directories"] = list(dirs)
    save_config(cfg)


def _set_gallery_dirs(*dirs: str) -> None:
    cfg = load_config()
    cfg.setdefault("gallery", {})["directories"] = list(dirs)
    save_config(cfg)


def _reply() -> str:
    item = load_builtin()[0]
    return '{"tags":[{"tag":"%s","confidence":"high"}]}' % item.model_name


def _fake_ok_model(calls: list):
    async def fake(conn, system, user_text, poster_uri):
        calls.append((conn, system, user_text, poster_uri))
        return _reply()

    return fake


_COLORS = [(120, 80, 200), (200, 80, 120), (80, 200, 120), (200, 180, 80)]
_COLOR_N = [0]


def _seed_scoped_video(db, number: str, dir_: Path, *, cover: bool = True) -> tuple[str, Path]:
    """範圍內一部片：影片＋（可選）真實封面；回 (path, 影片所在目錄)。"""
    mp4 = dir_ / f"{number}.mp4"
    mp4.write_bytes(b"fake-video")
    cover_path = ""
    if cover:
        _COLOR_N[0] += 1
        color = _COLORS[_COLOR_N[0] % len(_COLORS)]
        jpg = dir_ / f"{number}.jpg"
        Image.new("RGB", (300, 400), color).save(jpg, format="JPEG")
        cover_path = to_file_uri(str(jpg))
    path = to_file_uri(str(mp4))
    VideoRepository(db).upsert(
        Video(path=path, number=number, cover_path=cover_path)
    )
    return path, dir_


def _seed_video(db, tmp_path, *, number: str, cover: bool = True) -> str:
    path = to_file_uri(str(tmp_path / f"{number}.mp4"))
    VideoRepository(db).upsert(
        Video(
            path=path,
            number=number,
            cover_path="cover.jpg" if cover else "",
        )
    )
    return path


@pytest.mark.parametrize("case", ["enabled", "disabled", "hook_raises"])
def test_scan_done_triggers_tags_incremental_only_when_enabled(
    case, isolate_reconcile_db, tmp_path, monkeypatch, mocker
):
    """開了 AI 標籤、按「更新片庫」→ 沒跑過的片被標；沒開卻照樣花錢；或掃描卡住不結束。"""
    from core.gallery_scanner import VideoInfo
    from web.routers.scanner import generate_avlist

    db = isolate_reconcile_db
    pending_paths = [
        _seed_video(db, tmp_path, number="PEND-001"),
        _seed_video(db, tmp_path, number="PEND-002"),
    ]
    calls: list[str] = []

    def fake_tag_one(path: str):
        calls.append(path)
        repo = VideoRepository(db)
        cur = list(repo.get_by_path(path).user_tags or [])
        repo.update_user_tags(path, cur + ["校服"], ai_tagged=True)

    monkeypatch.setattr(tags_backfill, "_tag_one", fake_tag_one)
    tags_cfg = {"ai_services": {"tags": {"enabled": case == "enabled"}},
                "gallery": {"directories": [str(tmp_path)]}}
    monkeypatch.setattr(tags_backfill, "load_config", lambda: tags_cfg)

    src = tmp_path / "src"
    src.mkdir()
    (src / "v.mp4").write_bytes(b"x" * 2048)
    out = tmp_path / "html_out"
    out.mkdir()
    scan_cfg = {
        "gallery": {
            "directories": [str(src)],
            "output_dir": str(out),
            "path_mappings": {},
            "min_size_mb": 0,
        },
        "search": {"proxy_url": ""},
        "general": {"theme": "light"},
        "scraper": {"video_extensions": [".mp4"]},
    }
    monkeypatch.setattr("web.routers.scanner.load_config", lambda: scan_cfg)
    monkeypatch.setattr("web.routers.scanner.get_db_path", lambda: tmp_path / "test.db")
    mocker.patch(
        "web.routers.scanner.VideoScanner.scan_file",
        lambda self, p, base_path=None: VideoInfo(
            path=to_file_uri(p), title="t", num="ABC-001"
        ),
    )
    mocker.patch("web.routers.scanner.HTMLGenerator")
    mocker.patch("web.routers.scanner._emit_notif")
    mocker.patch("web.routers.scanner.similar_index.schedule_incremental")

    if case == "hook_raises":
        hook = mocker.patch(
            "web.routers.scanner.tags_backfill.schedule_incremental",
            side_effect=RuntimeError("boom"),
        )
        chunks = list(generate_avlist())
        events = [
            json.loads(line[6:])
            for c in chunks
            for line in c.split("\n")
            if line.startswith("data: ")
        ]
        assert [e for e in events if e.get("type") == "done"], f"done 事件缺席：{events}"
        assert hook.call_count == 1
        return

    list(generate_avlist())
    _join_workers()

    if case == "disabled":
        assert tags_state.snapshot()["job"]["kind"] is None
        assert len(calls) == 0
        return

    assert sorted(calls) == sorted(pending_paths)
    assert len(calls) == 2
    total, pending = VideoRepository(db).count_ai_tag_progress()
    assert total == 2
    assert pending == 0


@pytest.mark.parametrize(
    "case",
    ["rebuild_keeps_user_tags", "rebuild_refused_while_running"],
)
def test_rebuild_is_additive_and_refused_while_running(
    case, isolate_reconcile_db, tmp_path, monkeypatch, data_root
):
    """按「全部重建」→ 自己打的標籤不見；或補完全庫跑到一半又按重建，進度被清掉重來。"""
    db = isolate_reconcile_db
    _enable_ollama_tags(str(tmp_path))

    tagged = _seed_video(db, tmp_path, number="TAG-001")
    pending_with = _seed_video(db, tmp_path, number="PEND-001")
    pending_empty = _seed_video(db, tmp_path, number="PEND-002")
    repo = VideoRepository(db)
    repo.update_user_tags(tagged, ["待看"], ai_tagged=True)
    repo.update_user_tags(pending_with, ["待看"])

    if case == "rebuild_keeps_user_tags":
        calls: list[str] = []

        def fake_tag_one(path: str):
            calls.append(path)
            r = VideoRepository(db)
            cur = list(r.get_by_path(path).user_tags or [])
            r.update_user_tags(path, cur + ["校服"], ai_tagged=True)

        monkeypatch.setattr(tags_backfill, "_tag_one", fake_tag_one)
        before = {
            p: list(VideoRepository(db).get_by_path(p).user_tags or [])
            for p in (tagged, pending_with, pending_empty)
        }

        with TestClient(app) as c:
            resp = c.post("/api/ai/tags/backfill/rebuild")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "status": "started"}
        _join_workers()

        for p in (tagged, pending_with, pending_empty):
            after = list(VideoRepository(db).get_by_path(p).user_tags or [])
            assert set(before[p]).issubset(set(after)), (p, before[p], after)
            assert "校服" in after
        assert VideoRepository(db).count_ai_tag_progress()[1] == 0
        return

    # rebuild_refused_while_running
    entered = threading.Event()
    release = threading.Event()

    def blocking_tag_one(path: str):
        entered.set()
        release.wait(10)
        r = VideoRepository(db)
        cur = list(r.get_by_path(path).user_tags or [])
        r.update_user_tags(path, cur + ["校服"], ai_tagged=True)

    monkeypatch.setattr(tags_backfill, "_tag_one", blocking_tag_one)

    with TestClient(app) as c:
        start = c.post("/api/ai/tags/backfill")
        assert start.status_code == 200
        assert start.json() == {"ok": True, "status": "started"}
        assert entered.wait(10), "worker did not enter stub"
        tagged_before = c.get("/api/ai/tags/backfill/status").json()["tagged"]
        rebuild = c.post("/api/ai/tags/backfill/rebuild")
        assert rebuild.status_code == 200
        assert rebuild.json() == {"ok": False, "status": "already_running"}
        tagged_after = c.get("/api/ai/tags/backfill/status").json()["tagged"]
        assert tagged_after == tagged_before
        c.post("/api/ai/tags/backfill/stop")
        release.set()
    _join_workers()


@pytest.mark.parametrize(
    "case",
    ["not_enabled", "not_configured", "nothing_to_do"],
)
def test_backfill_preflight_says_why_nothing_started(
    case, isolate_reconcile_db, tmp_path, monkeypatch, data_root
):
    """開關沒開或連線沒設好時按「補完全庫」→ 就地看到原因，不起一份馬上停的 job。"""
    calls: list[str] = []

    def fake_tag_one(path: str):
        calls.append(path)
        raise AssertionError("_tag_one must not be called")

    monkeypatch.setattr(tags_backfill, "_tag_one", fake_tag_one)

    if case == "not_enabled":
        # default: enabled false
        expected = "not_enabled"
    elif case == "not_configured":
        cfg = load_config()
        tags = cfg.setdefault("ai_services", {}).setdefault("tags", {})
        tags["enabled"] = True
        tags["provider"] = ""
        tags["model"] = ""
        save_config(cfg)
        expected = "not_configured"
    else:
        _enable_ollama_tags()
        # empty library → pending == 0
        expected = "nothing_to_do"

    with TestClient(app) as c:
        resp = c.post("/api/ai/tags/backfill")
        assert resp.status_code == 200
        assert resp.json() == {"ok": False, "status": expected}
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["running"] is False
        assert st["resumable"] is False
    assert len(calls) == 0


def test_backfill_ignores_out_of_scope_records(
    isolate_reconcile_db, tmp_path, monkeypatch, data_root
):
    """舊資料夾移出設定後更新片庫 → 範圍外舊紀錄（待跑／已跑）不再數到、不再送去試；孤庫回沒事可做。"""
    db = isolate_reconcile_db
    cur = tmp_path / "cur"
    old = tmp_path / "old"
    cur.mkdir()
    old.mkdir()
    _enable_ollama_tags()
    _set_gallery_dirs(str(cur))

    scope_path, _ = _seed_scoped_video(db, "IN-001", cur)
    out_path, _ = _seed_scoped_video(db, "OUT-001", old)
    old_tagged, _ = _seed_scoped_video(db, "OUT-002", old)
    repo = VideoRepository(db)
    repo.update_user_tags(old_tagged, ["待看"], ai_tagged=True)

    calls: list = []
    monkeypatch.setattr(
        "core.ai_services.tagging.vision_chat", _fake_ok_model(calls)
    )

    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["total"] == 1
        assert st["pending"] == 1
        resp = c.post("/api/ai/tags/backfill")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "status": "started"}
    _join_workers()

    seen = len(calls)
    assert seen == 1
    # 範圍外舊紀錄完全沒動：待跑的沒被試、已跑的時間戳還在
    assert repo.get_ai_tagged_at(out_path) is None
    after = repo.get_ai_tagged_at(old_tagged)
    assert after is not None

    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["pending"] == 0
        assert st["total"] == 1

    # 只剩範圍外舊紀錄時：補完全庫回沒事可做，不開工作
    import sqlite3

    conn = sqlite3.connect(str(db))
    try:
        conn.execute("DELETE FROM videos WHERE path = ?", (scope_path,))
        conn.commit()
    finally:
        conn.close()
    (cur / "IN-001.mp4").unlink()
    calls.clear()
    with TestClient(app) as c:
        resp = c.post("/api/ai/tags/backfill")
        assert resp.status_code == 200
        assert resp.json() == {"ok": False, "status": "nothing_to_do"}
    assert calls == []


def test_offline_folder_not_stamped_then_retried(
    isolate_reconcile_db, tmp_path, monkeypatch, data_root
):
    """NAS 沒接時更新片庫 → 該批仍計入待跑、不被誤記成跑過；封面檔不在的那部記 skip 一行；接回後下一輪照常補。"""
    db = isolate_reconcile_db
    nas = tmp_path / "nas"
    nas.mkdir()
    _enable_ollama_tags()
    _set_gallery_dirs(str(nas))

    online_path, _ = _seed_scoped_video(db, "ON-001", nas)
    off_path, off_dir = _seed_scoped_video(db, "OFF-001", nas)
    no_cover_path, _ = _seed_scoped_video(db, "no_cover_one_line", nas, cover=False)
    repo = VideoRepository(db)
    missing_cover_path = to_file_uri(str(nas / "no_cover_one_line.jpg"))
    VideoRepository(db).upsert(
        Video(path=no_cover_path, number="no_cover_one_line", cover_path=missing_cover_path)
    )

    calls: list = []
    monkeypatch.setattr(
        "core.ai_services.tagging.vision_chat", _fake_ok_model(calls)
    )

    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["pending"] == 3
        assert st["total"] == 3

    # NAS 離線：整個資料夾改名，設定（scope）不變
    gone = tmp_path / "nas_gone"
    nas.rename(gone)
    try:
        with TestClient(app) as c:
            resp = c.post("/api/ai/tags/backfill")
            assert resp.status_code == 200
            assert resp.json() == {"ok": True, "status": "started"}
        _join_workers()
    finally:
        gone.rename(nas)

    # 離線那批沒被誤記成跑過，仍計入待跑
    assert repo.get_ai_tagged_at(online_path) is None
    assert repo.get_ai_tagged_at(off_path) is None
    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["pending"] == 3

    # 接回後下一輪照常補：三部（含 no_cover 那部會再 skip）都被列入，真的都被試過
    calls.clear()
    with TestClient(app) as c:
        resp = c.post("/api/ai/tags/backfill")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "status": "started"}
    _join_workers()
    assert repo.get_ai_tagged_at(online_path) is not None
    assert repo.get_ai_tagged_at(off_path) is not None
    assert len(calls) == 2  # 接回後兩部都真的被送到模型
    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["pending"] == 0
        # 封面檔不在的那部：既有蓋章規則照舊（資料夾在就記跑過），本卡只放案例、不寫 log 斷言
        assert repo.get_ai_tagged_at(no_cover_path) is not None


def test_rebuild_keeps_out_of_scope_stamps(
    isolate_reconcile_db, tmp_path, monkeypatch, data_root
):
    """按全部重建 → 範圍外舊紀錄時間戳逐字不變，排進待跑的部數＝按前 status 的 total。"""
    db = isolate_reconcile_db
    cur = tmp_path / "cur"
    old = tmp_path / "old"
    cur.mkdir()
    old.mkdir()
    _enable_ollama_tags()
    _set_gallery_dirs(str(cur))

    done_path, _ = _seed_scoped_video(db, "IN-DONE", cur)
    pend_path, _ = _seed_scoped_video(db, "IN-PEND", cur)
    out_path, _ = _seed_scoped_video(db, "OUT-001", old)
    repo = VideoRepository(db)
    repo.update_user_tags(done_path, ["待看"], ai_tagged=True)
    repo.update_user_tags(out_path, ["舊的"], ai_tagged=True)
    out_stamp = repo.get_ai_tagged_at(out_path)
    assert out_stamp is not None
    done_stamp = repo.get_ai_tagged_at(done_path)
    assert done_stamp is not None

    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["total"] == 2
        assert st["pending"] == 1
        n = st["total"]

    seen: list = []
    real_fetch = tags_backfill._fetch_pending

    def recording_fetch(ctx):
        got = real_fetch(ctx)
        if got:
            seen.append(list(got))
        return got

    monkeypatch.setattr(tags_backfill, "_fetch_pending", recording_fetch)
    calls: list = []
    monkeypatch.setattr(
        "core.ai_services.tagging.vision_chat", _fake_ok_model(calls)
    )

    with TestClient(app) as c:
        resp = c.post("/api/ai/tags/backfill/rebuild")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "status": "started"}
    _join_workers()

    # 範圍外時間戳逐字不變；實際排進待跑的部數＝按前的 total
    assert repo.get_ai_tagged_at(out_path) == out_stamp
    assert seen, "rebuild job never fetched pending"
    assert len(seen[0]) == n
    assert len(calls) == n  # 範圍內兩部都真的被送到模型
    with TestClient(app) as c:
        st = c.get("/api/ai/tags/backfill/status").json()
        assert st["pending"] == 0
        assert st["total"] == 2
