"""TASK-220-T3b：換主名（DB＋照片）預算①～④。"""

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
    path = tmp_path / "actress_edit_primary.db"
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


def _video(db_path, name: str, suffix: str = "") -> None:
    VideoRepository(db_path).upsert(Video(
        path=to_file_uri(str(db_path.parent / f"v-{name}{suffix}.mp4")),
        title=f"t-{name}{suffix}",
        actresses=[name],
    ))


def _write_photo(gfriends_dir: Path, name: str, data: bytes = b"photo-bytes") -> Path:
    path = gfriends_dir / f"{sanitize_filename(name)}.jpg"
    path.write_bytes(data)
    return path


def _seed_full_card(db_path, gfriends_dir, name: str = "N", alias: str = "B", n_videos: int = 13):
    _card(
        db_path, name,
        height="160cm", cup="C", hometown="Tokyo",
        photo_source="gfriends", primary_text_source="wiki",
    )
    repo = ActressRepository(db_path)
    repo.set_user_rating(name, 2)
    repo.update_manual_focal(name, "0.4123,0.3456")
    photo = _write_photo(gfriends_dir, name, b"photo-bytes-N-unique")
    fp = current_photo_fp(name)
    assert fp is not None
    repo.update_face_result(
        name, "ok", "0.5000,0.5000,0.2000", "test-model",
        fp[0], fp[1], fp[2],
    )
    _group(db_path, name, [alias])
    for i in range(n_videos):
        _video(db_path, name, suffix=f"-{i}")
    return photo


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
        return conn.execute(
            "SELECT * FROM videos ORDER BY path"
        ).fetchall()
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


def _inject_alias_write_error(ae):
    """Wrap connection so actress_aliases INSERT/UPDATE raises."""
    real_get = ae.connection.get_connection

    class _CursorProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def execute(self, sql, parameters=()):
            if isinstance(sql, str) and (
                "INSERT INTO actress_aliases" in sql
                or "UPDATE actress_aliases" in sql
            ):
                raise RuntimeError("injected-alias-write")
            return self._real.execute(sql, parameters)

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


# ---------------------------------------------------------------------------
# 預算①：卡與組跟隨；欄位／精選／片數保留；換回；DB 失敗兩表同前
# ---------------------------------------------------------------------------

def test_card_and_group_follow_new_name(db_path, gfriends_dir):
    from core import actress_edit as ae

    _seed_full_card(db_path, gfriends_dir, "N", "B", n_videos=13)
    # 無卡組主名邊界：另建一組讓 P 成為無卡主名、N2 有卡
    _card(db_path, "N2")
    _group(db_path, "P", ["N2", "B2"])

    cols_before, rows_before = _snap_actresses(db_path)
    n_before = _row_by_name(cols_before, rows_before, "N")
    assert n_before is not None
    videos_before = _snap_videos_bytes(db_path)
    assert len(videos_before) == 13

    status, body = ae.set_primary("N", "B")
    assert status == 200
    assert body["success"] is True
    assert body["actress_name"] == "B"
    alias_names = [a["name"] for a in body["aliases"]]
    assert alias_names[0] == "N"

    cols, rows = _snap_actresses(db_path)
    assert _row_by_name(cols, rows, "N") is None
    b_row = _row_by_name(cols, rows, "B")
    assert b_row is not None
    skip = {"name", "photo_fp_path", "photo_fp_mtime_ns", "photo_fp_size",
            "face_status", "face_box", "face_model", "updated_at"}
    for k, v in n_before.items():
        if k in skip:
            continue
        assert b_row[k] == v, f"field {k} changed"
    assert b_row["auto_focal"] == n_before["auto_focal"]
    assert b_row["crop_mode"] == n_before["crop_mode"]
    assert b_row["user_rating"] == 2

    rec = AliasRepository(db_path).get_by_primary("B")
    assert rec is not None
    assert set(rec.aliases) == {"N"}
    assert AliasRepository(db_path).get_by_primary("N") is None
    # 非當事組不變
    p_rec = AliasRepository(db_path).get_by_primary("P")
    assert p_rec is not None and set(p_rec.aliases) == {"N2", "B2"}

    assert _snap_videos_bytes(db_path) == videos_before

    # 無卡組主名：N2 換 B2 → 成員含 P 與 N2、不含 B2
    status2, _ = ae.set_primary("N2", "B2")
    assert status2 == 200
    rec2 = AliasRepository(db_path).get_by_primary("B2")
    assert rec2 is not None
    assert set(rec2.aliases) == {"P", "N2"}
    assert AliasRepository(db_path).get_by_primary("P") is None

    # 換回 N
    status3, body3 = ae.set_primary("B", "N")
    assert status3 == 200
    assert body3["actress_name"] == "N"
    assert _row_by_name(*_snap_actresses(db_path), "B") is None
    n_back = _row_by_name(*_snap_actresses(db_path), "N")
    assert n_back is not None
    assert n_back["auto_focal"] == n_before["auto_focal"]
    assert n_back["user_rating"] == 2
    rec_back = AliasRepository(db_path).get_by_primary("N")
    assert rec_back is not None
    assert set(rec_back.aliases) == {"B"}

    # DB 失敗 → 兩表逐列同前
    before = _snap_tables(db_path)
    real_get = _inject_alias_write_error(ae)
    try:
        with pytest.raises(RuntimeError, match="injected-alias-write"):
            ae.set_primary("N", "B")
    finally:
        ae.connection.get_connection = real_get
    assert _snap_tables(db_path) == before


