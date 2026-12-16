"""女優編輯相關純函式（TASK-220：別名顯示 V 規則 + 別名增刪）。"""

from __future__ import annotations

import json
from typing import Optional
from urllib.parse import quote

from core.actress_face import current_photo_fp
from core.actress_photo import (
    discard_photo,
    download_actress_photo,
    get_local_photo_path,
    stage_photo,
)
from core.database import connection
from core.database.alias import AliasRecord, AliasRepository
from core.logger import get_logger
from core.scrapers.actress.fetch_outcome import summarize_sources
from core.scrapers.actress.orchestrator import get_actress_profile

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


# ---------------------------------------------------------------------------
# 換主名（T3b）：DB 改名 + 照片 staging
# ---------------------------------------------------------------------------

def _cleanup_stage(staged: dict) -> None:
    """DB 失敗時只清自己建的複製檔；同檔 atomic_move 則搬回。"""
    from core.atomic_write import atomic_move

    for path in staged.get("created") or []:
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("[actress_edit] 清 staging 複製檔失敗 path=%s err=%s", path, e)
    renamed_from = staged.get("renamed_from")
    dst_path = staged.get("dst_path")
    if renamed_from is not None and dst_path is not None and dst_path.exists():
        try:
            atomic_move(dst_path, renamed_from)
        except OSError as e:
            logger.warning(
                "[actress_edit] staging 改名還原失敗 from=%s to=%s err=%s",
                dst_path, renamed_from, e,
            )


def _read_actress_row(cursor, name: str) -> Optional[dict]:
    cursor.execute("SELECT * FROM actresses WHERE name = ?", (name,))
    row = cursor.fetchone()
    if row is None:
        return None
    cols = [d[0] for d in cursor.description]
    return dict(zip(cols, row, strict=True))


def _rename_actress_row(cursor, old_name: str, new_name: str, old_row: dict) -> None:
    """UPDATE name=；指紋依 INV-2(d) 重蓋章或整組清空。不經 save()/update_fields。"""
    fp = current_photo_fp(new_name)
    face_status = old_row.get("face_status") or ""
    if face_status and fp is not None:
        cursor.execute(
            """UPDATE actresses
               SET name = ?,
                   photo_fp_path = ?, photo_fp_mtime_ns = ?, photo_fp_size = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE name = ?""",
            (new_name, fp[0], fp[1], fp[2], old_name),
        )
    elif face_status:
        cursor.execute(
            """UPDATE actresses
               SET name = ?,
                   face_status = '', face_box = '', face_model = '',
                   photo_fp_path = '', photo_fp_mtime_ns = 0, photo_fp_size = 0,
                   updated_at = CURRENT_TIMESTAMP
               WHERE name = ?""",
            (new_name, old_name),
        )
    else:
        cursor.execute(
            """UPDATE actresses
               SET name = ?, updated_at = CURRENT_TIMESTAMP
               WHERE name = ?""",
            (new_name, old_name),
        )


def _rewrite_primary_group(cursor, record: AliasRecord, old_name: str, new_name: str) -> AliasRecord:
    """primary＝新名；成員＝原成員 ∪ {old} ∪ {原 primary} − {new}；舊名排第一。"""
    source = record.source or "manual"
    old_primary = record.primary_name
    members = set(_member_set(record))
    members.add(old_name)
    members.add(old_primary)
    members.discard(new_name)
    # 舊主名排第一，其餘穩定去重
    rest = [m for m in dict.fromkeys([old_primary, *record.aliases, old_name]) if m in members and m != old_name]
    new_aliases = [old_name, *[m for m in rest if m != old_name]]
    # 去重保序
    new_aliases = list(dict.fromkeys(new_aliases))

    if old_primary != new_name:
        _delete_group(cursor, old_primary)
    _write_group(cursor, new_name, new_aliases, source)
    return AliasRecord(primary_name=new_name, aliases=new_aliases, source=source)


