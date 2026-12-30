"""core.database.connection — DB 路徑、連線與 schema 初始化（spec-87 子模組）。

get_db_path / get_connection / init_db / _migrate_old_aliases 同住於此。
"""
import sqlite3
import json
import time
from pathlib import Path

from core.data_root import get_data_root
from core.logger import get_logger
from core.database import picks
from core.database.version_tracker import _RevisionTrackingConnection

logger = get_logger(__name__)


def get_db_path() -> Path:
    """獲取資料庫路徑 (output/openaver.db)"""
    db_dir = get_data_root()
    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir / "openaver.db"


def get_connection(db_path: Path = None, read_only: bool = False) -> sqlite3.Connection:
    """取得資料庫連線，啟用 WAL 模式。

    read_only=True 的只讀連線不裝精選副本 trigger，所以用 query_only 擋住寫入——要寫 videos 的一律用預設連線。
    """
    if db_path is None:
        db_path = get_db_path()

    conn = sqlite3.connect(str(db_path), factory=_RevisionTrackingConnection)
    # 啟用 WAL 模式以提升並發效能
    conn.execute("PRAGMA journal_mode=WAL")
    if read_only:
        conn.execute("PRAGMA query_only=ON")
        return conn
    picks.register_functions(conn)
    picks.install_copy_triggers(conn)
    return conn


def _migrate_old_aliases(rows: list) -> list:
    """將舊 directional alias rows 跟鏈合併為平坦 groups。

    Args:
        rows: list of (old_name, new_name) tuples from the old actress_aliases table

    Returns:
        list of dicts: [{"primary_name": str, "aliases": list[str]}, ...]
    """
    edges = {old: new for old, new in rows}  # old → new

    visited: set = set()
    groups: dict = {}  # endpoint → [members]

    for start in list(edges.keys()):
        if start in visited:
            continue

        chain: list = []
        node = start
        seen_in_chain: set = set()

        while node in edges:
            if node == edges[node]:
                # 自我指向：A→A，跳過整個 start
                logger.warning("Alias migration: self-reference '%s', skipping", node)
                visited.add(node)
                chain = []  # 清空，不產生 group
                node = None
                break
            if node in seen_in_chain:
                # 循環偵測：以當前 node 為 endpoint，中斷鏈
                logger.warning("Alias migration: cycle detected at '%s', breaking chain", node)
                break
            chain.append(node)
            seen_in_chain.add(node)
            visited.add(node)
            node = edges[node]

        if node is None:
            # 自我指向 — 跳過
            continue

        # node 是 endpoint（鏈的終點）；chain 是路徑上的節點（不含 endpoint）
        aliases = [x for x in chain if x != node]
        if aliases:
            groups.setdefault(node, []).extend(aliases)

    # 去重（匯流時多條鏈可能重複 append 同一名字）
    return [
        {"primary_name": pk, "aliases": list(dict.fromkeys(members))}
        for pk, members in groups.items()
    ]


def _ensure_notifications_schema(cursor: sqlite3.Cursor) -> None:
    """建立通知表並補舊庫缺少的連結欄位。"""
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            timestamp REAL NOT NULL,
            level TEXT NOT NULL,
            title_key TEXT NOT NULL,
            message TEXT DEFAULT '',
            task_type TEXT,
            is_read INTEGER DEFAULT 0,
            url TEXT
        )
    """)
    existing_notification_cols = {
        row[1] for row in cursor.execute("PRAGMA table_info(notifications)").fetchall()
    }
    if 'url' not in existing_notification_cols:
        cursor.execute("ALTER TABLE notifications ADD COLUMN url TEXT")


# 圖片相似向量表（186-T4a，CD-186-9）：一部片一列，dim=0 且 vec=b'' ＝封面讀不到、試過了。
_VIDEO_EMBEDDINGS_DDL = """
    CREATE TABLE IF NOT EXISTS video_embeddings (
        video_id INTEGER PRIMARY KEY,
        model TEXT NOT NULL,
        dim INTEGER NOT NULL,
        vec BLOB NOT NULL,
        cover_path TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL
    )
