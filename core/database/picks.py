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


def _card_idents(conn) -> dict[str, str]:
    """整庫讀一次、用影片牆同一支 group_works 分組，回 {路徑: 那張卡番號的身分}；失敗回 {}。

    走升級自己的連線（交易內）；不套路徑對應：同一個資料夾的列在庫裡寫法相同就會分在一起。
    """
    from core.database.video import Video
    from core.path_utils import uri_to_local_fs_path
    from core.version_group import group_number, group_works

    try:
        cursor = conn.execute("SELECT * FROM videos ORDER BY id")
        columns = [col[0] for col in cursor.description]
        videos = [Video.from_row(row, columns) for row in cursor]
        return {
            member.path: pick_ident(number, None)
            for work in group_works(videos, lambda v: uri_to_local_fs_path(v.path, {}))
            for version in work.versions
            if number_ident(number := group_number(version))
            for member in version.members
        }
    except Exception as e:
        logger.warning("[video_picks] 升級分組失敗，退回依列自身番號或位置記精選: %s", e)
        return {}


def upgrade(conn) -> None:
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
        if rows:
            card_of = _card_idents(conn)
            for path, number, rating in rows:
                _keep_highest(picked, card_of.get(path) or pick_ident(number, path), rating)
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


def write_works(conn, works: list[tuple[list, list[tuple]]], value: int) -> list[str]:
    """依卡片番號與成員快照寫入 video_picks 並一次 UPDATE 同步副本（不 commit）。

    每部作品為 (numbers, members)：numbers 是各版本卡片顯示的番號（group_number），
    members 是 [(number, path)]；只用 numbers 算身分，避免成員被檔尾標記誤猜的番號污染精選表。
    """
    # ranker-invalidate-ok: 精選不是排序特徵
    if not works:
        return []
    put: set[str] = set()
    drop: set[str] = set()
    all_member_paths: list[str] = []
    for numbers, members in works:
        shown = {pick_ident(n, None) for n in numbers if number_ident(n)}
        places: set[str] = set()
        for _, path in members:
            all_member_paths.append(path)
            places.add(pick_ident(None, path))
        if value <= 0:
            drop |= shown | places
        elif shown:
            put |= shown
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