def _post_commit_side_effects(old_name: str) -> None:
    try:
        from core import actress_avatar
        actress_avatar.invalidate(old_name)
    except Exception:
        logger.exception("[actress_edit] set_primary invalidate avatar 失敗 name=%s", old_name)
    try:
        from core.thumbnail_cache import invalidate_actress
        invalidate_actress(old_name)
    except Exception:
        logger.exception("[actress_edit] set_primary invalidate thumb 失敗 name=%s", old_name)
    try:
        from core.database.version_tracker import bump_showcase_revision
        bump_showcase_revision()
    except Exception:
        logger.exception("[actress_edit] set_primary bump_showcase_revision 失敗")
    try:
        from core.ai_services.actress_faces import kick
        kick()
    except Exception:
        logger.exception("[actress_edit] set_primary kick 失敗")


def set_primary(name: str, new_primary) -> tuple[int, dict]:
    """POST primary：交易內重驗後改名＋照片；回 (status, body)。"""
    conn = connection.get_connection()
    staged = None
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            status, body, ctx = _set_primary_tx(cursor, name, new_primary)
            if status != 200:
                conn.rollback()
                return status, body

            old_name = ctx["old_name"]
            new_name = ctx["new_name"]
            old_row = ctx["old_row"]
            record = ctx["record"]

            staged = stage_photo(old_name, new_name)
            _rename_actress_row(cursor, old_name, new_name, old_row)
            record = _rewrite_primary_group(cursor, record, old_name, new_name)
            conn.commit()
        except Exception:
            conn.rollback()
            if staged is not None:
                _cleanup_stage(staged)
            raise

        keep = staged.get("keep_path") if staged and staged.get("same_file") else None
        try:
            discard_photo(old_name, keep=keep)
        except Exception:
            logger.exception("[actress_edit] set_primary discard_photo 失敗 name=%s", old_name)

        _post_commit_side_effects(old_name)

        view = alias_view(record, new_name)
        return 200, {
            "success": True,
            "actress_name": new_name,
            "aliases": _alias_entries(cursor, view),
        }
    finally:
        conn.close()


def _set_primary_tx(cursor, name: str, new_primary) -> tuple[int, dict, Optional[dict]]:
    if not _has_card(cursor, name):
        return 404, {"error": "not_found"}, None

    raw = new_primary if isinstance(new_primary, str) else ""
    new_name = raw.strip()
    if not new_name:
        return 422, {"error": "invalid_alias"}, None

    record = _target_record_cursor(cursor, name)

    # 1. 寄居卡（OWN）→ 不論選誰
    if record is not None:
        squatter_body = _reject_if_squatter(cursor, record, name)
        if squatter_body is not None:
            return 409, squatter_body, None

    # 成員集合（含組主名、不含 N）作為「在不在組內」判定
    if record is None:
        member_view = set()
    else:
        member_view = _member_set(record) - {name}

    # 2. 無別名
    if not member_view:
        return 409, {"error": "no_alias"}, None

    # 3. 非別名（含等於自己）
    if new_name not in member_view:
        return 409, {"error": "not_an_alias"}, None

    # 4. new_primary 有自己的卡 → merge_required
    if _has_card(cursor, new_name):
        return 409, _merge_required_body(cursor, name, new_name), None

    old_row = _read_actress_row(cursor, name)
    if old_row is None:
        return 404, {"error": "not_found"}, None

    return 200, {}, {
        "old_name": name,
        "new_name": new_name,
        "old_row": old_row,
        "record": record,
    }


# ---------------------------------------------------------------------------
# 合併兩張卡（T3c）：欄位互補＋組聯集＋照片跟隨
# ---------------------------------------------------------------------------

_MERGE_FILL_COLS = (
    "name_en", "birth", "height", "cup", "bust", "waist", "hip",
    "hometown", "hobby", "nickname", "blog_url", "official_url",
    "agency", "debut_work", "tags",
)


def _is_blank(value) -> bool:
    if value is None:
        return True
    if value == "":
        return True
    if value == []:
        return True
    if value == "[]":
        return True
    return False


