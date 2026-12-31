"""測試 core/database/version_tracker.py（TASK-145-T2，CD-145a-10）。"""

import sqlite3

import pytest

from core.database import get_connection, init_db
from core.database.version_tracker import (
    compute_db_fingerprint,
    get_showcase_revision,
)


def test_with_block_write_bumps_revision_and_persists(tmp_path):
    """with get_connection(...) 內 INSERT、無顯式 commit → 離開 with 後 revision +1，
    且資料真的寫進 DB（證明走的是 Python 層 commit，不是 C 層靜默 commit）。
    """
    db_path = tmp_path / "test.db"
    init_db(db_path)
    start = get_showcase_revision()

    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO videos (path, number) VALUES (?, ?)",
            ("/fake/with-block.mp4", "with-block"),
        )

    assert get_showcase_revision() == start + 1

    conn = get_connection(db_path)
    row = conn.execute(
        "SELECT number FROM videos WHERE number = ?",
        ("with-block",),
    ).fetchone()
    conn.close()
    assert row == ("with-block",)


def test_with_block_exception_rolls_back_and_does_not_bump(tmp_path):
    """with 區塊內拋例外 → 資料未寫入、例外傳出、revision 不變。"""
    db_path = tmp_path / "test.db"
    init_db(db_path)
    start = get_showcase_revision()

    with pytest.raises(RuntimeError, match="boom"):
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO videos (path, number) VALUES (?, ?)",
                ("/fake/with-rollback.mp4", "with-rollback"),
            )
            raise RuntimeError("boom")

    assert get_showcase_revision() == start

    conn = get_connection(db_path)
    row = conn.execute(
        "SELECT number FROM videos WHERE number = ?",
        ("with-rollback",),
    ).fetchone()
    conn.close()
    assert row is None


def test_fingerprint_ignores_empty_wal_left_by_reader_but_sees_real_write(tmp_path):
    """大片庫使用者開片庫管理頁（背景正在讀全庫）→ 馬上切回瀏覽頁 → 片庫沒變，不該整份清單重做。
    讀取只會讓 -wal 以 0 byte 出現；真的寫進 -wal（別的程式、未經連線工廠）仍要算有變。
    """
    db_path = tmp_path / "test.db"
    init_db(db_path)
    wal_path = tmp_path / "test.db-wal"
    idle = compute_db_fingerprint(db_path)

    other = sqlite3.connect(db_path)
    try:
        other.execute("SELECT count(*) FROM videos").fetchone()
        assert wal_path.exists() and wal_path.stat().st_size == 0
        assert compute_db_fingerprint(db_path) == idle

        other.execute("INSERT INTO videos (path, number) VALUES ('/fake/a.mp4', 'a')")
        other.commit()
        assert wal_path.stat().st_size > 0
        assert compute_db_fingerprint(db_path) != idle
    finally:
        other.close()


# ============ compute_etag() (TASK-145-T3) ============

_FP = ((True, 1, 2, 3, 4), (False, 0, 0, 0, 0))
_PROJECTION = {"directories": ["/a"], "path_mappings": {}, "thumbnail_cache_enabled": False}


