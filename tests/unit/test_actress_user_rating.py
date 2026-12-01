"""TASK-209a-T1：女優精選欄位遷移／保存保留／set_user_rating。"""
import sqlite3

from core.database import Actress, ActressRepository, init_db


_OLD_ACTRESSES_SQL = """
    CREATE TABLE actresses (
        name TEXT PRIMARY KEY,
        name_en TEXT,
        birth TEXT,
        height TEXT,
        cup TEXT,
        bust INTEGER,
        waist INTEGER,
        hip INTEGER,
        hometown TEXT,
        hobby TEXT,
        aliases TEXT DEFAULT '[]',
        agency TEXT,
        debut_work TEXT,
        tags TEXT DEFAULT '[]',
        nickname TEXT,
        blog_url TEXT,
        official_url TEXT,
        photo_source TEXT,
        primary_text_source TEXT,
        auto_focal TEXT DEFAULT '',
        crop_mode TEXT NOT NULL DEFAULT 'auto',
        photo_fp_path TEXT DEFAULT '',
        photo_fp_mtime_ns INTEGER DEFAULT 0,
        photo_fp_size INTEGER DEFAULT 0,
        face_status TEXT NOT NULL DEFAULT '',
        face_box TEXT DEFAULT '',
        face_model TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
"""


def _create_old_db(db_path):
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()
    cursor.execute(_OLD_ACTRESSES_SQL)
    cursor.execute("INSERT INTO actresses (name) VALUES (?)", ("舊女優A",))
    cursor.execute("INSERT INTO actresses (name) VALUES (?)", ("舊女優B",))
    conn.commit()
    conn.close()


def test_migration_old_db_defaults_user_rating_zero(tmp_path):
    db_path = tmp_path / "old_actress.db"
    _create_old_db(db_path)
    init_db(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT user_rating FROM actresses").fetchall()
    finally:
        conn.close()
    assert len(rows) == 2
    assert all(r[0] == 0 for r in rows)
    init_db(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT user_rating FROM actresses").fetchall()
    finally:
        conn.close()
    assert all(r[0] == 0 for r in rows)


def test_save_conflict_preserves_user_rating(tmp_path):
    db_path = tmp_path / "preserve.db"
    init_db(db_path)
    repo = ActressRepository(db_path)
    repo.save(Actress(name="金女優", height="160cm"))
    assert repo.set_user_rating("金女優", 3) is True
    repo.save(Actress(name="金女優", height="165cm", user_rating=0))
    got = repo.get_by_name("金女優")
    assert got.user_rating == 3
    assert got.height == "165cm"


def test_set_user_rating_true_false_no_stub(tmp_path):
    db_path = tmp_path / "setter.db"
    init_db(db_path)
    repo = ActressRepository(db_path)
    repo.save(Actress(name="銀女優"))
    assert repo.set_user_rating("銀女優", 2) is True
    assert repo.get_by_name("銀女優").user_rating == 2
    assert repo.set_user_rating("不存在", 3) is False
    assert repo.get_by_name("不存在") is None
