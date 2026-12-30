"""精選表（video_picks）、身分、升級與原子性單元測試。

行為守衛：
- 升級同番號取最高等級（高等級先插、低的後插，防止覆蓋降級）
- 升級沒番號記位置、混合作品併入番號身分、無關片維持 0
- 升級時分組丟例外不影響開機與原有星號
- _mark_upgraded 寫完丟例外時整筆 rollback；例外物件還握著時重跑 init_db 成功且結果一致
- 升級後取消精選再叫 init_db 不復活
- set_user_rating_bulk / set_user_rating 對不存在路徑回 False、對 NULL 番號可點星與取消且重開不復活
"""

from __future__ import annotations

import sqlite3

import pytest

from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri
from core.version_group import resolve_works_bulk


def _prepare_legacy_db(db_path, videos_with_ratings: list[tuple[Video, int]]) -> None:
    """模擬舊庫：先 init_db 建 schema，再刪 video_picks_v1 標記、清空 video_picks，
    並用 SQL 直接設定 videos.user_rating。
    """
    init_db(db_path)
    repo = VideoRepository(db_path)
    for v, _ in videos_with_ratings:
        repo.upsert(v)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("DELETE FROM app_meta WHERE key = 'video_picks_v1'")
        conn.execute("DELETE FROM video_picks")
        for v, rating in videos_with_ratings:
            conn.execute(
                "UPDATE videos SET user_rating = ? WHERE path = ?",
                (rating, v.path),
            )
        conn.commit()
    finally:
        conn.close()