# ---------------------------------------------------------------------------
# 預算②：照片與指紋跟隨；失敗回滾照片；無照片；unlink 失敗仍成功
# ---------------------------------------------------------------------------

def test_photo_and_fingerprint_follow_new_name(db_path, gfriends_dir):
    from core import actress_edit as ae

    photo = _seed_full_card(db_path, gfriends_dir, "N", "B")
    old_bytes = photo.read_bytes()

    status, _ = ae.set_primary("N", "B")
    assert status == 200

    new_path = get_local_photo_path("B")
    assert new_path is not None
    assert new_path.read_bytes() == old_bytes
    assert get_local_photo_path("N") is None
    assert not photo.exists() or photo.resolve() == new_path.resolve()

    cols, rows = _snap_actresses(db_path)
    b_row = _row_by_name(cols, rows, "B")
    assert b_row["face_status"] != ""
    assert (
        b_row["photo_fp_path"],
        b_row["photo_fp_mtime_ns"],
        b_row["photo_fp_size"],
    ) == current_photo_fp("B")

    # 換回後再測 DB 失敗時照片不變
    assert ae.set_primary("B", "N")[0] == 200
    before_bytes = _photo_bytes("N")
    before_listing = _gfriends_listing(gfriends_dir)
    before_tables = _snap_tables(db_path)
    real_get = _inject_alias_write_error(ae)
    try:
        with pytest.raises(RuntimeError, match="injected-alias-write"):
            ae.set_primary("N", "B")
    finally:
        ae.connection.get_connection = real_get
    assert _snap_tables(db_path) == before_tables
    assert _photo_bytes("N") == before_bytes
    assert _gfriends_listing(gfriends_dir) == before_listing
    assert get_local_photo_path("B") is None

    # 無照片 → 成功
    _card(db_path, "X")
    _group(db_path, "X", ["Y"])
    status_np, _ = ae.set_primary("X", "Y")
    assert status_np == 200
    assert get_local_photo_path("Y") is None

    # 舊檔 unlink 注入例外 → 仍成功、新名照片在
    _card(db_path, "U")
    _group(db_path, "U", ["V"])
    u_photo = _write_photo(gfriends_dir, "U", b"unlink-case-bytes")
    u_bytes = u_photo.read_bytes()

    real_unlink = Path.unlink

    def _boom_unlink(self, *args, **kwargs):
        if sanitize_filename("U") in self.name:
            raise PermissionError("injected-unlink")
        return real_unlink(self, *args, **kwargs)

    try:
        Path.unlink = _boom_unlink  # type: ignore[method-assign]
        status_u, _ = ae.set_primary("U", "V")
    finally:
        Path.unlink = real_unlink  # type: ignore[method-assign]

    assert status_u == 200
    v_path = get_local_photo_path("V")
    assert v_path is not None
    assert v_path.read_bytes() == u_bytes