def _merge_photos_same_file(keep_name: str, drop_name: str) -> bool:
    """同檔＝sanitize 相同，或只差大小寫且 samefile（CD-220-7 (e5)）。"""
    import os

    from core.organizer import sanitize_filename

    keep_safe = sanitize_filename(keep_name)
    drop_safe = sanitize_filename(drop_name)
    if keep_safe == drop_safe:
        return True
    if keep_safe.casefold() != drop_safe.casefold():
        return False
    keep_path = get_local_photo_path(keep_name)
    drop_path = get_local_photo_path(drop_name)
    if keep_path is None or drop_path is None:
        return False
    try:
        return os.path.samefile(keep_path, drop_path)
    except OSError:
        return False


def _post_commit_merge_keep_effects(keep_name: str) -> None:
    """合併成功後失效 K 的衍生快取（bump／kick 由 _post_commit_side_effects(D) 負責）。"""
    try:
        from core import actress_avatar
        actress_avatar.invalidate(keep_name)
    except Exception:
        logger.exception(
            "[actress_edit] merge invalidate avatar 失敗 name=%s", keep_name
        )
    try:
        from core.thumbnail_cache import invalidate_actress
        invalidate_actress(keep_name)
    except Exception:
        logger.exception(
            "[actress_edit] merge invalidate thumb 失敗 name=%s", keep_name
        )


def _merge_apply_keep_row(
    cursor,
    keep_name: str,
    keep_row: dict,
    drop_row: dict,
    *,
    bring_photo_meta: bool,
) -> None:
    """把 D 的空欄／精選／（可選）照片衍生欄寫進 K；指紋依 INV-2(d) 重蓋章。"""
    sets: list[str] = []
    vals: list = []

    for col in _MERGE_FILL_COLS:
        if _is_blank(keep_row.get(col)) and not _is_blank(drop_row.get(col)):
            sets.append(f"{col} = ?")
            vals.append(drop_row.get(col))

    rating = max(keep_row["user_rating"], drop_row["user_rating"])
    sets.append("user_rating = ?")
    vals.append(rating)

    if _is_blank(keep_row.get("primary_text_source")) and not _is_blank(
        drop_row.get("primary_text_source")
    ):
        sets.append("primary_text_source = ?")
        vals.append(drop_row.get("primary_text_source"))

    face_status = keep_row.get("face_status") or ""
    face_box = keep_row.get("face_box") or ""
    face_model = keep_row.get("face_model") or ""
    if bring_photo_meta:
        sets.append("photo_source = ?")
        vals.append(drop_row.get("photo_source"))
        sets.append("auto_focal = ?")
        vals.append(drop_row.get("auto_focal") or "")
        sets.append("crop_mode = ?")
        vals.append(drop_row.get("crop_mode") or "auto")
        face_status = drop_row.get("face_status") or ""
        face_box = drop_row.get("face_box") or ""
        face_model = drop_row.get("face_model") or ""

    if face_status:
        fp = current_photo_fp(keep_name)
        if fp is not None:
            if bring_photo_meta:
                sets.append("face_status = ?")
                vals.append(face_status)
                sets.append("face_box = ?")
                vals.append(face_box)
                sets.append("face_model = ?")
                vals.append(face_model)
            sets.append("photo_fp_path = ?")
            vals.append(fp[0])
            sets.append("photo_fp_mtime_ns = ?")
            vals.append(fp[1])
            sets.append("photo_fp_size = ?")
            vals.append(fp[2])
        else:
            sets.append("face_status = ''")
            sets.append("face_box = ''")
            sets.append("face_model = ''")
            sets.append("photo_fp_path = ''")
            sets.append("photo_fp_mtime_ns = 0")
            sets.append("photo_fp_size = 0")
    elif bring_photo_meta:
        sets.append("face_status = ''")
        sets.append("face_box = ''")
        sets.append("face_model = ''")
        sets.append("photo_fp_path = ''")
        sets.append("photo_fp_mtime_ns = 0")
        sets.append("photo_fp_size = 0")

    sets.append("updated_at = CURRENT_TIMESTAMP")
    sql = f"UPDATE actresses SET {', '.join(sets)} WHERE name = ?"
    vals.append(keep_name)
    cursor.execute(sql, tuple(vals))


