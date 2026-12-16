"""女優編輯相關純函式（TASK-220：別名顯示 V 規則 + 別名增刪）。"""

from __future__ import annotations

import json
from typing import Optional
from urllib.parse import quote

from core.actress_photo import get_local_photo_path
from core.database import connection
from core.database.alias import AliasRecord, AliasRepository
from core.logger import get_logger

logger = get_logger(__name__)

_ALIAS_COLS = ["primary_name", "aliases", "source", "created_at", "updated_at"]


def alias_view(record: Optional[AliasRecord], name: str) -> list[str]:
    """V(N) = ({primary} ∪ aliases) − {N}；沒命中任何組 → []。

    順序：primary 在前、aliases 依表內順序，去重。
    """
    if record is None:
        return []
    members = list(dict.fromkeys([record.primary_name, *record.aliases]))
    return [n for n in members if n != name]


def card_alias_lookup(records=None) -> dict[str, AliasRecord]:
    """建 name → AliasRecord 查表；鍵＝每個 primary 與每個 alias。

    records=None 時才呼叫 AliasRepository().get_all()。
    primary 命中優先於 alias 命中（先填 alias、再填 primary 覆蓋）。
    """
    if records is None:
        records = AliasRepository().get_all()
    lookup: dict[str, AliasRecord] = {}
    for record in records:
        for alias in record.aliases:
            lookup[alias] = record
    for record in records:
        lookup[record.primary_name] = record
    return lookup


def alias_view_for_name(name: str) -> list[str]:
    """單卡路徑：以 primary 或 alias 取組，再套 alias_view。"""
    repo = AliasRepository()
    record = repo.get_by_primary(name) or repo.find_by_alias(name)
    return alias_view(record, name)


# ---------------------------------------------------------------------------
# 組原語（T3a）：讀組／寄居／空殼／增刪
# ---------------------------------------------------------------------------

def _target_record_cursor(cursor, name: str) -> Optional[AliasRecord]:
    """同一 cursor、交易內解析 name 所屬組（primary 或 alias hit）。"""
    cursor.execute(
        "SELECT * FROM actress_aliases WHERE primary_name = ?", (name,)
    )
    row = cursor.fetchone()
    if row:
        return AliasRecord.from_row(row, _ALIAS_COLS)
    cursor.execute(
        """SELECT aa.* FROM actress_aliases aa, json_each(aa.aliases)
           WHERE json_each.value = ?""",
        (name,),
    )
    row = cursor.fetchone()
    if row:
        return AliasRecord.from_row(row, _ALIAS_COLS)
    return None


def _has_card(cursor, name: str) -> bool:
    cursor.execute("SELECT 1 FROM actresses WHERE name = ? LIMIT 1", (name,))
    return cursor.fetchone() is not None


def _member_set(record: AliasRecord) -> set[str]:
    return {record.primary_name, *record.aliases}


def _is_squatter(cursor, record: AliasRecord, name: str) -> bool:
    """N 所屬組 primary≠N 且該 primary 有自己的卡。"""
    if record is None or record.primary_name == name:
        return False
    return _has_card(cursor, record.primary_name)


def _is_empty_shell(cursor, group: AliasRecord) -> bool:
    """無別名的組主名、且沒有卡。"""
    if group is None:
        return False
    return (not group.aliases) and (not _has_card(cursor, group.primary_name))


def _reject_if_squatter(cursor, record: AliasRecord, name: str) -> Optional[dict]:
    if _is_squatter(cursor, record, name):
        return _merge_required_body(cursor, name, record.primary_name)
    return None


def _count_videos_by_names(cursor, names: list[str]) -> dict[str, int]:
    """一次 GROUP BY 查出每個名字的片數（COUNT DISTINCT videos.rowid）。"""
    if not names:
        return {}
    placeholders = ",".join("?" * len(names))
    counts = {n: 0 for n in names}
    try:
        cursor.execute(
            f"""SELECT json_each.value, COUNT(DISTINCT videos.rowid)
                FROM videos, json_each(videos.actresses)
                WHERE json_valid(videos.actresses)
                  AND json_each.value IN ({placeholders})
                GROUP BY json_each.value""",
            tuple(names),
        )
        for value, cnt in cursor.fetchall():
            counts[value] = cnt
    except Exception:
        logger.exception("[actress_edit] video_count GROUP BY 失敗")
    return counts


