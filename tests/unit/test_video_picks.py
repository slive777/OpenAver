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