def _merge_rewrite_groups(
    cursor,
    keep_name: str,
    drop_name: str,
    keep_rec,
    drop_rec,
) -> None:
    """最終 primary＝K；成員＝兩組聯集 ∪ {D} − {K}；舊組主名≠K 則刪。"""
    ordered: list[str] = []
    seen_primary: set[str] = set()
    source = "manual"
    for rec in (keep_rec, drop_rec):
        if rec is None:
            continue
        if rec.primary_name in seen_primary:
            continue
        seen_primary.add(rec.primary_name)
        if source == "manual" and rec.source:
            source = rec.source
        for m in (rec.primary_name, *rec.aliases):
            if m != keep_name and m not in ordered:
                ordered.append(m)

    if drop_name != keep_name and drop_name not in ordered:
        ordered.append(drop_name)

    aliases = list(dict.fromkeys(ordered))

    for primary in list(seen_primary):
        if primary != keep_name:
            _delete_group(cursor, primary)

    if aliases:
        _write_group(cursor, keep_name, aliases, source)
    elif keep_name in seen_primary:
        # 兩組併完只剩 K、無別名 → 刪掉空組
        _delete_group(cursor, keep_name)


def merge_cards(name: str, other, keep) -> tuple[int, dict]:
    """POST merge：兩卡合併；回 (status, body)。"""
    conn = connection.get_connection()
    staged = None
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            status, body, ctx = _merge_cards_tx(cursor, name, other, keep)
            if status != 200:
                conn.rollback()
                return status, body

            keep_name = ctx["keep_name"]
            drop_name = ctx["drop_name"]
            keep_row = ctx["keep_row"]
            drop_row = ctx["drop_row"]
            keep_rec = ctx["keep_rec"]
            drop_rec = ctx["drop_rec"]

            keep_has = get_local_photo_path(keep_name) is not None
            drop_has = get_local_photo_path(drop_name) is not None
            bring_photo_meta = False
            same_file = False

            if drop_has and not keep_has:
                staged = stage_photo(drop_name, keep_name)
                bring_photo_meta = True
            elif drop_has and keep_has:
                same_file = _merge_photos_same_file(keep_name, drop_name)
                if same_file:
                    staged = stage_photo(drop_name, keep_name)
                # 不同檔：不呼叫 stage_photo（會蓋掉 K 的照片）

            _merge_apply_keep_row(
                cursor, keep_name, keep_row, drop_row,
                bring_photo_meta=bring_photo_meta,
            )
            _merge_rewrite_groups(
                cursor, keep_name, drop_name, keep_rec, drop_rec,
            )
            cursor.execute("DELETE FROM actresses WHERE name = ?", (drop_name,))
            conn.commit()
        except Exception:
            conn.rollback()
            if staged is not None:
                _cleanup_stage(staged)
            raise

        keep_path = (
            staged.get("keep_path")
            if staged and staged.get("same_file")
            else None
        )
        try:
            discard_photo(drop_name, keep=keep_path)
        except Exception:
            logger.exception(
                "[actress_edit] merge discard_photo 失敗 name=%s", drop_name
            )

        _post_commit_side_effects(drop_name)
        _post_commit_merge_keep_effects(keep_name)

        return 200, {
            "success": True,
            "actress_name": keep_name,
            "removed": drop_name,
        }
    finally:
        conn.close()