def _cards_among(cursor, names: list[str]) -> set[str]:
    if not names:
        return set()
    placeholders = ",".join("?" * len(names))
    cursor.execute(
        f"SELECT name FROM actresses WHERE name IN ({placeholders})",
        tuple(names),
    )
    return {row[0] for row in cursor.fetchall()}


def _alias_entries(cursor, view_names: list[str]) -> list[dict]:
    counts = _count_videos_by_names(cursor, view_names)
    cards = _cards_among(cursor, view_names)
    return [
        {"name": n, "video_count": counts[n], "has_card": n in cards}
        for n in view_names
    ]


def _resolve_set(cursor, name: str) -> set[str]:
    record = _target_record_cursor(cursor, name)
    if record is None:
        return {name}
    return _member_set(record)


def _video_count_resolved(cursor, name: str) -> int:
    names = list(_resolve_set(cursor, name))
    placeholders = ",".join("?" * len(names))
    try:
        cursor.execute(
            f"""SELECT COUNT(DISTINCT videos.rowid)
                FROM videos, json_each(videos.actresses)
                WHERE json_valid(videos.actresses)
                  AND json_each.value IN ({placeholders})""",
            tuple(names),
        )
        return int(cursor.fetchone()[0])
    except Exception:
        logger.exception("[actress_edit] resolve video_count 失敗 name=%s", name)
        return 0


def _photo_url_for(name: str) -> Optional[str]:
    if get_local_photo_path(name) is None:
        return None
    return f"/api/actresses/photo/{quote(name)}"


def _merge_required_body(cursor, self_name: str, other_name: str) -> dict:
    return {
        "error": "merge_required",
        "self": {
            "name": self_name,
            "video_count": _video_count_resolved(cursor, self_name),
            "photo_url": _photo_url_for(self_name),
        },
        "other": {
            "name": other_name,
            "video_count": _video_count_resolved(cursor, other_name),
            "photo_url": _photo_url_for(other_name),
        },
    }


def _write_group(cursor, primary: str, aliases: list[str], source: str = "manual") -> None:
    aliases_json = json.dumps(aliases, ensure_ascii=False)
    cursor.execute(
        "SELECT 1 FROM actress_aliases WHERE primary_name = ?", (primary,)
    )
    if cursor.fetchone():
        cursor.execute(
            """UPDATE actress_aliases
               SET aliases = ?, source = ?, updated_at = CURRENT_TIMESTAMP
               WHERE primary_name = ?""",
            (aliases_json, source, primary),
        )
    else:
        cursor.execute(
            """INSERT INTO actress_aliases (primary_name, aliases, source)
               VALUES (?, ?, ?)""",
            (primary, aliases_json, source),
        )


def _delete_group(cursor, primary: str) -> None:
    cursor.execute(
        "DELETE FROM actress_aliases WHERE primary_name = ?", (primary,)
    )


def _normalize_to_card(cursor, record: AliasRecord, name: str) -> AliasRecord:
    """P≠N 且 P 無卡：primary＝N、成員＝原成員∪{P}−{N}。"""
    if record is None or record.primary_name == name:
        return record
    old_primary = record.primary_name
    members = list(dict.fromkeys([old_primary, *record.aliases]))
    new_aliases = [m for m in members if m != name]
    _delete_group(cursor, old_primary)
    _write_group(cursor, name, new_aliases, record.source or "manual")
    return AliasRecord(
        primary_name=name, aliases=new_aliases, source=record.source or "manual"
    )


def list_card_aliases(name: str) -> tuple[int, dict]:
    """GET aliases：卡不存在 → 404；否則回 V(N) 附 video_count／has_card。"""
    conn = connection.get_connection()
    try:
        cursor = conn.cursor()
        if not _has_card(cursor, name):
            return 404, {"error": "not_found"}
        record = _target_record_cursor(cursor, name)
        return 200, {"aliases": _alias_entries(cursor, alias_view(record, name))}
    finally:
        conn.close()


