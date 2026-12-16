"""TASK-220-T3a：別名組原語與衝突分類（預算①②③）。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from core.database import (
    Actress,
    ActressRepository,
    AliasRepository,
    Video,
    VideoRepository,
    init_db,
)
from core.path_utils import to_file_uri


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "actress_edit_alias.db"
    init_db(path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: path)
    return path


def _card(db_path, name: str) -> None:
    ActressRepository(db_path).save(Actress(name=name))


def _group(db_path, primary: str, aliases: list[str]) -> None:
    AliasRepository(db_path).add(primary, aliases)


def _video(db_path, name: str, suffix: str = "") -> None:
    VideoRepository(db_path).upsert(Video(
        path=to_file_uri(str(db_path.parent / f"v-{name}{suffix}.mp4")),
        title=f"t-{name}{suffix}",
        actresses=[name],
    ))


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
        return [tuple(r) for r in rows]
    finally:
        conn.close()


def _snap(db_path):
    return _snap_aliases(db_path), _snap_actresses(db_path)


# ---------------------------------------------------------------------------
# 預算①：衝突分類互斥且零寫入（含 D3、寄居遇第三組、空殼成功、注入例外）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    "alias_taken_other_member",
    "group_primary_no_card",
    "merge_required_d3_primary_with_aliases",
    "merge_required_x_has_card_alone",
    "alias_taken_x_card_as_other_member",
    "squatter_third_member_alias_taken",
    "squatter_third_group_primary",
    "empty_shell",
    "write_exception_rolls_back",
])
def test_conflict_classification_zero_writes(db_path, case):
    from core import actress_edit as ae

    if case == "alias_taken_other_member":
        _card(db_path, "N")
        _card(db_path, "Q")
        _group(db_path, "Q", ["Y"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Y")
        assert status == 409
        assert body == {"error": "alias_taken", "owner": "Q"}
        assert _snap(db_path) == before
        return

    if case == "group_primary_no_card":
        _card(db_path, "N")
        _group(db_path, "Q", ["Y"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Q")
        assert status == 409
        assert body == {"error": "group_primary", "owner": "Q"}
        assert _snap(db_path) == before
        return

    if case == "merge_required_d3_primary_with_aliases":
        _card(db_path, "N")
        _card(db_path, "X")
        _group(db_path, "X", ["Xa"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "X")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N"
        assert body["other"]["name"] == "X"
        assert _snap(db_path) == before
        return

    if case == "merge_required_x_has_card_alone":
        _card(db_path, "N")
        _card(db_path, "X")
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "X")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N" and body["other"]["name"] == "X"
        assert _snap(db_path) == before
        return

    if case == "alias_taken_x_card_as_other_member":
        _card(db_path, "N")
        _card(db_path, "Q")
        _card(db_path, "Y")
        _group(db_path, "Q", ["Y"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Y")
        assert status == 409
        assert body == {"error": "alias_taken", "owner": "Q"}
        assert _snap(db_path) == before
        return

    if case == "squatter_third_member_alias_taken":
        _card(db_path, "P")
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        _group(db_path, "Q", ["Y"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Y")
        assert status == 409
        assert body == {"error": "alias_taken", "owner": "Q"}
        assert body.get("owner") != "P"
        assert _snap(db_path) == before
        return

    if case == "squatter_third_group_primary":
        _card(db_path, "P")
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        _group(db_path, "Q", ["Y"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Q")
        assert status == 409
        assert body == {"error": "group_primary", "owner": "Q"}
        assert _snap(db_path) == before
        return

    if case == "empty_shell":
        _card(db_path, "N")
        _group(db_path, "X", [])
        before_actresses = _snap_actresses(db_path)
        status, body = ae.add_card_alias("N", "X")
        assert status == 200
        names = [a["name"] for a in body["aliases"]]
        assert names == ["X"] or "X" in names
        assert AliasRepository(db_path).get_by_primary("X") is None
        rec = AliasRepository(db_path).get_by_primary("N")
        assert rec is not None and "X" in rec.aliases
        assert _snap_actresses(db_path) == before_actresses
        return

    if case == "write_exception_rolls_back":
        _card(db_path, "N")
        before = _snap(db_path)
        real_get = ae.connection.get_connection

        class _CursorProxy:
            def __init__(self, real):
                object.__setattr__(self, "_real", real)

            def execute(self, sql, parameters=()):
                if isinstance(sql, str) and (
                    "INSERT INTO actress_aliases" in sql
                    or "UPDATE actress_aliases" in sql
                ):
                    raise RuntimeError("injected")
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
        try:
            with pytest.raises(RuntimeError, match="injected"):
                ae.add_card_alias("N", "X")
        finally:
            ae.connection.get_connection = real_get
        assert _snap(db_path) == before
        return

    raise AssertionError(f"unknown case {case}")


def test_empty_shell_group_is_replaced(db_path):
    """mutation 錨：預算①空殼成功格具名入口。"""
    test_conflict_classification_zero_writes(db_path, "empty_shell")


# ---------------------------------------------------------------------------
# 預算②：寄居規則（擋寫／無卡時正規化）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    "add_blocked",
    "delete_blocked",
    "primary_no_card_normalizes",
    "delete_legacy_primary_no_card",
])
def test_squatter_card_blocked_without_writing(db_path, case):
    from core import actress_edit as ae

    if case == "add_blocked":
        _card(db_path, "P")
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        before = _snap(db_path)
        status, body = ae.add_card_alias("N", "Z")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N"
        assert body["other"]["name"] == "P"
        assert _snap(db_path) == before
        return

    if case == "delete_blocked":
        _card(db_path, "P")
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        before = _snap(db_path)
        status, body = ae.remove_card_alias("N", "M")
        assert status == 409
        assert body["error"] == "merge_required"
        assert body["self"]["name"] == "N" and body["other"]["name"] == "P"
        assert _snap(db_path) == before
        return

    if case == "primary_no_card_normalizes":
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        status, body = ae.add_card_alias("N", "Z")
        assert status == 200
        rec = AliasRepository(db_path).get_by_primary("N")
        assert rec is not None
        assert rec.primary_name == "N"
        assert set(rec.aliases) == {"P", "M", "Z"}
        assert AliasRepository(db_path).get_by_primary("P") is None
        names = {a["name"] for a in body["aliases"]}
        assert names == {"P", "M", "Z"}
        return

    if case == "delete_legacy_primary_no_card":
        _card(db_path, "N")
        _group(db_path, "P", ["N", "M"])
        status, body = ae.remove_card_alias("N", "P")
        assert status == 200
        assert all(a["name"] != "P" for a in body["aliases"])
        rec = AliasRepository(db_path).get_by_primary("N")
        assert rec is not None
        assert set(rec.aliases) == {"M"}
        assert AliasRepository(db_path).get_by_primary("P") is None
        return

    raise AssertionError(f"unknown case {case}")


# ---------------------------------------------------------------------------
# 預算③：刪除後片數與組消失
# ---------------------------------------------------------------------------

def test_delete_last_alias_drops_group(db_path):
    from core import actress_edit as ae

    _card(db_path, "N")
    _group(db_path, "N", ["M"])
    _video(db_path, "M")
    _video(db_path, "N", suffix="-self")

    assert AliasRepository(db_path).resolve("N") == {"N", "M"}
    before_count = ActressRepository(db_path).count_videos_for_actress_names({"M"})
    assert before_count == 1

    listed = ae.list_card_aliases("N")
    assert listed[0] == 200
    m_entry = next(a for a in listed[1]["aliases"] if a["name"] == "M")
    assert m_entry["video_count"] == before_count
    assert m_entry["has_card"] is False

    status, body = ae.remove_card_alias("N", "M")
    assert status == 200
    assert body["aliases"] == []
    assert AliasRepository(db_path).get_by_primary("N") is None
    assert AliasRepository(db_path).resolve("N") == {"N"}
    assert ActressRepository(db_path).count_videos_for_actress_names(
        AliasRepository(db_path).resolve("N")
    ) == 1