# ---------------------------------------------------------------------------
# 預算③：前置拒絕（parametrize；各為不同原因）零寫入
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    "squatter",
    "no_alias",
    "not_an_alias",
    "merge_required",
])
def test_reject_paths_zero_writes(db_path, gfriends_dir, case):
    from core import actress_edit as ae

    if case == "squatter":
        _card(db_path, "P")
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        _write_photo(gfriends_dir, "N", b"squatter-photo")
        before = _snap_tables(db_path)
        before_listing = _gfriends_listing(gfriends_dir)
        status, body = ae.set_primary("N", "M")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N"
        assert body["other"]["name"] == "P"
        assert _snap_tables(db_path) == before
        assert _gfriends_listing(gfriends_dir) == before_listing
        return

    if case == "no_alias":
        _card(db_path, "N")
        before = _snap_tables(db_path)
        status, body = ae.set_primary("N", "B")
        assert status == 409
        assert body == {"error": "no_alias"}
        assert _snap_tables(db_path) == before
        return

    if case == "not_an_alias":
        _card(db_path, "N")
        _group(db_path, "N", ["B"])
        before = _snap_tables(db_path)
        status, body = ae.set_primary("N", "Z")
        assert status == 409
        assert body == {"error": "not_an_alias"}
        # 等於自己也不行
        status2, body2 = ae.set_primary("N", "N")
        assert status2 == 409
        assert body2 == {"error": "not_an_alias"}
        assert _snap_tables(db_path) == before
        return

    if case == "merge_required":
        _card(db_path, "N")
        _card(db_path, "B")
        _group(db_path, "N", ["B"])
        before = _snap_tables(db_path)
        status, body = ae.set_primary("N", "B")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N"
        assert body["other"]["name"] == "B"
        assert _snap_tables(db_path) == before
        return

    raise AssertionError(f"unknown case {case}")


# ---------------------------------------------------------------------------
# 預算④：同檔 sanitize 碰撞（A/B → A B）不消失；失敗後查找同前
# ---------------------------------------------------------------------------

def test_same_file_sanitize_collision_keeps_photo(db_path, gfriends_dir):
    from core import actress_edit as ae

    name = "A/B"
    new_name = "A B"
    _card(db_path, name, height="155cm")
    _group(db_path, name, [new_name])
    photo = _write_photo(gfriends_dir, name, b"same-file-photo-bytes")
    old_bytes = photo.read_bytes()
    assert sanitize_filename(name) == sanitize_filename(new_name) == "A B"

    before_by_old = get_local_photo_path(name)
    assert before_by_old is not None and before_by_old.read_bytes() == old_bytes

    status, body = ae.set_primary(name, new_name)
    assert status == 200
    assert body["actress_name"] == new_name

    found = get_local_photo_path(new_name)
    assert found is not None
    assert found.read_bytes() == old_bytes
    scanned = lookup_scanned_photo(scan_local_photos(), new_name)
    assert scanned is not None
    assert scanned[0].read_bytes() == old_bytes
    assert len(_gfriends_listing(gfriends_dir)) == 1

    # 換回後注入 DB 失敗 → 各卡查找結果同前
    assert ae.set_primary(new_name, name)[0] == 200
    before_tables = _snap_tables(db_path)
    snap_old = (
        get_local_photo_path(name),
        lookup_scanned_photo(scan_local_photos(), name),
        get_local_photo_path(new_name),
        lookup_scanned_photo(scan_local_photos(), new_name),
    )
    # normalize to (exists_bytes_or_None)
    def _fp(path_or_entry):
        if path_or_entry is None:
            return None
        if isinstance(path_or_entry, tuple):
            return (str(path_or_entry[0]), path_or_entry[0].read_bytes())
        return (str(path_or_entry), path_or_entry.read_bytes())

    before_fp = tuple(_fp(x) for x in snap_old)
    real_get = _inject_alias_write_error(ae)
    try:
        with pytest.raises(RuntimeError, match="injected-alias-write"):
            ae.set_primary(name, new_name)
    finally:
        ae.connection.get_connection = real_get
    assert _snap_tables(db_path) == before_tables
    after_fp = tuple(_fp(x) for x in (
        get_local_photo_path(name),
        lookup_scanned_photo(scan_local_photos(), name),
        get_local_photo_path(new_name),
        lookup_scanned_photo(scan_local_photos(), new_name),
    ))
    assert after_fp == before_fp
    assert len(_gfriends_listing(gfriends_dir)) == 1
