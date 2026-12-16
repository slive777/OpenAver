"""TASK-220-T3c：合併兩張女優卡（預算①～③）。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.actress_face import current_photo_fp
from core.actress_photo import get_local_photo_path, lookup_scanned_photo, scan_local_photos
from core.database import (
    Actress,
    ActressRepository,
    AliasRepository,
    Video,
    VideoRepository,
    init_db,
)
from core.organizer import sanitize_filename
from core.path_utils import to_file_uri


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "actress_edit_merge.db"
    init_db(path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: path)
    return path


@pytest.fixture
def gfriends_dir(tmp_path, monkeypatch):
    d = tmp_path / "Gfriends"
    d.mkdir()
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", d)
    return d


def _card(db_path, name: str, **fields) -> None:
    ActressRepository(db_path).save(Actress(name=name, **fields))


def _group(db_path, primary: str, aliases: list[str]) -> None:
    AliasRepository(db_path).add(primary, aliases)


def _video(db_path, actresses: list[str], suffix: str = "") -> None:
    label = "+".join(actresses) + suffix
    VideoRepository(db_path).upsert(Video(
        path=to_file_uri(str(db_path.parent / f"v-{label}.mp4")),
        title=f"t-{label}",
        actresses=list(actresses),
    ))


def _write_photo(gfriends_dir: Path, name: str, data: bytes = b"photo-bytes") -> Path:
    path = gfriends_dir / f"{sanitize_filename(name)}.jpg"
    path.write_bytes(data)
    return path


def _snap_aliases(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT primary_name, aliases, source FROM actress_aliases ORDER BY primary_name"
        ).fetchall()
        return [(p, json.loads(a) if a else [], s) for p, a, s in rows]
    finally:
        conn.close()


def _snap_actresses(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(actresses)").fetchall()]
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM actresses ORDER BY name"
        ).fetchall()
        return cols, [tuple(r) for r in rows]
    finally:
        conn.close()


def _snap_videos_bytes(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute("SELECT * FROM videos ORDER BY path").fetchall()
    finally:
        conn.close()


def _snap_tables(db_path):
    return _snap_aliases(db_path), _snap_actresses(db_path)


def _row_by_name(cols, rows, name: str):
    idx = cols.index("name")
    for r in rows:
        if r[idx] == name:
            return dict(zip(cols, r, strict=True))
    return None


def _photo_bytes(name: str):
    p = get_local_photo_path(name)
    if p is None:
        return None
    return p.read_bytes()


def _gfriends_listing(gfriends_dir: Path):
    if not gfriends_dir.exists():
        return []
    return sorted(p.name for p in gfriends_dir.iterdir() if p.is_file())


def _lookup_fp(name: str):
    local = get_local_photo_path(name)
    scanned = lookup_scanned_photo(scan_local_photos(), name)

    def _norm(entry):
        if entry is None:
            return None
        if isinstance(entry, tuple):
            return (str(entry[0]), entry[0].read_bytes())
        return (str(entry), entry.read_bytes())

    return _norm(local), _norm(scanned)


def _resolved_video_count(db_path, name: str) -> int:
    from core import actress_edit as ae

    conn = ae.connection.get_connection()
    try:
        return ae._video_count_resolved(conn.cursor(), name)
    finally:
        conn.close()


def _seed_ab(db_path, gfriends_dir):
    """DoD 夾具：A／B 互補欄位、各有組與照片，含一部同掛兩名的片。"""
    _card(
        db_path, "A",
        height="160cm", cup="", hometown="Tokyo",
        agency=None, debut_work="",
        tags=[],
        hobby="reading",
        photo_source="gfriends-A", primary_text_source="wiki",
    )
    repo = ActressRepository(db_path)
    repo.set_user_rating("A", 1)
    _write_photo(gfriends_dir, "A", b"photo-A-unique-bytes")
    _group(db_path, "A", ["a1"])

    _card(
        db_path, "B",
        height="999cm", cup="D", hometown="",
        agency="S1", debut_work="First",
        tags=["tag-b"],
        name_en="Bee",
        hobby="swimming",
        photo_source="gfriends-B", primary_text_source="xcity",
    )
    repo.set_user_rating("B", 3)
    repo.update_manual_focal("B", "0.1111,0.2222")
    b_photo = _write_photo(gfriends_dir, "B", b"photo-B-unique-bytes")
    fp = current_photo_fp("B")
    assert fp is not None
    repo.update_face_result(
        "B", "ok", "0.5000,0.5000,0.2000", "test-model",
        fp[0], fp[1], fp[2],
    )
    _group(db_path, "B", ["b1"])

    _video(db_path, ["A"], suffix="-only-A")
    _video(db_path, ["B"], suffix="-only-B")
    _video(db_path, ["A", "B"], suffix="-both")
    return b_photo


def _inject_delete_drop_error(ae, drop_name: str):
    """在刪除被丟棄列之後／當下丟例外（commit 前最後一個寫入）。"""
    real_get = ae.connection.get_connection

    class _CursorProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)
            object.__setattr__(self, "_armed", False)

        def execute(self, sql, parameters=()):
            result = self._real.execute(sql, parameters)
            if (
                isinstance(sql, str)
                and "DELETE FROM actresses" in sql
                and parameters
                and parameters[0] == drop_name
            ):
                object.__setattr__(self, "_armed", True)
                raise RuntimeError("injected-delete-drop")
            return result

        def __getattr__(self, name):
            return getattr(self._real, name)

    class _ConnProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def cursor(self):
            return _CursorProxy(self._real.cursor())

        def __getattr__(self, name):
            return getattr(self._real, name)

    def _wrapped():
        return _ConnProxy(real_get())

    ae.connection.get_connection = _wrapped
    return real_get


def _inject_commit_error(ae):
    """讓 commit() 本身丟例外。"""
    real_get = ae.connection.get_connection

    class _ConnProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def commit(self):
            raise RuntimeError("injected-commit")

        def __getattr__(self, name):
            return getattr(self._real, name)

    def _wrapped():
        return _ConnProxy(real_get())

    ae.connection.get_connection = _wrapped
    return real_get


# ---------------------------------------------------------------------------
# 預算①：欄位、精選、片數與照片跟隨
# ---------------------------------------------------------------------------

def test_merge_fields_rating_and_photo_follow(db_path, gfriends_dir):
    from core import actress_edit as ae

    _seed_ab(db_path, gfriends_dir)
    a_photo_before = _photo_bytes("A")
    assert a_photo_before == b"photo-A-unique-bytes"
    videos_before = _snap_videos_bytes(db_path)
    # 聯集去重：A-only + B-only + both = 3（不是相加 4）
    before_a_count = _resolved_video_count(db_path, "A")
    before_b_count = _resolved_video_count(db_path, "B")
    union_expected = 3
    assert before_a_count == 2
    assert before_b_count == 2

    cols_before, rows_before = _snap_actresses(db_path)
    a_before = _row_by_name(cols_before, rows_before, "A")

    status, body = ae.merge_cards("A", "B", "A")
    assert status == 200
    assert body["success"] is True
    assert body["actress_name"] == "A"
    assert body["removed"] == "B"

    cols, rows = _snap_actresses(db_path)
    assert _row_by_name(cols, rows, "B") is None
    a_row = _row_by_name(cols, rows, "A")
    assert a_row is not None
    # K 原非空不變（含與 D 同欄都有值的 height／hobby，防覆蓋）
    assert a_row["height"] == "160cm"
    assert a_row["hobby"] == "reading"
    assert a_row["hometown"] == "Tokyo"
    assert a_row["primary_text_source"] == "wiki"
    # 空欄補上
    assert a_row["cup"] == "D"
    assert a_row["agency"] == "S1"
    assert a_row["debut_work"] == "First"
    assert a_row["name_en"] == "Bee"
    tags = a_row["tags"]
    if isinstance(tags, str):
        tags = json.loads(tags)
    assert tags == ["tag-b"]
    assert a_row["user_rating"] == 3
    # K 有照片 → 對焦不被 D 覆蓋、照片位元組不變、D 照片清掉
    assert a_row["auto_focal"] == a_before["auto_focal"]
    assert a_row["crop_mode"] == a_before["crop_mode"]
    assert _photo_bytes("A") == a_photo_before
    assert get_local_photo_path("B") is None
    assert "B.jpg" not in _gfriends_listing(gfriends_dir)

    rec = AliasRepository(db_path).get_by_primary("A")
    assert rec is not None
    assert set(rec.aliases) == {"a1", "b1", "B"}
    assert AliasRepository(db_path).get_by_primary("B") is None
    assert _resolved_video_count(db_path, "A") == union_expected
    assert _snap_videos_bytes(db_path) == videos_before

    # keep=B 對稱：重建夾具
    for p in gfriends_dir.iterdir():
        p.unlink()
    # 清庫重種
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM actresses")
    conn.execute("DELETE FROM actress_aliases")
    conn.execute("DELETE FROM videos")
    conn.commit()
    conn.close()
    _seed_ab(db_path, gfriends_dir)
    b_bytes = _photo_bytes("B")
    status2, body2 = ae.merge_cards("A", "B", "B")
    assert status2 == 200
    assert body2["actress_name"] == "B"
    assert body2["removed"] == "A"
    cols2, rows2 = _snap_actresses(db_path)
    assert _row_by_name(cols2, rows2, "A") is None
    b_row = _row_by_name(cols2, rows2, "B")
    assert b_row["cup"] == "D"
    assert b_row["agency"] == "S1"
    assert b_row["height"] == "999cm"  # K 原非空不變
    assert b_row["hobby"] == "swimming"
    assert b_row["hometown"] == "Tokyo"  # 從 A 補
    assert b_row["user_rating"] == 3
    assert _photo_bytes("B") == b_bytes
    rec_b = AliasRepository(db_path).get_by_primary("B")
    assert rec_b is not None
    assert set(rec_b.aliases) == {"a1", "b1", "A"}

    # (c) A 無照片、B 有 → 照片與對焦跟來
    for p in list(gfriends_dir.iterdir()):
        p.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM actresses")
    conn.execute("DELETE FROM actress_aliases")
    conn.execute("DELETE FROM videos")
    conn.commit()
    conn.close()
    _card(db_path, "A", height="160cm")
    _card(db_path, "B", cup="C", photo_source="from-B")
    repo = ActressRepository(db_path)
    repo.update_manual_focal("B", "0.3333,0.4444")
    b_photo = _write_photo(gfriends_dir, "B", b"only-B-photo-bytes")
    fp = current_photo_fp("B")
    assert fp is not None
    repo.update_face_result(
        "B", "ok", "0.1000,0.2000,0.3000", "m1",
        fp[0], fp[1], fp[2],
    )
    _group(db_path, "A", ["a1"])
    _group(db_path, "B", ["b1"])
    status3, _ = ae.merge_cards("A", "B", "A")
    assert status3 == 200
    a_path = get_local_photo_path("A")
    assert a_path is not None
    assert a_path.read_bytes() == b"only-B-photo-bytes"
    assert get_local_photo_path("B") is None
    cols3, rows3 = _snap_actresses(db_path)
    a_c = _row_by_name(cols3, rows3, "A")
    assert a_c["auto_focal"] == "0.3333,0.4444"
    assert a_c["crop_mode"] == "manual"
    assert a_c["photo_source"] == "from-B"
    assert a_c["face_status"] != ""
    assert (
        a_c["photo_fp_path"],
        a_c["photo_fp_mtime_ns"],
        a_c["photo_fp_size"],
    ) == current_photo_fp("A")


# ---------------------------------------------------------------------------
# 預算②：原子性與同檔照片
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("inject", ["delete_drop", "commit"])
@pytest.mark.parametrize("keep", ["A", "B"])
def test_merge_atomic_and_same_file_photo(db_path, gfriends_dir, inject, keep):
    from core import actress_edit as ae

    # --- 一般兩檔：注入例外 → 兩卡兩組兩照片同前 ---
    _seed_ab(db_path, gfriends_dir)
    before_tables = _snap_tables(db_path)
    before_listing = _gfriends_listing(gfriends_dir)
    before_a = _photo_bytes("A")
    before_b = _photo_bytes("B")
    drop = "B" if keep == "A" else "A"

    if inject == "delete_drop":
        real_get = _inject_delete_drop_error(ae, drop)
        err = "injected-delete-drop"
    else:
        real_get = _inject_commit_error(ae)
        err = "injected-commit"
    try:
        with pytest.raises(RuntimeError, match=err):
            ae.merge_cards("A", "B", keep)
    finally:
        ae.connection.get_connection = real_get

    assert _snap_tables(db_path) == before_tables
    assert _photo_bytes("A") == before_a
    assert _photo_bytes("B") == before_b
    assert _gfriends_listing(gfriends_dir) == before_listing

    # 清乾淨後測同檔 A/B ↔ A B
    for p in list(gfriends_dir.iterdir()):
        p.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM actresses")
    conn.execute("DELETE FROM actress_aliases")
    conn.execute("DELETE FROM videos")
    conn.commit()
    conn.close()

    name_slash = "A/B"
    name_space = "A B"
    _card(db_path, name_slash, height="155cm")
    _card(db_path, name_space, cup="E")
    photo = _write_photo(gfriends_dir, name_slash, b"same-file-merge-bytes")
    old_bytes = photo.read_bytes()
    assert sanitize_filename(name_slash) == sanitize_filename(name_space) == "A B"
    _group(db_path, name_slash, ["x1"])
    _group(db_path, name_space, ["y1"])

    keep_name = name_slash if keep == "A" else name_space
    other_name = name_space if keep == "A" else name_slash
    # keep 參數用字面卡名
    status, body = ae.merge_cards(name_slash, name_space, keep_name)
    assert status == 200
    assert body["actress_name"] == keep_name
    assert body["removed"] == other_name

    found = get_local_photo_path(keep_name)
    assert found is not None
    assert found.read_bytes() == old_bytes
    scanned = lookup_scanned_photo(scan_local_photos(), keep_name)
    assert scanned is not None
    assert scanned[0].read_bytes() == old_bytes
    assert len(_gfriends_listing(gfriends_dir)) == 1
    cols, rows = _snap_actresses(db_path)
    assert _row_by_name(cols, rows, other_name) is None
    assert _row_by_name(cols, rows, keep_name) is not None

    # 同檔路徑再注入例外：查找結果逐卡同前
    # 重建同檔夾具
    for p in list(gfriends_dir.iterdir()):
        p.unlink()
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM actresses")
    conn.execute("DELETE FROM actress_aliases")
    conn.commit()
    conn.close()
    _card(db_path, name_slash)
    _card(db_path, name_space)
    _write_photo(gfriends_dir, name_slash, b"same-file-merge-bytes")
    _group(db_path, name_slash, ["x1"])
    _group(db_path, name_space, ["y1"])

    before_tables2 = _snap_tables(db_path)
    before_fp = {
        name_slash: _lookup_fp(name_slash),
        name_space: _lookup_fp(name_space),
    }
    before_listing2 = _gfriends_listing(gfriends_dir)

    if inject == "delete_drop":
        real_get2 = _inject_delete_drop_error(ae, other_name)
        err2 = "injected-delete-drop"
    else:
        real_get2 = _inject_commit_error(ae)
        err2 = "injected-commit"
    try:
        with pytest.raises(RuntimeError, match=err2):
            ae.merge_cards(name_slash, name_space, keep_name)
    finally:
        ae.connection.get_connection = real_get2

    assert _snap_tables(db_path) == before_tables2
    assert _lookup_fp(name_slash) == before_fp[name_slash]
    assert _lookup_fp(name_space) == before_fp[name_space]
    assert _gfriends_listing(gfriends_dir) == before_listing2


# ---------------------------------------------------------------------------
# 預算③：組聯集與拒絕
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    "d5_member",
    "alias_taken",
    "group_owned",
    "group_owned_merge_primary",
    "keep_invalid",
])
def test_merge_group_union_and_rejects(db_path, gfriends_dir, case):
    from core import actress_edit as ae

    if case == "d5_member":
        _card(db_path, "A", height="160cm")
        _card(db_path, "B", cup="C")
        _group(db_path, "A", ["B", "a1"])
        before = _snap_tables(db_path)
        status, body = ae.merge_cards("A", "B", "A")
        assert status == 200
        assert body["removed"] == "B"
        cols, rows = _snap_actresses(db_path)
        assert _row_by_name(cols, rows, "B") is None
        assert _row_by_name(cols, rows, "A") is not None
        rec = AliasRepository(db_path).get_by_primary("A")
        assert rec is not None
        assert set(rec.aliases) == {"a1", "B"}
        assert "A" not in rec.aliases
        # 反向：B 在 A 組、從 B 呼叫
        conn = sqlite3.connect(str(db_path))
        conn.execute("DELETE FROM actresses")
        conn.execute("DELETE FROM actress_aliases")
        conn.commit()
        conn.close()
        _card(db_path, "A")
        _card(db_path, "B")
        _group(db_path, "A", ["B", "a1"])
        status2, body2 = ae.merge_cards("B", "A", "B")
        assert status2 == 200
        assert body2["actress_name"] == "B"
        rec2 = AliasRepository(db_path).get_by_primary("B")
        assert rec2 is not None
        assert set(rec2.aliases) == {"a1", "A"}
        return

    if case == "alias_taken":
        _card(db_path, "A")
        _card(db_path, "B")
        _card(db_path, "P")
        _group(db_path, "P", ["B", "p1"])
        _group(db_path, "A", ["a1"])
        before = _snap_tables(db_path)
        status, body = ae.merge_cards("A", "B", "A")
        assert status == 409
        assert body == {"error": "alias_taken", "owner": "P"}
        assert _snap_tables(db_path) == before
        return

    if case == "group_owned":
        _card(db_path, "P")
        _card(db_path, "N")
        _card(db_path, "Z")
        _group(db_path, "P", ["N", "p1"])
        _group(db_path, "Z", ["z1"])
        before = _snap_tables(db_path)
        status, body = ae.merge_cards("N", "Z", "N")
        assert status == 409
        assert body == {"error": "group_owned", "owner": "P"}
        assert _snap_tables(db_path) == before
        return

    if case == "group_owned_merge_primary":
        _card(db_path, "P", height="170cm")
        _card(db_path, "N", cup="B")
        _group(db_path, "P", ["N", "p1"])
        status, body = ae.merge_cards("N", "P", "P")
        assert status == 200
        assert body["actress_name"] == "P"
        assert body["removed"] == "N"
        cols, rows = _snap_actresses(db_path)
        assert _row_by_name(cols, rows, "N") is None
        p_row = _row_by_name(cols, rows, "P")
        assert p_row["height"] == "170cm"
        assert p_row["cup"] == "B"
        rec = AliasRepository(db_path).get_by_primary("P")
        assert rec is not None
        assert set(rec.aliases) == {"p1", "N"}
        return

    if case == "keep_invalid":
        _card(db_path, "A")
        _card(db_path, "B")
        before = _snap_tables(db_path)
        status, body = ae.merge_cards("A", "B", "Z")
        assert status == 422
        assert body == {"error": "invalid_alias"}
        assert _snap_tables(db_path) == before
        status2, body2 = ae.merge_cards("A", "A", "A")
        assert status2 == 422
        assert body2 == {"error": "invalid_alias"}
        assert _snap_tables(db_path) == before
        return

    raise AssertionError(f"unknown case {case}")