def _merge_cards_tx(cursor, name: str, other, keep) -> tuple[int, dict, Optional[dict]]:
    if not _has_card(cursor, name):
        return 404, {"error": "not_found"}, None

    raw_other = other if isinstance(other, str) else ""
    other_name = raw_other.strip()
    raw_keep = keep if isinstance(keep, str) else ""
    keep_name = raw_keep.strip()

    if (
        not other_name
        or other_name == name
        or keep_name not in {name, other_name}
    ):
        return 422, {"error": "invalid_alias"}, None

    if not _has_card(cursor, other_name):
        return 404, {"error": "not_found"}, None

    other_rec = _target_record_cursor(cursor, other_name)
    name_rec = _target_record_cursor(cursor, name)

    # other 屬於別人的組（非主名成員，且組主名 ∉ {name, other}）
    if (
        other_rec is not None
        and other_name != other_rec.primary_name
        and other_rec.primary_name not in {name, other_name}
    ):
        return 409, {
            "error": "alias_taken",
            "owner": other_rec.primary_name,
        }, None

    # name 是寄居卡且 other 不是它的組主名
    if name_rec is not None and name_rec.primary_name != name:
        if _has_card(cursor, name_rec.primary_name) and other_name != name_rec.primary_name:
            return 409, {
                "error": "group_owned",
                "owner": name_rec.primary_name,
            }, None

    drop_name = other_name if keep_name == name else name
    keep_row = _read_actress_row(cursor, keep_name)
    drop_row = _read_actress_row(cursor, drop_name)
    if keep_row is None or drop_row is None:
        return 404, {"error": "not_found"}, None

    keep_rec = _target_record_cursor(cursor, keep_name)
    drop_rec = _target_record_cursor(cursor, drop_name)

    return 200, {}, {
        "keep_name": keep_name,
        "drop_name": drop_name,
        "keep_row": keep_row,
        "drop_row": drop_row,
        "keep_rec": keep_rec,
        "drop_rec": drop_rec,
    }


# ---------------------------------------------------------------------------
# 換主名後補空欄（T3d）：只補空欄＋缺照片時下載
# ---------------------------------------------------------------------------

_FILL_TEXT_COLS = (
    "name_en", "birth", "height", "cup", "hometown", "hobby",
    "agency", "debut_work", "nickname", "blog_url", "official_url",
)
_FILL_INT_COLS = ("bust", "waist", "hip")
_FILL_COMPARE_COLS = _FILL_TEXT_COLS + _FILL_INT_COLS + ("tags",)


def _fill_safe_int(v):
    if v is None:
        return None
    try:
        digits = "".join(c for c in str(v) if c.isdigit())
        return int(digits) if digits else None
    except (ValueError, TypeError):
        return None


def _extract_fill_values(profile: dict) -> dict:
    """從我方 profile dict 抽出可補欄位（空值／轉不出的略過）。"""
    text = profile.get("text") or {}
    if not text:
        return {}
    out: dict = {}
    name_en = profile.get("name_en")
    if name_en:
        out["name_en"] = name_en
    for col in _FILL_TEXT_COLS:
        if col == "name_en":
            continue
        v = text.get(col)
        if v is None or v == "":
            continue
        out[col] = v
    for col in _FILL_INT_COLS:
        iv = _fill_safe_int(text.get(col))
        if iv is not None:
            out[col] = iv
    tags = text.get("tags")
    if tags:
        out["tags"] = tags
    return out


def _build_fill_update(values: dict) -> tuple[list[str], list]:
    sets: list[str] = []
    vals: list = []
    for col in _FILL_TEXT_COLS:
        if col not in values:
            continue
        sets.append(f"{col} = CASE WHEN {col} IS NULL OR {col} = '' THEN ? ELSE {col} END")
        vals.append(values[col])
    for col in _FILL_INT_COLS:
        if col not in values:
            continue
        sets.append(f"{col} = CASE WHEN {col} IS NULL THEN ? ELSE {col} END")
        vals.append(values[col])
    if "tags" in values:
        sets.append(
            "tags = CASE WHEN tags IS NULL OR tags = '' OR tags = '[]' THEN ? ELSE tags END"
        )
        vals.append(json.dumps(values["tags"], ensure_ascii=False))
    return sets, vals