"""

# 片商 → JavBus 作品頁代號對應表（173-T2，CD-173-5）。
# 三態：有列 found／有列 not_found／沒有列＝沒查過。maker_key 對後端是不透明字串。
_MAKER_JAVBUS_MAP_DDL = """
CREATE TABLE IF NOT EXISTS maker_javbus_map (
    maker_key  TEXT PRIMARY KEY,
    status     TEXT NOT NULL CHECK (status IN ('found','not_found')),
    kind       TEXT NOT NULL DEFAULT '' CHECK (kind IN ('','censored','uncensored')),
    studio_id  TEXT NOT NULL DEFAULT '',
    label      TEXT NOT NULL DEFAULT '',
    checked_at REAL NOT NULL,
    CHECK ((status='found' AND kind<>'' AND studio_id<>'') OR (status='not_found' AND kind='' AND studio_id=''))
)
"""

# 198a-T2a CD-198a-3：videos 探針欄（DB-only）；idempotent ADD，形狀同 has_plot。
_MEDIA_PROBE_COLUMNS = (
    ('media_probe_status', 'TEXT DEFAULT NULL'),
    ('media_probe_mtime', 'REAL DEFAULT NULL'),
    ('media_probe_size', 'INTEGER DEFAULT NULL'),
    ('media_probed_at', 'TIMESTAMP DEFAULT NULL'),
    ('media_width', 'INTEGER DEFAULT NULL'),
    ('media_height', 'INTEGER DEFAULT NULL'),
    ('media_video_format', 'TEXT DEFAULT NULL'),
    ('media_duration_ms', 'INTEGER DEFAULT NULL'),
    ('media_hdr_format', 'TEXT DEFAULT NULL'),
    ('media_frame_rate', 'REAL DEFAULT NULL'),
    ('media_bitrate', 'INTEGER DEFAULT NULL'),
    ('media_container', 'TEXT DEFAULT NULL'),
    ('media_audio_langs', 'TEXT DEFAULT NULL'),
    ('media_subtitle_langs', 'TEXT DEFAULT NULL'),
    ('media_truncated', 'INTEGER DEFAULT NULL'),
)


def _migrate_media_probe_columns(cursor, existing_cols: set) -> None:
    """ALTER TABLE 加 15 個 media_* 欄；已存在則跳過。"""
    for col, decl in _MEDIA_PROBE_COLUMNS:
        if col not in existing_cols:
            cursor.execute(f"ALTER TABLE videos ADD COLUMN {col} {decl}")


# 200b-T2 CD-200b-4：videos 封面簽章兩欄（DB-only）；idempotent ADD，形狀同上。
_COVER_SIG_COLUMNS = (
    ('cover_mtime_ns', 'INTEGER DEFAULT NULL'),
    ('cover_size', 'INTEGER DEFAULT NULL'),
)


def _migrate_cover_sig_columns(cursor, existing_cols: set) -> None:
    """ALTER TABLE 加 2 個 cover_* 欄；已存在則跳過。"""
    for col, decl in _COVER_SIG_COLUMNS:
        if col not in existing_cols:
            cursor.execute(f"ALTER TABLE videos ADD COLUMN {col} {decl}")


def _migrate_pick_tiers(cursor, existing_cols: set) -> None:
    """精選等級升級遷移（201-T1 CD-201-2）：舊精選值（>0）一次升為金 3。

    標記存在於 app_meta 的 pick_tiers_v1＝已升級過，已有標記則整個 no-op。
    標記不存在時：'user_rating' in existing_cols 才 UPDATE（不碰 updated_at）；
    無論欄位在不在都寫標記（全新 DB、無該欄的舊 DB 是欄位在遷移之後才由
    init_db 的 ALTER 建立，若不寫標記第二次啟動會把使用者設的銅升成金）。
    不另開交易，沿用 init_db 末尾那一次 commit。
    """
    done = cursor.execute("SELECT 1 FROM app_meta WHERE key = 'pick_tiers_v1'").fetchone()
    if done:
        return
    if 'user_rating' in existing_cols:
        cursor.execute("UPDATE videos SET user_rating = 3 WHERE user_rating > 0")
    cursor.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('pick_tiers_v1', '1')")


def _migrate_videos_db_only_columns(cursor, existing_cols: set) -> None:
    """videos DB-only 欄遷移總入口：依序跑 media 探針欄、封面簽章欄與精選等級升級。"""
    _migrate_media_probe_columns(cursor, existing_cols)
    _migrate_cover_sig_columns(cursor, existing_cols)
    _migrate_pick_tiers(cursor, existing_cols)


def _create_tag_blacklist_table(cursor) -> None:
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tag_blacklist (
            key         TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


def init_db(db_path: Path = None) -> None:
    """初始化資料庫 Schema"""
    conn = get_connection(db_path)
    cursor = conn.cursor()

    # 創建影片表格
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            number TEXT,
            title TEXT,
            original_title TEXT,
            actresses TEXT,
            maker TEXT,
            director TEXT DEFAULT '',
            series TEXT,
            label TEXT DEFAULT '',
            tags TEXT,
            sample_images TEXT DEFAULT '',
            user_tags TEXT DEFAULT '[]',
            output_dir TEXT DEFAULT '',
            duration INTEGER,
            size_bytes INTEGER,
            cover_path TEXT,
            release_date TEXT,
            mtime REAL,
            nfo_mtime REAL,
            scrape_attempted_at REAL DEFAULT 0,
            auto_focal TEXT DEFAULT '',
            crop_mode TEXT NOT NULL DEFAULT 'auto',
            focal_attempted_at TIMESTAMP DEFAULT NULL,
            focal_model TEXT NOT NULL DEFAULT 'local-pigo',
            ai_tagged_at TIMESTAMP DEFAULT NULL,
            has_plot INTEGER DEFAULT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 創建索引
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_videos_number ON videos(number)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_videos_path ON videos(path)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_videos_maker ON videos(maker)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_videos_cover_path ON videos(cover_path)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_videos_number_upper ON videos(UPPER(number))
    """)

    # 女優別名表 — 偵測舊 schema (old_name 欄位) 並執行跟鏈遷移
    existing_alias_cols = {
        row[1] for row in cursor.execute("PRAGMA table_info(actress_aliases)").fetchall()
    }
    if "old_name" in existing_alias_cols:
        # 舊 schema：執行跟鏈遷移
        logger.info("Detected old actress_aliases schema (old_name column); migrating…")
        rows = cursor.execute(
            "SELECT old_name, new_name FROM actress_aliases"
        ).fetchall()
        groups = _migrate_old_aliases(rows)
        cursor.execute("ALTER TABLE actress_aliases RENAME TO actress_aliases_legacy")
        cursor.execute("""
            CREATE TABLE actress_aliases (
                primary_name  TEXT PRIMARY KEY,
                aliases       TEXT NOT NULL DEFAULT '[]',
                source        TEXT NOT NULL DEFAULT 'manual',
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        for g in groups:
            cursor.execute(
                """INSERT INTO actress_aliases (primary_name, aliases, source)
                   VALUES (?, ?, 'manual')""",
                (g["primary_name"], json.dumps(g["aliases"], ensure_ascii=False)),
            )
        logger.info("Migration complete: %d groups written to new actress_aliases table", len(groups))
    else:
        # 新 schema 或表不存在：直接 CREATE IF NOT EXISTS
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS actress_aliases (
                primary_name  TEXT PRIMARY KEY,
                aliases       TEXT NOT NULL DEFAULT '[]',
                source        TEXT NOT NULL DEFAULT 'manual',
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # 刪除舊 index（新 schema 不需要；IF EXISTS 保證 idempotent）
    cursor.execute("DROP INDEX IF EXISTS idx_actress_aliases_new_name")

    # 創建 tag 別名資料表（完全鏡射 actress_aliases schema，CD-58-3）
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tag_aliases (
            primary_name  TEXT PRIMARY KEY,
            aliases       TEXT NOT NULL DEFAULT '[]',
            source        TEXT NOT NULL DEFAULT 'manual',
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    _create_tag_blacklist_table(cursor)

    # 創建女優資料表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS actresses (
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
            user_rating INTEGER NOT NULL DEFAULT 0,
            photo_fp_path TEXT DEFAULT '',
            photo_fp_mtime_ns INTEGER DEFAULT 0,
            photo_fp_size INTEGER DEFAULT 0,
            face_status TEXT NOT NULL DEFAULT '',
            face_box TEXT DEFAULT '',
            face_model TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 創建書籤資料表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS wishlist (
            number TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            actresses TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            maker TEXT DEFAULT '',
            director TEXT DEFAULT '',
            series TEXT DEFAULT '',
            label TEXT DEFAULT '',
            duration INTEGER,
            release_date TEXT DEFAULT '',
            cover_path TEXT DEFAULT '',
            sample_images TEXT DEFAULT '',
            preview_sample_images TEXT DEFAULT '',
            source TEXT DEFAULT '',
            source_url TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_wishlist_created_at ON wishlist(created_at)
    """)

    _ensure_notifications_schema(cursor)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS organize_failures (
            key TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            number TEXT NOT NULL,
            duplicate_target TEXT DEFAULT '',
            attempt_count INTEGER DEFAULT 1,
            last_failed_at REAL NOT NULL
        )
    """)

    cursor.execute(_MAKER_JAVBUS_MAP_DDL)

    cursor.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    cursor.execute(_VIDEO_EMBEDDINGS_DDL)

    # Migration: 加入 Phase 37 新欄位
    existing_cols = {row[1] for row in cursor.execute("PRAGMA table_info(videos)").fetchall()}
    if 'director' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN director TEXT DEFAULT ''")
    if 'label' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN label TEXT DEFAULT ''")
    if 'sample_images' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN sample_images TEXT DEFAULT ''")

    # Migration: 加入 Phase 41b user_tags 欄位
    if 'user_tags' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN user_tags TEXT DEFAULT '[]'")

    # Migration: 加入 89a output_dir 欄位
    if 'output_dir' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN output_dir TEXT DEFAULT ''")

    # Migration: 加入 89b scrape_attempted_at 欄位 + 一次性 backfill
    if 'scrape_attempted_at' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN scrape_attempted_at REAL DEFAULT 0")
        cursor.execute(
            """UPDATE videos SET scrape_attempted_at = ?
               WHERE scrape_attempted_at = 0
               AND (cover_path != '' OR nfo_mtime > 0 OR output_dir != '');""",
            (time.time(),)
        )

    # Migration: 57b — 移除 v0.8.6 視覺搜尋欄位（idempotent；clean install 不爆）
    # DROP INDEX 必先於 DROP COLUMN（SQLite 不允許 drop 被 index 引用的 column）
    cursor.execute("DROP INDEX IF EXISTS idx_videos_clip_model_id")  # IF EXISTS 本身 idempotent  # 57d 連帶刪
    if 'clip_embedding' in existing_cols:  # 57d 連帶刪
        cursor.execute("ALTER TABLE videos DROP COLUMN clip_embedding")  # 57d 連帶刪
        existing_cols.discard('clip_embedding')  # 57d 連帶刪
    if 'clip_model_id' in existing_cols:  # 57d 連帶刪
        cursor.execute("ALTER TABLE videos DROP COLUMN clip_model_id")  # 57d 連帶刪
        existing_cols.discard('clip_model_id')  # 57d 連帶刪

    # Migration: 加入 98a auto_focal / crop_mode 欄位（videos）
    if 'auto_focal' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN auto_focal TEXT DEFAULT ''")
    if 'crop_mode' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN crop_mode TEXT NOT NULL DEFAULT 'auto'")

    # Migration: 加入 focal_attempted_at 欄位（videos，Codex PR#105 P2 修復 — 無臉偵測結果
    # 也存 format_focal(None) == ''，若不記「試過了」會被 get_empty_focal_candidates
    # 每次重掃無限重排。nullable：NULL = 從未偵測過，非 NULL = 偵測跑過（不論有臉/無臉）。
    if 'focal_attempted_at' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN focal_attempted_at TIMESTAMP DEFAULT NULL")

    # Migration: focal_model（187a-T2；舊列 DEFAULT local-pigo；唯一寫入者 update_auto_focal）
    if 'focal_model' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN focal_model TEXT NOT NULL DEFAULT 'local-pigo'")

    # Migration: ai_tagged_at（188b-T1；DB-only，不進 Video dataclass；有值＝AI 標過）
    if 'ai_tagged_at' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN ai_tagged_at TIMESTAMP DEFAULT NULL")

    # Migration: has_plot（187b-T2a；三態 NULL/0/1；掃描寫 True/False，舊列留 NULL 由回填 pass 補）
    if 'has_plot' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN has_plot INTEGER DEFAULT NULL")
    _migrate_videos_db_only_columns(cursor, existing_cols)  # 198a-T2a CD-198a-3；200b-T2 封面簽章兩欄
    # Migration: 加入 user_rating 欄位（video_picks 精選主表副本；0=未精選／1=銅／2=銀／3=金。
    # 由 picks 寫入：點星、升級、連線 trigger、啟動對齊；upsert 與 repath 動態欄位一律排除）
    if 'user_rating' not in existing_cols:
        cursor.execute("ALTER TABLE videos ADD COLUMN user_rating INTEGER NOT NULL DEFAULT 0")

    # Migration: 加入 98a focal + photo fingerprint 欄位（actresses，CD-98a-8 新 guarded block）
    existing_actress_cols = {
        row[1] for row in cursor.execute("PRAGMA table_info(actresses)").fetchall()
    }
    if 'auto_focal' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN auto_focal TEXT DEFAULT ''")
    if 'crop_mode' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN crop_mode TEXT NOT NULL DEFAULT 'auto'")
    if 'user_rating' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN user_rating INTEGER NOT NULL DEFAULT 0")
    if 'photo_fp_path' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN photo_fp_path TEXT DEFAULT ''")
    if 'photo_fp_mtime_ns' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN photo_fp_mtime_ns INTEGER DEFAULT 0")
    if 'photo_fp_size' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN photo_fp_size INTEGER DEFAULT 0")
    # Migration: 207c 臉部結果欄位
    if 'face_status' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN face_status TEXT NOT NULL DEFAULT ''")
    if 'face_box' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN face_box TEXT DEFAULT ''")
    if 'face_model' not in existing_actress_cols:
        cursor.execute("ALTER TABLE actresses ADD COLUMN face_model TEXT DEFAULT ''")

    picks.create_table(cursor)
    conn.commit()
    picks.upgrade(conn, db_path)
    conn.close()