def add_card_alias(name: str, alias) -> tuple[int, dict]:
    """POST aliases：交易內重驗衝突後寫入；回 (status, body)。"""
    conn = connection.get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            status, body = _add_card_alias_tx(cursor, name, alias)
            if status == 200 and body.get("_commit"):
                body.pop("_commit", None)
                conn.commit()
            else:
                conn.rollback()
            return status, body
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def _add_card_alias_tx(cursor, name: str, alias) -> tuple[int, dict]:
    if not _has_card(cursor, name):
        return 404, {"error": "not_found"}

    raw = alias if isinstance(alias, str) else ""
    x = raw.strip()
    if not x or x == name:
        return 422, {"error": "invalid_alias"}

    own = _target_record_cursor(cursor, name)
    other = _target_record_cursor(cursor, x)
    other_is_third = other is not None and (
        own is None or other.primary_name != own.primary_name
    )

    # 1. 已是自己的別名且無卡 → 冪等
    if (
        own is not None
        and x in own.aliases
        and not _has_card(cursor, x)
    ):
        return 200, {"aliases": _alias_entries(cursor, alias_view(own, name))}

    # 2. 第三組非主名成員
    if other_is_third and x != other.primary_name:
        return 409, {"error": "alias_taken", "owner": other.primary_name}

    # 3. 第三組有別名的無卡主名
    if (
        other_is_third
        and x == other.primary_name
        and not _has_card(cursor, x)
        and other.aliases
    ):
        return 409, {"error": "group_primary", "owner": x}

    # 4. 寄居規則 OWN
    if own is not None:
        squatter_body = _reject_if_squatter(cursor, own, name)
        if squatter_body is not None:
            return 409, squatter_body

    # 5. X 有卡且（無組／自己組主名／已在 N 組內）→ merge_required
    if _has_card(cursor, x):
        in_own = own is not None and x in _member_set(own)
        no_group = other is None
        is_own_primary = other is not None and x == other.primary_name
        if no_group or is_own_primary or in_own:
            return 409, _merge_required_body(cursor, name, x)

    # 6. 無卡空殼組 → 同交易刪掉再加入
    other_group = other
    if other_group is not None:
        if _is_empty_shell(cursor, other_group):
            _delete_group(cursor, other_group.primary_name)
            other = None

    # 無卡主名正規化（P≠N 且 P 無卡）
    if own is not None and own.primary_name != name:
        own = _normalize_to_card(cursor, own, name)

    # 7. 寫入
    if own is None:
        _write_group(cursor, name, [x])
        own = AliasRecord(primary_name=name, aliases=[x], source="manual")
    elif x not in own.aliases and x != own.primary_name:
        new_aliases = [*own.aliases, x]
        _write_group(cursor, own.primary_name, new_aliases, own.source or "manual")
        own = AliasRecord(
            primary_name=own.primary_name,
            aliases=new_aliases,
            source=own.source or "manual",
        )

    return 200, {
        "aliases": _alias_entries(cursor, alias_view(own, name)),
        "_commit": True,
    }


def remove_card_alias(name: str, alias: str) -> tuple[int, dict]:
    """DELETE aliases：先判寄居；別名不在組內＝冪等；刪光則刪組。"""
    conn = connection.get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            status, body = _remove_card_alias_tx(cursor, name, alias)
            if status == 200 and body.get("_commit"):
                body.pop("_commit", None)
                conn.commit()
            else:
                conn.rollback()
            return status, body
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def _remove_card_alias_tx(cursor, name: str, alias: str) -> tuple[int, dict]:
    if not _has_card(cursor, name):
        return 404, {"error": "not_found"}

    record = _target_record_cursor(cursor, name)
    if record is not None:
        squatter_body = _reject_if_squatter(cursor, record, name)
        if squatter_body is not None:
            return 409, squatter_body

    x = alias if isinstance(alias, str) else ""
    # 在組內＝成員集合（primary ∪ aliases）且 x≠卡名；含 legacy 無卡主名 P
    in_group = record is not None and x != name and x in _member_set(record)
    if not in_group:
        view = alias_view(record, name)
        return 200, {"aliases": _alias_entries(cursor, view)}

    if record.primary_name != name:
        record = _normalize_to_card(cursor, record, name)

    remaining_aliases = [a for a in record.aliases if a != x]
    if not remaining_aliases:
        _delete_group(cursor, record.primary_name)
        record = None
    else:
        _write_group(
            cursor, record.primary_name, remaining_aliases, record.source or "manual"
        )
        record = AliasRecord(
            primary_name=record.primary_name,
            aliases=remaining_aliases,
            source=record.source or "manual",
        )

    return 200, {
        "aliases": _alias_entries(cursor, alias_view(record, name)),
        "_commit": True,
    }