def _diff_filled(before: dict, after: dict) -> list[str]:
    return [col for col in _FILL_COMPARE_COLS if before.get(col) != after.get(col)]


def _pts_is_fillable(current) -> bool:
    return current is None or current == "" or current == "local"


def _post_commit_fill_effects(name: str, *, text_filled: bool, photo_added: bool) -> None:
    if text_filled:
        try:
            from core.database.version_tracker import bump_showcase_revision
            bump_showcase_revision()
        except Exception:
            logger.exception(
                "[actress_edit] fill_from_web bump_showcase_revision 失敗"
            )
    if photo_added:
        try:
            from core import actress_avatar
            actress_avatar.invalidate(name)
        except Exception:
            logger.exception(
                "[actress_edit] fill_from_web invalidate avatar 失敗 name=%s", name
            )
        try:
            from core.thumbnail_cache import invalidate_actress
            invalidate_actress(name)
        except Exception:
            logger.exception(
                "[actress_edit] fill_from_web invalidate thumb 失敗 name=%s", name
            )
        try:
            from core.ai_services.actress_faces import kick
            kick()
        except Exception:
            logger.exception("[actress_edit] fill_from_web kick 失敗")


def fill_from_web(name: str) -> tuple[int, dict]:
    """POST fill-from-web：只補空欄＋缺照片時下載；回 (status, body)。"""
    conn = connection.get_connection()
    try:
        if not _has_card(conn.cursor(), name):
            return 404, {"error": "not_found"}
    finally:
        conn.close()

    source_status: dict = {}
    profile = None
    try:
        result = get_actress_profile(name)
        source_status = result.source_status or {}
        profile = result.data
    except Exception:
        logger.exception(
            "[actress_edit] fill_from_web get_actress_profile 失敗 name=%s", name
        )

    notice_sources = summarize_sources(source_status)
    fetch_notice = (
        None
        if notice_sources is None
        else {"sources": notice_sources, "card_created": False}
    )

    if profile is None:
        return 200, {
            "success": True,
            "filled": [],
            "photo_added": False,
            "fetch_notice": fetch_notice,
        }

    photo_added = False
    photo_url = profile.get("photo_url")
    photo_source = profile.get("photo_source")
    need_photo = get_local_photo_path(name) is None
    if need_photo:
        if photo_url:
            try:
                photo_added = bool(
                    download_actress_photo(
                        name, photo_url, photo_source, only_if_missing=True
                    )
                )
            except Exception:
                logger.exception(
                    "[actress_edit] fill_from_web download_actress_photo 失敗 name=%s",
                    name,
                )
                photo_added = False

    values = _extract_fill_values(profile)
    filled: list[str] = []

    conn = connection.get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        try:
            before = _read_actress_row(cursor, name)
            if before is None:
                conn.rollback()
                return 404, {"error": "not_found"}

            sets, vals = _build_fill_update(values)
            if photo_added:
                sets.append("photo_source = ?")
                vals.append(photo_source)

            if sets:
                sets.append("updated_at = CURRENT_TIMESTAMP")
                sql = f"UPDATE actresses SET {', '.join(sets)} WHERE name = ?"
                vals.append(name)
                cursor.execute(sql, tuple(vals))

            after = _read_actress_row(cursor, name)
            filled = _diff_filled(before, after)

            if filled and _pts_is_fillable(before.get("primary_text_source")):
                pts = profile.get("primary_text_source")
                if pts:
                    cursor.execute(
                        """UPDATE actresses
                           SET primary_text_source = ?,
                               updated_at = CURRENT_TIMESTAMP
                           WHERE name = ?""",
                        (pts, name),
                    )

            conn.commit()
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()

    _post_commit_fill_effects(
        name, text_filled=bool(filled), photo_added=photo_added
    )
    return 200, {
        "success": True,
        "filled": filled,
        "photo_added": photo_added,
        "fetch_notice": fetch_notice,
    }