def _read_ratings(db_path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT path, user_rating FROM videos").fetchall()
        return {p: r for p, r in rows}
    finally:
        conn.close()


def _read_picks(db_path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT ident, rating FROM video_picks").fetchall()
        return {ident: rating for ident, rating in rows}
    finally:
        conn.close()


def _has_upgrade_flag(db_path) -> bool:
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT 1 FROM app_meta WHERE key = 'video_picks_v1'"
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def test_upgrade_takes_highest_tier_for_same_number(tmp_path):
    """高等級先插、低的後插 → 升級後同番號取最高（3），別的資料夾原本沒星的檔也拿到 3。"""
    db_path = tmp_path / "upgrade_max.db"
    d1 = tmp_path / "dir1"
    d2 = tmp_path / "dir2"
    d3 = tmp_path / "dir3"
    for d in (d1, d2, d3):
        d.mkdir()

    u_gold = to_file_uri(str(d1 / "ABC-123.mp4"))
    u_bronze = to_file_uri(str(d2 / "abc-123.mp4"))
    u_copy = to_file_uri(str(d3 / "  Abc-123  .mp4"))
    u_other = to_file_uri(str(d1 / "XYZ-999.mp4"))

    _prepare_legacy_db(db_path, [
        (Video(path=u_gold, number="ABC-123", title="g"), 3),
        (Video(path=u_bronze, number=" abc-123 ", title="b"), 1),
        (Video(path=u_copy, number="Abc-123", title="c"), 0),
        (Video(path=u_other, number="XYZ-999", title="o"), 0),
    ])

    # 插入後讀回來確認兩列 number 字串真的不同（只差大小寫與空白）
    conn = sqlite3.connect(str(db_path))
    try:
        nums = {
            p: n
            for p, n in conn.execute("SELECT path, number FROM videos").fetchall()
        }
    finally:
        conn.close()
    assert nums[u_gold] != nums[u_bronze]
    assert nums[u_gold].strip().upper() == nums[u_bronze].strip().upper()

    init_db(db_path)

    ratings = _read_ratings(db_path)
    assert ratings[u_gold] == 3
    assert ratings[u_bronze] == 3
    assert ratings[u_copy] == 3
    assert ratings[u_other] == 0

    picks = _read_picks(db_path)
    assert picks == {"n:ABC-123": 3}


def test_upgrade_loose_and_mixed_work(tmp_path):
    """沒番號單片記 p:；混合作品（cd1 有番號、cd2 number=None 同資料夾）只併進 n:。"""
    db_path = tmp_path / "upgrade_mixed.db"
    d_mix = tmp_path / "mix"
    d_other = tmp_path / "other"
    d_solo = tmp_path / "solo"
    for d in (d_mix, d_other, d_solo):
        d.mkdir()

    u_cd1 = to_file_uri(str(d_mix / "ABC-123-cd1.mp4"))
    u_cd2 = to_file_uri(str(d_mix / "ABC-123-cd2.mp4"))
    u_other = to_file_uri(str(d_other / "ABC-123.mp4"))
    u_solo = to_file_uri(str(d_solo / "NO-NUM.mp4"))
    u_untouched = to_file_uri(str(d_solo / "UNTOUCHED.mp4"))

    _prepare_legacy_db(db_path, [
        (Video(path=u_cd1, number="ABC-123", title="cd1"), 0),
        (Video(path=u_cd2, number=None, title="cd2"), 2),
        (Video(path=u_other, number="ABC-123", title="other"), 0),
        (Video(path=u_solo, number=None, title="solo"), 1),
        (Video(path=u_untouched, number=None, title="untouched"), 0),
    ])

    # 先確認 cd1 與 cd2 真的被分在同一張卡
    repo = VideoRepository(db_path)
    works = resolve_works_bulk(repo, [u_cd2], {})
    w = works[u_cd2]
    assert w is not None
    card_paths = {m.path for v in w.versions for m in v.members}
    assert {u_cd1, u_cd2}.issubset(card_paths)

    init_db(db_path)

    ratings = _read_ratings(db_path)
    assert ratings[u_cd1] == 2
    assert ratings[u_other] == 2
    assert ratings[u_cd2] == 0
    assert ratings[u_solo] == 1
    assert ratings[u_untouched] == 0

    picks = _read_picks(db_path)
    assert picks == {
        "n:ABC-123": 2,
        f"p:{u_solo}": 1,
    }


def test_upgrade_survives_grouping_error(tmp_path, monkeypatch):
    """升級時分組丟例外 → 升級照樣完成、原本有星的都還有星（沒番號退回記 p:）。"""
    db_path = tmp_path / "upgrade_group_err.db"
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()

    u_num1 = to_file_uri(str(d1 / "DEF-001.mp4"))
    u_num2 = to_file_uri(str(d2 / "DEF-001.mp4"))
    u_loose = to_file_uri(str(d1 / "LOOSE-cd2.mp4"))

    _prepare_legacy_db(db_path, [
        (Video(path=u_num1, number="DEF-001", title="n1"), 2),
        (Video(path=u_num2, number="DEF-001", title="n2"), 0),
        (Video(path=u_loose, number=None, title="loose"), 3),
    ])

    def _boom(*args, **kwargs):
        raise RuntimeError("grouping boom")

    with monkeypatch.context() as m:
        m.setattr("core.version_group.resolve_works_bulk", _boom)
        init_db(db_path)

    ratings = _read_ratings(db_path)
    assert ratings[u_num1] == 2
    assert ratings[u_num2] == 2
    assert ratings[u_loose] == 3

    picks = _read_picks(db_path)
    assert picks == {
        "n:DEF-001": 2,
        f"p:{u_loose}": 3,
    }
    assert _has_upgrade_flag(db_path)


def test_upgrade_rollback_on_mark_upgraded_failure_and_rerun(tmp_path, monkeypatch):
    """_mark_upgraded 寫完後丟例外 → 整筆 rollback；例外物件還握著時馬上重跑 init_db 成功且結果＝一次做完。"""
    from core.database import picks as picks_mod

    db_path = tmp_path / "upgrade_rollback.db"
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()

    u1 = to_file_uri(str(d1 / "RB-001.mp4"))
    u2 = to_file_uri(str(d2 / "RB-001.mp4"))

    _prepare_legacy_db(db_path, [
        (Video(path=u1, number="RB-001", title="1"), 2),
        (Video(path=u2, number="RB-001", title="2"), 0),
    ])

    real_mark = picks_mod._mark_upgraded

    def _fail_after_mark(conn):
        real_mark(conn)
        raise RuntimeError("boom after mark")

    with monkeypatch.context() as m:
        m.setattr(picks_mod, "_mark_upgraded", _fail_after_mark)
        with pytest.raises(RuntimeError, match="boom after mark") as excinfo:
            init_db(db_path)
        assert excinfo.value is not None
        # 握著 excinfo 期間：video_picks 空、無標記、副本原樣
        assert _read_ratings(db_path) == {u1: 2, u2: 0}
        assert _read_picks(db_path) == {}
        assert not _has_upgrade_flag(db_path)

    # 例外物件 excinfo 還在，馬上重跑 init_db 必須成功且無鎖死
    assert excinfo.value is not None
    init_db(db_path)

    assert _read_ratings(db_path) == {u1: 2, u2: 2}
    assert _read_picks(db_path) == {"n:RB-001": 2}
    assert _has_upgrade_flag(db_path)


def test_unpick_after_upgrade_does_not_come_back_on_reinit(tmp_path):
    """升級後取消精選，再叫 init_db → 不回來。"""
    db_path = tmp_path / "upgrade_unpick.db"
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()

    u1 = to_file_uri(str(d1 / "RE-001.mp4"))
    u2 = to_file_uri(str(d2 / "RE-001.mp4"))

    _prepare_legacy_db(db_path, [
        (Video(path=u1, number="RE-001", title="1"), 3),
        (Video(path=u2, number="RE-001", title="2"), 0),
    ])
    init_db(db_path)
    assert _read_ratings(db_path) == {u1: 3, u2: 3}

    repo = VideoRepository(db_path)
    assert repo.set_user_rating(u1, 0) is True
    assert _read_ratings(db_path) == {u1: 0, u2: 0}
    assert _read_picks(db_path) == {}

    init_db(db_path)
    assert _read_ratings(db_path) == {u1: 0, u2: 0}
    assert _read_picks(db_path) == {}


def test_set_user_rating_bulk_edge_cases(tmp_path):
    """空 paths 回 {}；不存在路徑回 False；number=None 的列記位置且取消後不再復活。"""
    db_path = tmp_path / "bulk_edges.db"
    init_db(db_path)
    repo = VideoRepository(db_path)

    assert repo.set_user_rating_bulk([], 3) == {}

    u_none = to_file_uri(str(tmp_path / "NO-NUM.mp4"))
    u_missing = to_file_uri(str(tmp_path / "MISSING.mp4"))
    repo.upsert(Video(path=u_none, number=None, title="none"))

    res = repo.set_user_rating_bulk([u_none, u_missing], 2)
    assert res == {u_none: True, u_missing: False}
    assert _read_ratings(db_path) == {u_none: 2}
    assert _read_picks(db_path) == {f"p:{u_none}": 2}

    assert repo.set_user_rating_bulk([u_none], 0) == {u_none: True}
    assert _read_picks(db_path) == {}
    assert _read_ratings(db_path) == {u_none: 0}

    init_db(db_path)
    assert _read_picks(db_path) == {}
    assert _read_ratings(db_path) == {u_none: 0}


def _star(repo: VideoRepository, path: str, rating: int) -> None:
    assert repo.set_user_rating_bulk([path], rating) == {path: True}


def _read_numbers(db_path) -> dict[str, str | None]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT path, number FROM videos").fetchall()
        return {p: n for p, n in rows}
    finally:
        conn.close()


@pytest.mark.parametrize(
    "case",
    [
        "not_upgraded",
        "rescan_batch",
        "insert_if_ignore",
        "renumber_batch",
        "renumber_upsert",
        "renumber_repath",
        "number_lost_and_back",
        "fix_numbers_api",
        "move_repath",
        "move_path_only",
        "move_collision",
    ],
)
def test_copy_follows_picks(tmp_path, monkeypatch, case):
    """新增、重掃、改番號、改路徑後副本照現在的身分亮，精選表本身不動；未升級庫不裝 trigger。"""
    from fastapi.testclient import TestClient

    db_path = tmp_path / f"{case}.db"
    init_db(db_path)
    repo = VideoRepository(db_path)

    def _u(rel: str) -> str:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return to_file_uri(str(p))

    if case == "not_upgraded":
        a = _u("a.mp4")
        repo.upsert(Video(path=a, number="OLD-1", title="a"))
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute("DELETE FROM app_meta WHERE key = 'video_picks_v1'")
            conn.execute("UPDATE videos SET user_rating = 3 WHERE path = ?", (a,))
            conn.commit()
        finally:
            conn.close()
        repo.upsert(Video(path=a, number="NEW-1", title="a"))
        assert _read_ratings(db_path)[a] == 3
        return

    if case == "rescan_batch":
        ax, ay, al, bl, cx, cl = (
            _u("a/x.mp4"),
            _u("a/y.mp4"),
            _u("a/l.mp4"),
            _u("b/l.mp4"),
            _u("c/x.mp4"),
            _u("c/l.mp4"),
        )
        repo.upsert_batch([
            Video(path=ax, number="ABC-1", title="ax"),
            Video(path=ay, number="ABC-2", title="ay"),
            Video(path=al, number=None, title="al"),
            Video(path=bl, number=None, title="bl"),
        ])
        _star(repo, ax, 2)
        _star(repo, ay, 3)
        _star(repo, ay, 0)
        _star(repo, al, 1)
        _star(repo, bl, 3)
        _star(repo, bl, 0)
        picks_before = _read_picks(db_path)
        repo.delete_by_paths([ax, ay, al, bl])
        repo.upsert_batch([
            Video(path=ax, number="ABC-1", title="ax"),
            Video(path=ay, number="ABC-2", title="ay"),
            Video(path=al, number=None, title="al"),
            Video(path=bl, number=None, title="bl"),
            Video(path=cx, number="abc-1 ", title="cx"),
            Video(path=cl, number=None, title="cl"),
        ])
        assert _read_numbers(db_path)[cx] == "abc-1 "
        ratings = _read_ratings(db_path)
        assert [ratings[p] for p in (ax, ay, al, bl, cx, cl)] == [2, 0, 1, 0, 2, 0]
        assert _read_picks(db_path) == picks_before
        return

    if case == "insert_if_ignore":
        a, z = _u("a.mp4"), _u("z.mp4")
        repo.upsert(Video(path=a, number="ABC-1", title="a"))
        _star(repo, a, 2)
        picks_before = _read_picks(db_path)
        assert repo.insert_if_ignore(Video(path=z, number="ABC-1", title="z")) is True
        assert _read_ratings(db_path)[z] == 2
        assert _read_picks(db_path) == picks_before
        return

    if case in ("renumber_batch", "renumber_upsert", "renumber_repath"):
        y, m, n = _u("y.mp4"), _u("m.mp4"), _u("n.mp4")
        repo.upsert_batch([
            Video(path=y, number="NEW-1", title="y"),
            Video(path=m, number="OLD-1", title="m"),
            Video(path=n, number="OLD-2", title="n"),
        ])
        _star(repo, y, 3)
        _star(repo, m, 1)
        _star(repo, n, 2)
        picks_before = _read_picks(db_path)
        if case == "renumber_batch":
            repo.upsert_batch([
                Video(path=m, number="NEW-1", title="m"),
                Video(path=n, number="NONE-1", title="n"),
            ])
            tm, tn = m, n
        elif case == "renumber_upsert":
            repo.upsert(Video(path=m, number="NEW-1", title="m"))
            repo.upsert(Video(path=n, number="NONE-1", title="n"))
            tm, tn = m, n
        else:
            tm, tn = _u("m.mkv"), _u("n.mkv")
            repo.repath(m, tm, Video(path=tm, number="NEW-1", title="m"))
            repo.repath(n, tn, Video(path=tn, number="NONE-1", title="n"))
        ratings = _read_ratings(db_path)
        assert ratings[tm] == 3
        assert ratings[tn] == 0
        assert _read_picks(db_path) == picks_before
        return

    if case == "number_lost_and_back":
        a, o, b = _u("a.mp4"), _u("o.mp4"), _u("b.mp4")
        repo.upsert_batch([
            Video(path=a, number=None, title="a"),
            Video(path=o, number="AAA-1", title="o"),
            Video(path=b, number="BBB-1", title="b"),
        ])
        _star(repo, a, 1)
        _star(repo, o, 3)
        _star(repo, b, 2)
        picks_before = _read_picks(db_path)
        repo.upsert(Video(path=a, number="AAA-1", title="a"))
        assert _read_ratings(db_path)[a] == 3
        assert _read_picks(db_path) == picks_before
        repo.upsert_batch([
            Video(path=a, number=None, title="a"),
            Video(path=b, number=None, title="b"),
        ])
        ratings = _read_ratings(db_path)
        assert ratings[a] == 1
        assert ratings[b] == 0
        assert _read_picks(db_path) == picks_before
        repo.upsert_batch([
            Video(path=a, number="AAA-1", title="a"),
            Video(path=b, number="BBB-1", title="b"),
        ])
        ratings = _read_ratings(db_path)
        assert ratings[a] == 3
        assert ratings[b] == 2
        assert _read_picks(db_path) == picks_before
        return

    if case == "fix_numbers_api":
        r, a, b = _u("r.mp4"), _u("a.mp4"), _u("b.mp4")
        repo.upsert_batch([
            Video(path=r, number="ABC-123", title="r"),
            Video(path=a, number="TKABC-123", title="a"),
            Video(path=b, number="TKDEF-456", title="b"),
        ])
        _star(repo, r, 3)
        _star(repo, a, 1)
        _star(repo, b, 2)
        picks_before = _read_picks(db_path)
        monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
        from web.app import app

        client = TestClient(app)
        preview = client.post("/api/collection/fix-numbers/preview", json={"rules": []})
        assert preview.status_code == 200
        ids = [item["id"] for item in preview.json()["affected"]]
        assert len(ids) == 2
        applied = client.post("/api/collection/fix-numbers/apply", json={"ids": ids})
        assert applied.status_code == 200
        assert applied.json()["updated"] == 2
        ratings = _read_ratings(db_path)
        assert ratings[a] == 3
        assert ratings[b] == 0
        assert _read_picks(db_path) == picks_before
        return

    if case == "move_repath":
        a_s, a_s2, b_s = _u("a/s.mp4"), _u("a/s2.mp4"), _u("b/s.mp4")
        repo.upsert_batch([
            Video(path=a_s, number=None, title="as"),
            Video(path=b_s, number=None, title="bs"),
        ])
        _star(repo, a_s, 2)
        _star(repo, b_s, 3)
        picks_before = _read_picks(db_path)
        repo.repath(a_s, a_s2, Video(path=a_s2, number=None, title="as"))
        ratings = _read_ratings(db_path)
        assert ratings[a_s2] == 0
        assert ratings[b_s] == 3
        assert _read_picks(db_path) == picks_before
        repo.repath(a_s2, a_s, Video(path=a_s, number=None, title="as"))
        ratings = _read_ratings(db_path)
        assert ratings[a_s] == 2
        assert ratings[b_s] == 3
        assert _read_picks(db_path) == picks_before
        return

    if case == "move_path_only":
        a_s, a_s2 = _u("a/s.mp4"), _u("a/s2.mp4")
        repo.upsert(Video(path=a_s, number=None, title="as"))
        _star(repo, a_s, 2)
        picks_before = _read_picks(db_path)
        assert repo.repath_path_only(a_s, a_s2) is True
        assert _read_ratings(db_path)[a_s2] == 0
        assert _read_picks(db_path) == picks_before
        assert repo.repath_path_only(a_s2, a_s) is True
        assert _read_ratings(db_path)[a_s] == 2
        assert _read_picks(db_path) == picks_before
        return

    if case == "move_collision":
        a, b = _u("a.mp4"), _u("b.mp4")
        repo.upsert_batch([
            Video(path=a, number=None, title="a"),
            Video(path=b, number=None, title="b"),
        ])
        _star(repo, a, 3)
        _star(repo, b, 1)
        picks_before = _read_picks(db_path)
        repo.repath(a, b, Video(path=b, number=None, title="b"))
        assert _read_ratings(db_path)[b] == 1
        assert _read_picks(db_path) == picks_before
        return


def test_startup_realigns_copies_written_by_old_build(tmp_path, monkeypatch, temp_config_path):
    """裝回舊版清列重掃寫成 user_rating=0，再升回來啟動時自動對齊精選表。"""
    import json

    from fastapi.testclient import TestClient

    import core.database.connection as db_connection
    from web.app import app

    media_dir = tmp_path / "media"
    media_dir.mkdir()
    uri = to_file_uri(str(media_dir / "ABC-123.mp4"))

    cfg = json.loads(temp_config_path.read_text(encoding="utf-8"))
    cfg.setdefault("gallery", {})["directories"] = [
        {"path": str(media_dir), "readonly": False}
    ]
    temp_config_path.write_text(json.dumps(cfg), encoding="utf-8")

    db_path = tmp_path / "startup_realign.db"
    monkeypatch.setattr(db_connection, "get_db_path", lambda: db_path)
    monkeypatch.setattr("core.access_auth.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.app._nfo_backfill_sync", lambda *a, **kw: 0)
    monkeypatch.setattr("web.app.startup_reconnect", lambda *a, **kw: None)

    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert(Video(path=uri, number="ABC-123", title="abc"))
    _star(repo, uri, 2)
    assert _read_picks(db_path) == {"n:ABC-123": 2}
    assert _read_ratings(db_path)[uri] == 2

    # 模擬舊版（沒有 trigger）刪列再插回
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("DELETE FROM videos WHERE path = ?", (uri,))
        conn.execute(
            "INSERT INTO videos (path, number, title) VALUES (?, ?, ?)",
            (uri, "ABC-123", "abc"),
        )
        conn.commit()
    finally:
        conn.close()
    assert _read_ratings(db_path)[uri] == 0

    with TestClient(app) as client:
        resp = client.get("/api/showcase/videos")
        assert resp.status_code == 200
        items = resp.json().get("videos", [])
        target = next(v for v in items if v["path"] == uri)
        assert target["user_rating"] == 2
        assert _read_picks(db_path) == {"n:ABC-123": 2}
