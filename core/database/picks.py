"""core.database.picks — 精選主表（video_picks）、SQL 函式註冊、升級與寫入。"""

from core.logger import get_logger
from core.pick_ident import number_ident, pick_ident

logger = get_logger(__name__)

_UPGRADE_KEY = "video_picks_v1"


def register_functions(conn) -> None:
    """在 SQLite 連線上註冊 deterministic 的 pick_ident(number, path) 函式。"""
    conn.create_function("pick_ident", 2, pick_ident, deterministic=True)


def create_table(cursor) -> None:
    """建立精選主表 video_picks（若尚未存在）。"""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS video_picks (
            ident TEXT PRIMARY KEY,
            rating INTEGER NOT NULL
        )
        """
    )


def sync_copies(conn) -> int:
    """依 video_picks 同步 videos.user_rating 副本（不碰 updated_at、不 commit）。"""
    # ranker-invalidate-ok: 精選不是排序特徵
    cursor = conn.execute(
        """
        UPDATE videos
        SET user_rating = COALESCE(
            (SELECT rating FROM video_picks WHERE ident = pick_ident(videos.number, videos.path)),
            0
        )
        WHERE user_rating IS NOT COALESCE(
            (SELECT rating FROM video_picks WHERE ident = pick_ident(videos.number, videos.path)),
            0
        )
        """
    )
    return cursor.rowcount


def install_copy_triggers(conn) -> None:
    """已升級的庫才在這條連線裝 TEMP trigger：新增列、番號或路徑改變後照精選表填副本。"""
    # ranker-invalidate-ok: 精選不是排序特徵
    found = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master"
        " WHERE type = 'table' AND name IN ('app_meta', 'videos', 'video_picks')"
    ).fetchone()[0]
    if found != 3 or not _is_upgraded(conn):
        return
    copy_sql = (
        "UPDATE videos SET user_rating = COALESCE("
        "(SELECT rating FROM video_picks WHERE ident = pick_ident(NEW.number, NEW.path)), 0)"
        " WHERE id = NEW.id;"
    )
    conn.execute(
        "CREATE TEMP TRIGGER IF NOT EXISTS video_picks_copy_insert"
        " AFTER INSERT ON main.videos"
        f" BEGIN {copy_sql} END"
    )
    conn.execute(
        "CREATE TEMP TRIGGER IF NOT EXISTS video_picks_copy_update"
        " AFTER UPDATE OF number, path ON main.videos"
        " WHEN NEW.number IS NOT OLD.number OR NEW.path IS NOT OLD.path"
        f" BEGIN {copy_sql} END"
    )


def _is_upgraded(conn) -> bool:
    row = conn.execute(
        "SELECT 1 FROM app_meta WHERE key = ?", (_UPGRADE_KEY,)
    ).fetchone()
    return row is not None


def _mark_upgraded(conn) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, '1')",
        (_UPGRADE_KEY,),
    )


def _keep_highest(picked: dict, ident: str, rating: int) -> None:
    picked[ident] = max(rating, picked.get(ident, 0))


def _loose_numbers(db_path, paths: list[str]) -> dict[str, set[str]]:
    """將沒番號的有星列透過作品分組對應到該卡的番號身分集合；失敗回 {}。"""
    from core.config import load_config
    from core.database.video import VideoRepository
    from core.version_group import resolve_works_bulk

    try:
        path_mappings = load_config().get("gallery", {}).get("path_mappings", {}) or {}
        works = resolve_works_bulk(VideoRepository(db_path), paths, path_mappings)
        out: dict[str, set[str]] = {}
        for path in paths:
            work = works.get(path)
            if work is None:
                continue
            idents = {
                pick_ident(m.number, m.path)
                for v in work.versions
                for m in v.members
                if number_ident(m.number)
            }
            if idents:
                out[path] = idents
        return out
    except Exception as e:
        logger.warning("[video_picks] 升級分組失敗，未定番號列退回記位置: %s", e)
        return {}


def upgrade(conn, db_path) -> None:
    """一次性將既有 videos.user_rating 升級搬入 video_picks（獨立 BEGIN IMMEDIATE 交易）。"""
    if _is_upgraded(conn):
        return
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _is_upgraded(conn):
            conn.commit()
            return
        rows = conn.execute(
            "SELECT path, number, user_rating FROM videos WHERE user_rating > 0"
        ).fetchall()
        picked: dict[str, int] = {}
        loose: list[tuple[str, int]] = []
        for path, number, rating in rows:
            if number_ident(number):
                _keep_highest(picked, pick_ident(number, path), rating)
            else:
                loose.append((path, rating))
        if loose:
            loose_map = _loose_numbers(db_path, [p for p, _ in loose])
            for path, rating in loose:
                idents = loose_map.get(path) or {pick_ident(None, path)}
                for ident in idents:
                    _keep_highest(picked, ident, rating)
        if picked:
            conn.executemany(
                "INSERT OR REPLACE INTO video_picks (ident, rating) VALUES (?, ?)",
                list(picked.items()),
            )
        sync_copies(conn)
        _mark_upgraded(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def write_works(conn, works: list[list[tuple]], value: int) -> list[str]:
    """依呼叫端傳入的作品成員快照寫入 video_picks 並一次 UPDATE 同步副本（不 commit）。"""
    # ranker-invalidate-ok: 精選不是排序特徵
    if not works:
        return []
    put: set[str] = set()
    drop: set[str] = set()
    all_member_paths: list[str] = []
    for work in works:
        nums: set[str] = set()
        places: set[str] = set()
        for number, path in work:
            all_member_paths.append(path)
            if number_ident(number):
                nums.add(pick_ident(number, path))
            places.add(pick_ident(None, path))
        if value <= 0:
            drop |= nums | places
        elif nums:
            put |= nums
            drop |= places
        else:
            put |= places

    to_delete = drop - put
    if to_delete:
        conn.executemany(
            "DELETE FROM video_picks WHERE ident = ?",
            [(ident,) for ident in to_delete],
        )
    if put:
        conn.executemany(
            """
            INSERT INTO video_picks (ident, rating) VALUES (?, ?)
            ON CONFLICT(ident) DO UPDATE SET rating = excluded.rating
            """,
            [(ident, value) for ident in put],
        )

    targets = list(put | drop)
    if targets:
        placeholders = ",".join("?" for _ in targets)
        rows = conn.execute(
            f"""
            UPDATE videos
            SET user_rating = COALESCE(
                (SELECT rating FROM video_picks WHERE ident = pick_ident(videos.number, videos.path)),
                0
            ),
            updated_at = CURRENT_TIMESTAMP
            WHERE pick_ident(number, path) IN ({placeholders})
            RETURNING path
            """,
            targets,
        ).fetchall()
        hit_paths = [row[0] for row in rows]
    else:
        hit_paths = []

    return list(dict.fromkeys(hit_paths + all_member_paths))
