"""core.database.video — Video 資料模型與 VideoRepository（spec-87 子模組）。"""
import sqlite3
import json
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path
from typing import Optional, List, Tuple
from datetime import datetime

from core.logger import get_logger

from . import connection

logger = get_logger(__name__)

# get_mtime_index() 的哨兵值：sample_images 欄位壞掉（空字串／NULL／損毀 JSON／
# 非 list 合法 JSON）時的張數「未知」標記。負值刻意選擇，因為真實檔案系統掃描
# 算出來的張數恆為 >= 0，兩者永遠不相等，比對式會自然觸發重掃（見
# get_mtime_index() docstring，TASK-118b-T9 Opus 裁決④）。
_SAMPLE_COUNT_UNKNOWN = -1


@dataclass
class Video:
    """影片資料模型"""
    id: Optional[int] = None
    path: str = ""
    number: Optional[str] = None
    title: str = ""
    original_title: str = ""
    actresses: List[str] = field(default_factory=list)  # JSON
    maker: str = ""
    director: str = ""
    series: Optional[str] = None
    label: str = ""
    tags: List[str] = field(default_factory=list)  # JSON
    user_tags: List[str] = field(default_factory=list)  # JSON - 用戶自訂標籤
    sample_images: List[str] = field(default_factory=list)  # JSON
    duration: Optional[int] = None
    size_bytes: int = 0
    cover_path: str = ""
    output_dir: str = ''
    release_date: str = ""
    mtime: float = 0.0
    nfo_mtime: float = 0.0
    scrape_attempted_at: float = 0.0
    auto_focal: str = ''
    crop_mode: str = 'auto'
    focal_attempted_at: Optional[str] = None  # NULL=從未偵測過；非 NULL=偵測跑過（Codex PR#105 P2）
    user_rating: int = 0  # 精選等級（spec-123；201-T1 等級制）：0 未精選／1 銅／2 銀／3 金；
    # 判準恆為 > 0，只由 set_user_rating()/
    # set_user_rating_bulk() 與 repath() 分支 3 的 max() 合併寫入（CD-123-1/3/4）
    has_plot: Optional[bool] = None  # 187b：True=非空 <plot>、False=已確認沒有、None=未知
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # 226b CD-1：非欄位（不加型別註記、不進 dataclass fields / to_dict() / UPSERT）
    _probe_raw = None
    _probe_view = None

    @property
    def probe(self) -> Optional['MediaProbeView']:
        """Lazy 探針視圖；未載入或 media_probe_status 為 NULL 時回 None。"""
        if self._probe_raw is None:
            return None
        if self._probe_view is None:
            self._probe_view = MediaProbeView.from_row_dict(self._probe_raw)
        return self._probe_view

    @classmethod
    def from_video_info(cls, info) -> 'Video':
        """從 gallery_scanner.VideoInfo 轉換"""
        # info.actor 是逗號分隔字串 → list
        actresses = [a.strip() for a in info.actor.split(',') if a.strip()] if info.actor else []
        # info.genre 是逗號分隔字串 → list
        tags = [g.strip() for g in info.genre.split(',') if g.strip()] if info.genre else []

        # 將 FileTime (Windows) 轉回 Unix timestamp
        # FileTime 是從 1601-01-01 開始的 100ns 單位
        # scanner 中: int(stat.st_mtime * 10000000 + 116444736000000000)
        # 反向轉換: (filetime - 116444736000000000) / 10000000
        mtime_unix = 0.0
        if info.mtime > 0:
            try:
                mtime_unix = (info.mtime - 116444736000000000) / 10000000.0
            except (ValueError, OverflowError):
                mtime_unix = 0.0

        return cls(
            path=info.path,
            number=info.num or None,
            title=info.title,
            original_title=info.originaltitle,
            actresses=actresses,
            maker=info.maker,
            director=info.director or '',
            series=info.series or None,
            label=info.label or '',
            tags=tags,
            user_tags=info.user_tags or [],
            sample_images=info.sample_images or [],
            duration=info.duration,
            size_bytes=info.size,
            cover_path=info.img,
            release_date=info.date,
            mtime=mtime_unix,
            nfo_mtime=0.0,  # VideoInfo 沒有直接的 nfo_mtime
            has_plot=info.has_plot,
        )

    def to_dict(self) -> dict:
        """轉為字典（JSON 欄位序列化）"""
        data = asdict(self)
        # 序列化 JSON 欄位
        data['actresses'] = json.dumps(self.actresses, ensure_ascii=False)
        data['tags'] = json.dumps(self.tags, ensure_ascii=False)
        data['user_tags'] = json.dumps(self.user_tags, ensure_ascii=False)
        data['sample_images'] = json.dumps(self.sample_images, ensure_ascii=False)
        # 序列化 datetime
        if self.created_at:
            data['created_at'] = self.created_at.isoformat()
        if self.updated_at:
            data['updated_at'] = self.updated_at.isoformat()
        return data

    @classmethod
    def from_row(cls, row: tuple, columns: List[str]) -> 'Video':
        """從資料庫 row 建立"""
        data = dict(zip(columns, row, strict=True))

        # 反序列化 JSON 欄位
        if 'actresses' in data and data['actresses']:
            try:
                data['actresses'] = json.loads(data['actresses'])
            except json.JSONDecodeError:
                data['actresses'] = []
        else:
            data['actresses'] = []

        if 'tags' in data and data['tags']:
            try:
                data['tags'] = json.loads(data['tags'])
            except json.JSONDecodeError:
                data['tags'] = []
        else:
            data['tags'] = []

        if 'user_tags' in data and data['user_tags']:
            try:
                data['user_tags'] = json.loads(data['user_tags'])
            except json.JSONDecodeError:
                data['user_tags'] = []
        else:
            data['user_tags'] = []

        if 'sample_images' in data and data['sample_images']:
            try:
                data['sample_images'] = json.loads(data['sample_images'])
            except json.JSONDecodeError:
                data['sample_images'] = []
        else:
            data['sample_images'] = []

        # 反序列化 datetime
        if 'created_at' in data and data['created_at']:
            if isinstance(data['created_at'], str):
                data['created_at'] = datetime.fromisoformat(data['created_at'])

        if 'updated_at' in data and data['updated_at']:
            if isinstance(data['updated_at'], str):
                data['updated_at'] = datetime.fromisoformat(data['updated_at'])

        # 226b CD-1：在濾掉非欄位前先取出探針原始欄位（用 DB 原值）
        probe_raw = (
            {k: data.get(k) for k in _MEDIA_PROBE_COLS}
            if 'media_probe_status' in data
            else None
        )

        # focal_model 等不進 dataclass 的 DB 欄位：過濾後再建，避免 TypeError 癱瘓讀取
        allowed = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in allowed}
        # SQLite INTEGER 0/1 → bool；NULL 保持 None（CD-187b-1）
        if data.get('has_plot') is not None:
            data['has_plot'] = bool(data['has_plot'])
        video = cls(**data)
        return _attach_probe_raw(video, probe_raw)


def _parse_lang_tuple(raw) -> tuple:
    """DB TEXT JSON array → tuple[str, ...]；壞值／NULL → ()。"""
    if not raw:
        return ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(x) for x in raw)
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(str(x) for x in parsed)


@dataclass(frozen=True)
class MediaProbeView:
    """DB-only 探針欄位視圖（CD-198a-3〔補〕）；屬性名＝欄位名。"""

    path: str
    mtime: float | None
    size_bytes: int | None
    media_probe_status: str | None
    media_probe_mtime: float | None
    media_probe_size: int | None
    media_probed_at: str | None
    media_width: int | None
    media_height: int | None
    media_video_format: str | None
    media_duration_ms: int | None
    media_hdr_format: str | None
    media_frame_rate: float | None
    media_bitrate: int | None
    media_container: str | None
    media_audio_langs: tuple
    media_subtitle_langs: tuple
    media_truncated: int | None

    @property
    def key_matches(self) -> bool:
        """status 非 NULL 且探針 key == 列當前 (mtime, size_bytes)（I4）。"""
        if self.media_probe_status is None:
            return False
        return (
            self.media_probe_mtime == self.mtime
            and self.media_probe_size == self.size_bytes
        )

    @property
    def is_ok_current(self) -> bool:
        """status=='ok' 且 key_matches（I2 同一條件）。"""
        return self.media_probe_status == 'ok' and self.key_matches

    @classmethod
    def from_row_dict(cls, data: dict) -> "MediaProbeView":
        return cls(
            path=data["path"],
            mtime=data.get("mtime"),
            size_bytes=data.get("size_bytes"),
            media_probe_status=data.get("media_probe_status"),
            media_probe_mtime=data.get("media_probe_mtime"),
            media_probe_size=data.get("media_probe_size"),
            media_probed_at=data.get("media_probed_at"),
            media_width=data.get("media_width"),
            media_height=data.get("media_height"),
            media_video_format=data.get("media_video_format"),
            media_duration_ms=data.get("media_duration_ms"),
            media_hdr_format=data.get("media_hdr_format"),
            media_frame_rate=data.get("media_frame_rate"),
            media_bitrate=data.get("media_bitrate"),
            media_container=data.get("media_container"),
            media_audio_langs=_parse_lang_tuple(data.get("media_audio_langs")),
            media_subtitle_langs=_parse_lang_tuple(data.get("media_subtitle_langs")),
            media_truncated=data.get("media_truncated"),
        )


_MEDIA_PROBE_COLS = (
    "path",
    "mtime",
    "size_bytes",
    "media_probe_status",
    "media_probe_mtime",
    "media_probe_size",
    "media_probed_at",
    "media_width",
    "media_height",
    "media_video_format",
    "media_duration_ms",
    "media_hdr_format",
    "media_frame_rate",
    "media_bitrate",
    "media_container",
    "media_audio_langs",
    "media_subtitle_langs",
    "media_truncated",
)
_MEDIA_PROBE_SELECT_COLS = ", ".join(_MEDIA_PROBE_COLS)
_MEDIA_PROBE_EXTRA_COLS = tuple(
    c for c in _MEDIA_PROBE_COLS if c not in ("path", "mtime", "size_bytes")
)


def _attach_probe_raw(video: 'Video', raw: Optional[dict]) -> 'Video':
    """把 DB 探針原值 dict 掛到非欄位 _probe_raw（status 為 NULL 則保持 None）。"""
    if raw is not None and raw.get("media_probe_status") is not None:
        video._probe_raw = raw
    else:
        video._probe_raw = None
    video._probe_view = None
    return video


# 200c-T3：update_nfo_fields() 可寫欄位白名單（進階編輯 NFO 回寫的窄更新）。
_NFO_EDITABLE_FIELDS = frozenset({
    'title', 'original_title', 'actresses', 'maker', 'series',
    'release_date', 'tags', 'has_plot',
})


def _nfo_field_value(col: str, value):
    """update_nfo_fields() 單欄值轉換：list→JSON、series 空→NULL、has_plot 三態。"""
    if col in ('actresses', 'tags'):
        return json.dumps(value, ensure_ascii=False)
    if col == 'series' and not value:
        return None
    if col == 'has_plot':
        return None if value is None else (1 if value else 0)
    return value


# preserve-on-conflict 欄位集合（CD-98a-6）：比照 path — 首次 INSERT 帶 dataclass 預設值，
# 衝突/repath 走下方 4 個 builder 時不無條件覆蓋。focal 只由專用 update_auto_focal/
# update_manual_focal/reset_focal_to_auto mutator 改寫（update_crop_mode 已於 99a-T7
# retire，production 已無獨立呼叫端）；掃描/重刮的 builder 一律不直接寫入 dataclass 預設值。
#
# 三欄位行為不對稱（Codex PR#105 P2b 修正）：
# - crop_mode：純使用者裁切模式偏好，與封面無關，無條件保留 DB 既有值。
# - auto_focal / focal_attempted_at：是「針對某張封面」算出的結果，若 incoming（本次
#   掃描）cover_path 與 DB 既有 cover_path 相同（metadata-only 衝突）→ 保留既有值；
#   若 cover_path 不同（用戶換封面 / NFO・sidecar 選了不同封面）→ 重置為未偵測
#   （auto_focal='' + focal_attempted_at=NULL），否則舊封面的 stale 焦點結果會讓新
#   封面永遠不被 get_empty_focal_candidates 重新排入偵測，除非手動 force-detect。
_FOCAL_PRESERVE = frozenset({'auto_focal', 'crop_mode', 'focal_attempted_at'})

# ON CONFLICT DO UPDATE 用的條件式 CASE 片段（cover_path 相同才保留舊值，否則重置）。
# videos.<col> 在 upsert 語境中指衝突前既有的 row 值；excluded.<col> 指本次 INSERT 的
# incoming 值——鏡射既有 user_tags/output_dir CASE-WHEN 寫法（見下方 3 個 builder）。
_FOCAL_AUTO_FOCAL_CASE_SQL = (
    "auto_focal = CASE WHEN excluded.cover_path = videos.cover_path "
    "THEN videos.auto_focal ELSE '' END"
)
_FOCAL_ATTEMPTED_AT_CASE_SQL = (
    "focal_attempted_at = CASE WHEN excluded.cover_path = videos.cover_path "
    "THEN videos.focal_attempted_at ELSE NULL END"
)
# crop_mode 版（99a-T1b CD-10）：同封面一律保留（manual/auto/default 皆不動）；
# 換封面時 manual 座標已對新內容失效 → 降回 'auto'（讓 empty-focal gate 能重掃）；
# auto/legacy default 換封面不受影響（只有 auto_focal/focal_attempted_at 被清）。
_FOCAL_CROP_MODE_CASE_SQL = (
    "crop_mode = CASE WHEN excluded.cover_path = videos.cover_path THEN videos.crop_mode "
    "WHEN videos.crop_mode = 'manual' THEN 'auto' ELSE videos.crop_mode END"
)


class VideoRepository:
    """影片資料存取層"""

    def __init__(self, db_path: Path = None):
        self.db_path = db_path or connection.get_db_path()
        self._columns_cache: Optional[List[str]] = None

    def _get_connection(self) -> sqlite3.Connection:
        """取得資料庫連線"""
        return connection.get_connection(self.db_path)

    def _get_columns(self) -> List[str]:
        """取得欄位名稱列表（動態從 PRAGMA table_info 取得，確保與 SELECT * 順序一致）"""
        if self._columns_cache is None:
            conn = self._get_connection()
            try:
                cursor = conn.cursor()
                cursor.execute("PRAGMA table_info(videos)")
                self._columns_cache = [row[1] for row in cursor.fetchall()]
            finally:
                conn.close()
        return self._columns_cache

    def upsert(self, video: Video) -> int:
        """新增或更新影片（根據 path 判斷）

        Returns:
            int: 影片 id
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            video_dict = video.to_dict()
            # 移除自動欄位
            video_dict.pop('id', None)
            video_dict.pop('created_at', None)
            video_dict.pop('updated_at', None)
            video_dict.pop('user_rating', None)  # CD-123-3：只由 set_user_rating() 寫入，排除在動態欄位外

            columns = list(video_dict.keys())
            placeholders = ', '.join(['?'] * len(columns))
            update_parts = []
            for col in columns:
                if col == 'path':
                    continue
                elif col in _FOCAL_PRESERVE:
                    if col == 'crop_mode':
                        # 同封面保留；換封面時 manual 座標已失效 → 降回 auto（CD-10/99a-T1b）
                        update_parts.append(_FOCAL_CROP_MODE_CASE_SQL)
                    elif col == 'auto_focal':
                        # cover_path 相同 → 保留；換封面 → 重置為未偵測（Codex PR#105 P2b）
                        update_parts.append(_FOCAL_AUTO_FOCAL_CASE_SQL)
                    elif col == 'focal_attempted_at':
                        update_parts.append(_FOCAL_ATTEMPTED_AT_CASE_SQL)
                elif col == 'user_tags':
                    # user_tags = '[]' 時視同「不更新」，保留 DB 現有值
                    update_parts.append(
                        "user_tags = CASE WHEN excluded.user_tags = '[]' THEN videos.user_tags ELSE excluded.user_tags END"
                    )
                elif col == 'output_dir':
                    # output_dir = '' 時視同「不更新」，保留 DB 現有值（TASK-89a-T1）
                    update_parts.append(
                        "output_dir = CASE WHEN excluded.output_dir = '' THEN videos.output_dir ELSE excluded.output_dir END"
                    )
                elif col == 'scrape_attempted_at':
                    # scrape_attempted_at = 0 時視同「不更新」，保留 DB 現有值（P2 修正，須與 output_dir 對稱）
                    update_parts.append(
                        "scrape_attempted_at = CASE WHEN excluded.scrape_attempted_at = 0 THEN videos.scrape_attempted_at ELSE excluded.scrape_attempted_at END"
                    )
                else:
                    update_parts.append(f"{col} = excluded.{col}")
            update_clause = ', '.join(update_parts)

            sql = f"""
                INSERT INTO videos ({', '.join(columns)})
                VALUES ({placeholders})
                ON CONFLICT(path) DO UPDATE SET
                    {update_clause},
                    updated_at = CURRENT_TIMESTAMP
            """

            cursor.execute(sql, list(video_dict.values()))
            conn.commit()

            # invalidate ranker cache（寫成功才 invalidate；commit 失敗跳過）
            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            # 取得 id
            cursor.execute("SELECT id FROM videos WHERE path = ?", (video.path,))
            row = cursor.fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def insert_if_ignore(self, video: Video) -> bool:
        """新增影片，path 已存在時不覆蓋任何既有欄位（TASK-89b-T1）。

        鏡射 upsert() 的動態欄位建構，但改用 ON CONFLICT(path) DO NOTHING——
        不建 update_parts / DO UPDATE 分支。實際插入新 row 時（rowcount>0）比照
        upsert() 呼叫 SimilarRankerCache.invalidate()：placeholder row 目前雖不含
        排序特徵欄位、不影響 IDF/相似訊號，但保持「每次 INSERT INTO videos 都 invalidate」
        的 spec-57b 完整性不變式（避免日後 placeholder 補欄位時漏 invalidate 成隱性 stale）。

        Returns:
            bool: True 表示實際插入新 row；False 表示 path 已存在、未動任何欄位。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            video_dict = video.to_dict()
            video_dict.pop('id', None)
            video_dict.pop('created_at', None)
            video_dict.pop('updated_at', None)

            columns = list(video_dict.keys())
            placeholders = ', '.join(['?'] * len(columns))

            sql = f"""
                INSERT INTO videos ({', '.join(columns)})
                VALUES ({placeholders})
                ON CONFLICT(path) DO NOTHING
            """

            cursor.execute(sql, list(video_dict.values()))
            conn.commit()

            inserted = cursor.rowcount > 0
            if inserted:
                # invalidate ranker cache（實際插入才 invalidate；DO NOTHING 命中則跳過）
                try:
                    from core.similar.ranker_cache import SimilarRankerCache
                    SimilarRankerCache.invalidate()
                except Exception:
                    logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            return inserted
        finally:
            conn.close()

    # ── B1 helper ─────────────────────────────────────────────────────────────

    @staticmethod
    def _union_tags(a: list, b: list) -> list:
        """去重保序的 tag 聯集。b 為空時回傳 a。"""
        if not b:
            return list(a)
        seen = list(a)
        for t in b:
            if t not in seen:
                seen.append(t)
        return seen

    def repath(self, old_uri: str | None, new_uri: str, video: Video) -> None:  # noqa: C901 — docstring 已明列四個互斥分支（self-no-op／正常 UPDATE／碰撞 delete-merge／old-not-in-DB），拆分會打散同一顆 SQL 語意單元到多個函式，可讀性不會變好
        """將 DB 中 old_uri 那筆重新對應到 new_uri，保留 id / created_at。

        四分支：
        1. self-no-op : old_uri is None 或 old_uri == new_uri → upsert(video)
        2. 正常 UPDATE : old 在 DB、new 不在 → UPDATE SET path=new_uri + metadata
        3. 碰撞 delete-merge : new 已有一筆 → DELETE old + INSERT...ON CONFLICT
        4. old-not-in-DB : 兩者皆不在 → upsert(video)

        Connection pattern 鏡射 update_user_tags（database.py:840-860），
        禁用 context manager（gotchas-backend）。
        """
        # ── 分支 1：self-no-op ─────────────────────────────────────────────
        if old_uri is None or old_uri == new_uri:
            self.upsert(video)
            return

        # 讀取 old / new 是否存在
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT 1 FROM videos WHERE path = ?", (old_uri,))
            old_exists = cursor.fetchone() is not None
            cursor.execute("SELECT 1 FROM videos WHERE path = ?", (new_uri,))
            new_exists = cursor.fetchone() is not None
        finally:
            conn.close()

        # ── 分支 4：old-not-in-DB ─────────────────────────────────────────
        if not old_exists and not new_exists:
            self.upsert(video)
            return

        # ── 分支 2：正常 UPDATE（old 在 DB、new 不在 DB）────────────────────
        if old_exists and not new_exists:
            old_row = self.get_by_path(old_uri)
            merged_tags = self._union_tags(
                old_row.user_tags if old_row else [],
                video.user_tags,
            )

            # 動態建 SET 子句（鏡射 upsert 的 column list 邏輯）
            video_dict = video.to_dict()
            video_dict.pop('id', None)
            video_dict.pop('created_at', None)
            video_dict.pop('updated_at', None)
            video_dict.pop('path', None)   # path 會另外指定
            video_dict.pop('user_rating', None)  # CD-123-3：只由 set_user_rating() 寫入，排除在動態欄位外

            # cover_path 是否變動決定 auto_focal/focal_attempted_at 保留或重置
            # （Codex PR#105 P2b）。old_row 為 None 屬既有存在檢查後被並行刪除的極端
            # race（見上方 merged_tags 同一 old_row 用法），安全預設視為「封面已變」
            # 一併重置，不留可能對應舊封面的 stale 值。
            cover_unchanged = old_row is not None and video.cover_path == old_row.cover_path

            set_parts = []
            set_values = []
            for col, val in video_dict.items():
                if col == 'user_tags':
                    continue  # handled separately
                elif col == 'crop_mode':
                    if cover_unchanged:
                        continue  # 裁切模式偏好與封面無關，同封面一律保留 DB 既有值（CD-98a-6）
                    if old_row and old_row.crop_mode == 'manual':
                        # 換封面：manual 座標對新內容已失效 → 降回 auto（CD-10/99a-T1b）
                        set_parts.append("crop_mode = ?")
                        set_values.append('auto')
                    continue  # 防 fall-through 到底部通用 append 重複 SET（Codex PR#105 P2c 教訓）
                elif col == 'auto_focal':
                    if cover_unchanged:
                        continue  # 保留 DB 既有值
                    set_parts.append("auto_focal = ?")
                    set_values.append('')
                    continue  # 已排入 reset，勿 fall through 到底部通用 append（重複 SET→SQLite 取最右＝incoming stale 值蓋掉 reset，Codex PR#105 P2c）
                elif col == 'focal_attempted_at':
                    if cover_unchanged:
                        continue  # 保留 DB 既有值
                    set_parts.append("focal_attempted_at = ?")
                    set_values.append(None)
                    continue  # 同上：勿 fall through 重複 append 蓋掉 reset（Codex PR#105 P2c）
                elif col == 'output_dir' and not val:
                    # incoming output_dir 空 → 保留既有值（不寫入），與 upsert() CASE-WHEN 對稱
                    continue
                elif col == 'scrape_attempted_at' and not val:
                    # incoming scrape_attempted_at 為 0 → 保留既有值（不寫入），與 upsert() CASE-WHEN 對稱
                    continue
                set_parts.append(f"{col} = ?")
                set_values.append(val)

            # user_tags（Python-side union，JSON 序列化）
            set_parts.append("user_tags = ?")
            set_values.append(json.dumps(merged_tags, ensure_ascii=False))

            # path + updated_at
            set_parts.append("path = ?")
            set_values.append(new_uri)
            set_parts.append("updated_at = CURRENT_TIMESTAMP")

            sql = f"UPDATE videos SET {', '.join(set_parts)} WHERE path = ?"
            set_values.append(old_uri)

            conn = self._get_connection()
            cursor = conn.cursor()
            try:
                cursor.execute(sql, set_values)
                conn.commit()
                rowcount = cursor.rowcount  # 讀在 close() 之前
            finally:
                conn.close()

            if rowcount == 0:
                # old row 在 existence check 後被並行刪除 → 退化為 upsert
                # upsert 自帶 invalidate，不再額外呼叫（避免 double invalidate）
                self.upsert(video)
                return

            # ranker invalidate（不繼承 upsert，必須顯式呼叫）
            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")
            return

        # ── 分支 3：碰撞 delete-merge（new 已有一筆）──────────────────────────
        old_row = self.get_by_path(old_uri) if old_exists else None
        new_row = self.get_by_path(new_uri)

        # 三方 tag 聯集
        tags_a = old_row.user_tags if old_row else []
        tags_b = new_row.user_tags if new_row else []
        tags_c = video.user_tags
        merged_tags = self._union_tags(self._union_tags(tags_a, tags_b), tags_c)

        # created_at 取較早
        old_ca = old_row.created_at if old_row else None
        new_ca = new_row.created_at if new_row else None
        if old_ca and new_ca:
            earliest_ca = min(str(old_ca), str(new_ca))
        elif old_ca:
            earliest_ca = str(old_ca)
        elif new_ca:
            earliest_ca = str(new_ca)
        else:
            earliest_ca = None

        # user_rating 取較高（CD-123-4：所有權宣告，明確不含 video.user_rating——
        # video 是 ingest 造出的物件，恆為 dataclass 預設 0，納入 max() 不影響結果但會
        # 混淆「這欄只由 mutator 寫」的意圖）
        old_ur = old_row.user_rating if old_row else 0
        new_ur = new_row.user_rating if new_row else 0
        merged_rating = max(old_ur, new_ur)

        # 動態建 INSERT 欄位 / upsert update_clause（鏡射 upsert）
        video_dict = video.to_dict()
        video_dict.pop('id', None)
        video_dict.pop('created_at', None)
        video_dict.pop('updated_at', None)

        columns = list(video_dict.keys())
        values = list(video_dict.values())

        # 強制覆蓋 path + user_tags
        for i, col in enumerate(columns):
            if col == 'path':
                values[i] = new_uri
            elif col == 'user_tags':
                values[i] = json.dumps(merged_tags, ensure_ascii=False)
            elif col == 'user_rating':
                values[i] = merged_rating

        # 顯式帶入 created_at
        if earliest_ca:
            columns.append('created_at')
            values.append(earliest_ca)

        placeholders = ', '.join(['?'] * len(columns))

        update_parts = []
        for col in columns:
            if col == 'path':
                continue
            elif col in _FOCAL_PRESERVE:
                if col == 'crop_mode':
                    # 同封面保留；換封面時 manual 座標已失效 → 降回 auto（CD-10/99a-T1b）
                    update_parts.append(_FOCAL_CROP_MODE_CASE_SQL)
                elif col == 'auto_focal':
                    # cover_path 相同 → 保留；換封面 → 重置為未偵測（Codex PR#105 P2b）
                    update_parts.append(_FOCAL_AUTO_FOCAL_CASE_SQL)
                elif col == 'focal_attempted_at':
                    update_parts.append(_FOCAL_ATTEMPTED_AT_CASE_SQL)
            elif col == 'created_at':
                # 碰撞分支：強制寫入較早的 created_at（DO UPDATE 也要更新）
                update_parts.append("created_at = excluded.created_at")
            elif col == 'user_rating':
                update_parts.append("user_rating = excluded.user_rating")  # CD-123-4 明寫合併
            elif col == 'user_tags':
                update_parts.append(
                    "user_tags = CASE WHEN excluded.user_tags = '[]' "
                    "THEN videos.user_tags ELSE excluded.user_tags END"
                )
            elif col == 'output_dir':
                # output_dir = '' 時視同「不更新」，保留 DB 現有值（與 upsert() 對稱，Codex P2 修正）
                update_parts.append(
                    "output_dir = CASE WHEN excluded.output_dir = '' "
                    "THEN videos.output_dir ELSE excluded.output_dir END"
                )
            elif col == 'scrape_attempted_at':
                # scrape_attempted_at = 0 時視同「不更新」，保留 DB 現有值（與 upsert() 對稱，Codex P2 修正）
                update_parts.append(
                    "scrape_attempted_at = CASE WHEN excluded.scrape_attempted_at = 0 "
                    "THEN videos.scrape_attempted_at ELSE excluded.scrape_attempted_at END"
                )
            else:
                update_parts.append(f"{col} = excluded.{col}")
        update_parts.append("updated_at = CURRENT_TIMESTAMP")
        update_clause = ', '.join(update_parts)

        insert_sql = (
            f"INSERT INTO videos ({', '.join(columns)}) VALUES ({placeholders})\n"
            f"ON CONFLICT(path) DO UPDATE SET {update_clause}"
        )

        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            if old_exists:
                cursor.execute("DELETE FROM videos WHERE path = ?", (old_uri,))
            cursor.execute(insert_sql, values)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        # ranker invalidate
        try:
            from core.similar.ranker_cache import SimilarRankerCache
            SimilarRankerCache.invalidate()
        except Exception:
            logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

    def repath_path_only(self, old_uri: str, new_uri: str) -> bool:
        """scan-fail 保卡專用：只更新 path，不觸碰其他欄位。

        Contract:
        - old_uri 空或 old_uri == new_uri → return False（no-op）
        - new_uri 已有 row → 不 UPDATE（避免 UNIQUE 碰撞）→ return False
        - 否則 UPDATE path + updated_at WHERE path=old_uri；commit；
          invalidate ranker cache（non-fatal）；rowcount > 0 → True else False
        """
        if not old_uri or old_uri == new_uri:
            return False

        # 碰撞預檢：new_uri 已有 row → 放棄（讓 prune 自癒）
        if self.get_by_path(new_uri) is not None:
            return False

        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET path = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (new_uri, old_uri),
            )
            conn.commit()
            rowcount = cursor.rowcount  # 讀在 close() 之前
        finally:
            conn.close()

        try:
            from core.similar.ranker_cache import SimilarRankerCache
            SimilarRankerCache.invalidate()
        except Exception:
            logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

        return rowcount > 0

    def upsert_batch(self, videos: List[Video]) -> tuple:
        """批次新增或更新

        Returns:
            Tuple[int, int]: (inserted, updated)
        """
        if not videos:
            return (0, 0)

        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            # 先取得現有 path 列表
            paths = [v.path for v in videos]
            placeholders = ', '.join(['?'] * len(paths))
            cursor.execute(f"SELECT path FROM videos WHERE path IN ({placeholders})", paths)
            existing_paths = {row[0] for row in cursor.fetchall()}

            inserted = 0
            updated = 0

            for video in videos:
                video_dict = video.to_dict()
                video_dict.pop('id', None)
                video_dict.pop('created_at', None)
                video_dict.pop('updated_at', None)
                video_dict.pop('user_rating', None)  # CD-123-3：只由 set_user_rating() 寫入，排除在動態欄位外

                columns = list(video_dict.keys())
                placeholders_sql = ', '.join(['?'] * len(columns))
                update_parts = []
                for col in columns:
                    if col == 'path':
                        continue
                    elif col in _FOCAL_PRESERVE:
                        if col == 'crop_mode':
                            # 同封面保留；換封面時 manual 座標已失效 → 降回 auto（CD-10/99a-T1b）
                            update_parts.append(_FOCAL_CROP_MODE_CASE_SQL)
                        elif col == 'auto_focal':
                            # cover_path 相同 → 保留；換封面 → 重置為未偵測（Codex PR#105 P2b）
                            update_parts.append(_FOCAL_AUTO_FOCAL_CASE_SQL)
                        elif col == 'focal_attempted_at':
                            update_parts.append(_FOCAL_ATTEMPTED_AT_CASE_SQL)
                    elif col == 'user_tags':
                        # user_tags = '[]' 時視同「不更新」，保留 DB 現有值
                        update_parts.append(
                            "user_tags = CASE WHEN excluded.user_tags = '[]' THEN videos.user_tags ELSE excluded.user_tags END"
                        )
                    elif col == 'output_dir':
                        # output_dir = '' 時視同「不更新」，保留 DB 現有值（TASK-89a-T1，須與 upsert() 對稱）
                        update_parts.append(
                            "output_dir = CASE WHEN excluded.output_dir = '' THEN videos.output_dir ELSE excluded.output_dir END"
                        )
                    elif col == 'scrape_attempted_at':
                        # scrape_attempted_at = 0 時視同「不更新」，保留 DB 現有值（P2 修正，須與 upsert() 對稱）
                        update_parts.append(
                            "scrape_attempted_at = CASE WHEN excluded.scrape_attempted_at = 0 THEN videos.scrape_attempted_at ELSE excluded.scrape_attempted_at END"
                        )
                    else:
                        update_parts.append(f"{col} = excluded.{col}")
                update_clause = ', '.join(update_parts)

                sql = f"""
                    INSERT INTO videos ({', '.join(columns)})
                    VALUES ({placeholders_sql})
                    ON CONFLICT(path) DO UPDATE SET
                        {update_clause},
                        updated_at = CURRENT_TIMESTAMP
                """

                cursor.execute(sql, list(video_dict.values()))

                if video.path in existing_paths:
                    updated += 1
                else:
                    inserted += 1

            conn.commit()

            # invalidate ranker cache（寫成功才 invalidate；commit 失敗跳過）
            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            return (inserted, updated)
        finally:
            conn.close()

    def get_by_path(self, path: str) -> Optional[Video]:
        """根據 path 查詢"""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("SELECT * FROM videos WHERE path = ?", (path,))
            row = cursor.fetchone()
            if row:
                return Video.from_row(row, self._get_columns())
            return None
        finally:
            conn.close()

    def get_focal_crop_map(self, paths: List[str]) -> dict:
        """批次讀 {path: (auto_focal, crop_mode)}（Codex PR#105 P2 修復用，避免 N+1）。

        用途：similar-covers 端點的 SimilarRankerCache 回傳快取 Video 物件，其
        auto_focal/crop_mode 可能因 update_auto_focal()/update_manual_focal()/
        reset_focal_to_auto() 寫入而 stale（這些 mutator 刻意不 invalidate 整個
        ranker cache——焦點/裁切模式是純顯示欄位、不影響排序特徵，若比照
        upsert/delete invalidate 代價不對稱）。
        呼叫端可用此 map 對 ranker 結果做 fresh 覆蓋，讓 ranker 快取仍可命中。

        單條 `SELECT path, auto_focal, crop_mode FROM videos WHERE path IN (...)`，超過
        SQLite 變數上限時分批。空 paths 直接回 {}（不查詢）。鏡射 get_empty_focal_candidates 連線 pattern。

        Args:
            paths: 影片 path（DB key，file:/// URI 格式）列表

        Returns:
            dict[str, tuple[str, str]]: {path: (auto_focal, crop_mode)}；未在 DB 的 path
            不會出現在結果中。
        """
        if not paths:
            return {}

        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            result: dict = {}
            chunk_size = 900  # 保守低於 SQLite 999 變數上限
            for i in range(0, len(paths), chunk_size):
                chunk = paths[i:i + chunk_size]
                placeholders = ', '.join(['?'] * len(chunk))
                cursor.execute(
                    f"SELECT path, auto_focal, crop_mode FROM videos WHERE path IN ({placeholders})",
                    chunk,
                )
                for row in cursor.fetchall():
                    result[row[0]] = (row[1], row[2])
            return result
        finally:
            conn.close()

    def get_empty_focal_candidates(self, paths: List[str]) -> List[Tuple[str, Optional[str], str, str]]:
        """批次讀「本次掃描 in-scope 但 auto_focal 仍空、且從未偵測過」的候選列
        （Codex PR#105 P2 修復；no-face re-enqueue 修復同號 P2）。

        舊版掃描 focal trigger 只迴圈 videos_to_upsert（= needs_scan，新檔/mtime 或
        NFO 變動的檔），既有、未變動、auto_focal='' 的列永遠不會被送偵測——「重掃
        一次自動補焦既有庫」實際上是假的（見 CHANGELOG 0.12.0 已知限制承諾）。改
        由呼叫端傳入本次掃描 in-scope 的完整 DB-key URI 集合（與 upsert 同一套
        to_file_uri(path, path_mappings) 推導，不在此另建 URI）查詢，一次補齊。

        偵測到「無臉」時 auto_focal 也存 format_focal(None) == ''，與「從未偵測過」
        無法用 auto_focal 單一欄位區分——若只篩 auto_focal 空，無臉封面會被每次重掃
        無限重排、worker 白忙。因此額外要求 focal_attempted_at IS NULL（update_auto_focal
        蓋章過的列一律排除，不論找到臉或無臉）。

        單條 `SELECT path, number, maker, cover_path FROM videos WHERE path IN (...)
        AND (auto_focal IS NULL OR auto_focal = '') AND focal_attempted_at IS NULL`，
        超過 SQLite 變數上限時分批。空 paths 直接回 []（不查詢）。gate
        （requires_face_detection）仍在 Python 側逐列判（番號/廠牌邏輯不搬 SQL），
        此處只做欄位篩選。鏡射 get_focal_crop_map 連線 pattern。

        Args:
            paths: 本次掃描 in-scope 的 path（DB key，file:/// URI 格式）列表。

        Returns:
            list[tuple[str, str|None, str, str]]: [(path, number, maker, cover_path), ...]；
            未在 DB 的 path、auto_focal 非空的 path、或已偵測過（focal_attempted_at 非
            NULL，含無臉結果）的 path 都不會出現在結果中。
        """
        if not paths:
            return []

        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            result: List[Tuple[str, Optional[str], str, str]] = []
            chunk_size = 900  # 保守低於 SQLite 999 變數上限
            for i in range(0, len(paths), chunk_size):
                chunk = paths[i:i + chunk_size]
                placeholders = ', '.join(['?'] * len(chunk))
                cursor.execute(
                    f"""SELECT path, number, maker, cover_path FROM videos
                        WHERE path IN ({placeholders})
                        AND (auto_focal IS NULL OR auto_focal = '')
                        AND focal_attempted_at IS NULL""",
                    chunk,
                )
                result.extend(cursor.fetchall())
            return result
        finally:
            conn.close()

    def list_focal_recompute_rows(
        self,
    ) -> List[Tuple[str, Optional[str], str, str, str, bool]]:
        """全庫重算候選列（187a-T4a）：非 manual 且有封面。

        回 ``(path, number, maker, cover_path, focal_model, has_result)``；
        ``has_result``＝``auto_focal != '' OR focal_attempted_at IS NOT NULL``
        （SQL 算）。gate（``requires_face_detection``）由呼叫端以 DB 內
        canonical number/maker 過濾（BE-SCRAPER-03）。``ORDER BY path`` 讓
        工作／測試順序確定。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT path, number, maker, cover_path, focal_model, "
                "(auto_focal != '' OR focal_attempted_at IS NOT NULL) AS has_result "
                "FROM videos "
                "WHERE crop_mode != 'manual' AND cover_path != '' "
                "ORDER BY path"
            )
            return [
                (p, n, m or "", c or "", fm or "local-pigo", bool(hr))
                for p, n, m, c, fm, hr in cursor.fetchall()
            ]
        finally:
            conn.close()

    def clear_auto_focal_for_paths(self, paths: List[str]) -> int:
        """「刪除並重新對焦」清除：auto_focal／focal_attempted_at／focal_model。

        單條 UPDATE、分批；SQL 層帶 ``crop_mode != 'manual'``（I-G）。回更新列數。
        """
        if not paths:
            return 0
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            total = 0
            chunk_size = 900
            for i in range(0, len(paths), chunk_size):
                chunk = paths[i : i + chunk_size]
                placeholders = ", ".join(["?"] * len(chunk))
                where = f"WHERE path IN ({placeholders}) AND crop_mode != 'manual'"
                cursor.execute(
                    "UPDATE videos SET auto_focal = '', focal_attempted_at = NULL, "
                    "focal_model = 'local-pigo', updated_at = CURRENT_TIMESTAMP "
                    + where,
                    chunk,
                )
                total += cursor.rowcount
            conn.commit()
            return total
        finally:
            conn.close()

    def get_all(self) -> List[Video]:
        """取得所有影片"""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("SELECT * FROM videos ORDER BY id")
            rows = cursor.fetchall()
            return [Video.from_row(row, self._get_columns()) for row in rows]
        finally:
            conn.close()

    def get_library_title_rows(self) -> List[Video]:
        """輕量取列：片商／版本代表列判斷所需的欄位（CD-198b-14），不 SELECT *。

        tags 以 json.loads 解成 list（壞值／NULL／非 list → []）；mtime／nfo_mtime
        原值帶入（NULL 也行，下游全用 `or 0`；number 可為 NULL，見 BE-DATA-18）。
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            extra_sql = ", ".join(_MEDIA_PROBE_EXTRA_COLS)
            cursor.execute(
                "SELECT path, number, maker, release_date, tags, mtime, nfo_mtime, "
                f"duration, size_bytes, {extra_sql} FROM videos ORDER BY id"
            )
            rows = []
            for row in cursor.fetchall():
                path, number, maker, release_date, tags_raw, mtime, nfo_mtime, duration, size_bytes = row[:9]
                extra = row[9:]
                try:
                    tags = json.loads(tags_raw) if tags_raw else []
                except (TypeError, json.JSONDecodeError):
                    tags = []
                if not isinstance(tags, list):
                    tags = []
                video = Video(
                    path=path, number=number, maker=maker, release_date=release_date,
                    tags=tags, mtime=mtime if mtime is not None else 0.0,
                    nfo_mtime=nfo_mtime if nfo_mtime is not None else 0.0,
                    duration=duration,
                    size_bytes=size_bytes if size_bytes is not None else 0,
                )
                probe_raw = {
                    "path": path,
                    "mtime": mtime,
                    "size_bytes": size_bytes,
                    **dict(zip(_MEDIA_PROBE_EXTRA_COLS, extra, strict=True)),
                }
                rows.append(_attach_probe_raw(video, probe_raw))
            return rows
        finally:
            conn.close()

    def get_mtime_index(self) -> dict:
        """取得 {path: (mtime, nfo_mtime, sample_count, size_bytes)} 索引，用於增量比對。

        sample_count（TASK-118b-T9）：合法 JSON list → 實際張數。空字串／NULL／
        損毀 JSON／非 list 的合法 JSON 這四種壞值一律回傳哨兵值
        `_SAMPLE_COUNT_UNKNOWN`（-1），代表「筆數未知」——不是悄悄當成 0（Opus
        裁決④：壞資料要 fail-safe 成「需要重掃」，不得讓單筆壞資料中止整個
        SELECT／整次掃描）。真實檔案系統算出來的張數恆為 >= 0，-1 必定與任何
        真實張數不相等，呼叫端的比對式因此自然觸發重掃，不需要額外的例外分支。

        size_bytes（TASK-198a-T2b）：尾端追加；可能為 NULL（舊列尚未寫回真實大小）。
        呼叫端以 `db_entry[3] != file_info['size']` 比對——NULL ≠ 真實大小為真，
        第一次掃描會重掃一次並寫回（CD-198a-5 接受的副作用）。既有 `[0]`–`[2]`
        索引語意不變。
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute(
                "SELECT path, mtime, nfo_mtime, sample_images, size_bytes FROM videos"
            )
            rows = cursor.fetchall()
            result = {}
            for path, mtime, nfo_mtime, sample_images_raw, size_bytes in rows:
                sample_count = _SAMPLE_COUNT_UNKNOWN
                if sample_images_raw:
                    try:
                        parsed = json.loads(sample_images_raw)
                        if isinstance(parsed, list):
                            sample_count = len(parsed)
                    except (json.JSONDecodeError, TypeError):
                        pass
                result[path] = (mtime, nfo_mtime, sample_count, size_bytes)
            return result
        finally:
            conn.close()

    def get_attempted_index(self) -> dict:
        """取得 {path: scrape_attempted_at} 索引，供 T3 `_should_skip` 冷啟動判斷用（TASK-89b-T1）。

        Additive read-only method。回傳的是 {path: int}——**不是** get_mtime_index() 的
        形狀（那支自 TASK-118b-T9 起回 3-tuple，含劇照張數）。SELECT 不加 WHERE，
        含 scrape_attempted_at == 0 的 row（不過濾）——呼叫端用 `.get(path, 0) > 0`
        統一判斷「從未試過」（key 不存在或值為 0 皆視為未試過）。
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("SELECT path, scrape_attempted_at FROM videos")
            rows = cursor.fetchall()
            return {row[0]: row[1] for row in rows}
        finally:
            conn.close()

    def list_paths_and_output_dirs(self) -> List[Tuple[str, str]]:
        """Read only fields required by folder removal."""
        conn = self._get_connection()
        try:
            return conn.execute("SELECT path, output_dir FROM videos ORDER BY id").fetchall()
        finally:
            conn.close()

    def delete_by_paths(self, paths: List[str]) -> int:
        """批次刪除

        Returns:
            int: 刪除數量
        """
        if not paths:
            return 0

        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            deleted_count = 0
            for offset in range(0, len(paths), 500):
                batch = paths[offset:offset + 500]
                placeholders = ', '.join(['?'] * len(batch))
                # db-ns-ok: paths are parameterized canonical video keys.
                cursor.execute(f"DELETE FROM videos WHERE path IN ({placeholders})", batch)
                deleted_count += cursor.rowcount
            conn.commit()

            # invalidate ranker cache（寫成功才 invalidate；commit 失敗跳過）
            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            return deleted_count
        finally:
            conn.close()

    def get_distinct_makers(self) -> List[str]:
        """片庫中出現過的片商名（distinct；濾掉 NULL／空字串）"""
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT DISTINCT maker FROM videos WHERE maker IS NOT NULL AND maker != ''")
            return [row[0] for row in cursor.fetchall()]
        finally:
            conn.close()

    def count(self) -> int:
        """取得總數"""
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("SELECT COUNT(*) FROM videos")
            row = cursor.fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def clear_all(self) -> int:
        """清除所有影片快取

        Returns:
            int: 刪除數量
        """
        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            cursor.execute("SELECT COUNT(*) FROM videos")
            count = cursor.fetchone()[0]
            cursor.execute("DELETE FROM videos")
            conn.commit()

            # invalidate ranker cache（寫成功才 invalidate；commit 失敗跳過）
            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            return count
        finally:
            conn.close()

    def get_by_id(self, video_id: int) -> Optional[Video]:
        """根據整數 id 查詢單筆影片（供 T6 主端點使用）。

        Returns:
            Video 若找到，None 若 id 不存在
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT * FROM videos WHERE id = ?", (video_id,))
            row = cursor.fetchone()
            if row:
                return Video.from_row(row, self._get_columns())
            return None
        finally:
            conn.close()

    def get_by_number(self, number: str) -> Optional[Video]:
        """根據番號查詢單筆影片，大小寫不敏感（供 by-number 端點使用）。

        Returns:
            Video 若找到，None 若番號不存在
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT * FROM videos WHERE UPPER(number) = UPPER(?) LIMIT 1",
                (number,)
            )
            row = cursor.fetchone()
            if row:
                return Video.from_row(row, self._get_columns())
            return None
        finally:
            conn.close()

    def get_by_numbers(self, numbers: List[str]) -> dict:
        """根據番號批次查詢（大小寫不敏感）

        Args:
            numbers: 番號列表 (e.g., ["SONE-205", "ABW-001"])

        Returns:
            dict: {番號: [Video, ...]} - 同番號可能有多個檔案
                  番號 key 使用原始輸入的大小寫形式
        """
        if not numbers:
            return {}

        conn = self._get_connection()
        cursor = conn.cursor()

        try:
            # 建立大寫番號 → 原始輸入的映射
            upper_to_original = {n.upper(): n for n in numbers}
            upper_numbers = list(upper_to_original.keys())

            # 使用 UPPER() 進行大小寫不敏感比對
            placeholders = ', '.join(['?'] * len(upper_numbers))
            cursor.execute(
                f"SELECT * FROM videos WHERE UPPER(number) IN ({placeholders})",
                upper_numbers
            )
            rows = cursor.fetchall()

            # 建立結果字典（使用原始輸入的 key）
            result = {}
            for row in rows:
                video = Video.from_row(row, self._get_columns())
                if video.number:
                    # 找到原始輸入的 key
                    original_key = upper_to_original.get(video.number.upper())
                    if original_key:
                        if original_key not in result:
                            result[original_key] = []
                        result[original_key].append(video)

            return result
        finally:
            conn.close()

    def count_by_actress(self, actress_name: str) -> int:
        """查詢某女優名字的片數

        Uses json_each to expand the actresses JSON array and match exactly,
        replacing the previous 4-LIKE-OR pattern to prevent prefix/suffix false matches.

        Args:
            actress_name: 女優名稱

        Returns:
            int: 包含該女優的影片數量
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                """SELECT COUNT(DISTINCT videos.rowid) FROM videos, json_each(videos.actresses)
                   WHERE json_valid(videos.actresses) AND json_each.value = ?""",
                (actress_name,)
            )
            row = cursor.fetchone()
            return row[0] if row else 0
        except sqlite3.OperationalError:
            logger.exception(
                "count_by_actress json_each failed for %r (returning 0)",
                actress_name
            )
            return 0
        finally:
            conn.close()

    def get_videos_by_actress(self, actress_name: str) -> List['Video']:
        """取得包含某女優的所有影片

        Uses json_each to expand the actresses JSON array and match exactly,
        replacing the previous 4-LIKE-OR pattern to prevent prefix/suffix false matches.

        Args:
            actress_name: 女優名稱

        Returns:
            List[Video]: 包含該女優的影片列表
        """
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                """SELECT DISTINCT videos.* FROM videos, json_each(videos.actresses)
                   WHERE json_valid(videos.actresses) AND json_each.value = ?
                   ORDER BY videos.id""",
                (actress_name,)
            )
            rows = cursor.fetchall()
            return [Video.from_row(row, self._get_columns()) for row in rows]
        except sqlite3.OperationalError:
            logger.exception(
                "get_videos_by_actress json_each failed for %r (returning [])",
                actress_name
            )
            return []
        finally:
            conn.close()

    def get_videos_by_actress_names(self, names: list) -> List['Video']:
        """多名 OR 查詢（用於 alias 展開後的本地封面候選）

        Uses json_each with IN (placeholders) and SELECT DISTINCT to match any of the
        given names exactly, replacing the previous per-name UNION-of-LIKE pattern.
        DISTINCT prevents duplicate rows when a video's actresses list contains
        multiple names from the query set.

        Args:
            names: 女優名稱 list（alias 展開後的所有名稱）

        Returns:
            List[Video]: 包含任一名稱的影片列表（去重）
        """
        if not names:
            return []

        placeholders = ",".join("?" * len(names))
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                f"""SELECT DISTINCT videos.* FROM videos, json_each(videos.actresses)
                   WHERE json_valid(videos.actresses) AND json_each.value IN ({placeholders})
                   ORDER BY videos.id""",
                tuple(names)
            )
            rows = cursor.fetchall()
            return [Video.from_row(row, self._get_columns()) for row in rows]
        except sqlite3.OperationalError:
            logger.exception(
                "get_videos_by_actress_names json_each failed for %d names (returning [])",
                len(names)
            )
            return []
        finally:
            conn.close()

    def update_user_tags(self, path: str, user_tags: List[str], *, ai_tagged: bool = False) -> bool:
        """安全更新 user_tags 欄位（不碰其他欄位）

        user_tags 是相似排序語料欄位（188a）

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            user_tags: 新的 user_tags 列表
            ai_tagged: True 時同一條 UPDATE 記「AI 跑過」（ai_tagged_at = CURRENT_TIMESTAMP）

        Returns:
            bool: 是否成功更新
        """
        if ai_tagged:
            sql = "UPDATE videos SET user_tags = ?, ai_tagged_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE path = ?"
        else:
            sql = "UPDATE videos SET user_tags = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?"
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                sql,
                (json.dumps(user_tags, ensure_ascii=False), path)
            )
            conn.commit()
            updated = cursor.rowcount > 0
            if updated:
                try:
                    from core.similar.ranker_cache import SimilarRankerCache
                    SimilarRankerCache.invalidate()  # 188a：user_tags 是相似排序語料欄位
                except Exception:
                    logger.exception("SimilarRankerCache invalidate failed (non-fatal)")
            return updated
        finally:
            conn.close()

    def get_ai_tagged_at(self, path: str) -> Optional[str]:
        """讀取 ai_tagged_at（188b-T1；NULL＝從未 AI 標過，非 NULL＝跑過）"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT ai_tagged_at FROM videos WHERE path = ?", (path,))
            row = cursor.fetchone()
            if row is None:
                return None
            return row[0]
        finally:
            conn.close()

    def mark_ai_tagged(self, path: str) -> bool:
        """記「AI 跑過」：只設 ai_tagged_at，不碰 user_tags／updated_at；已有時間戳不覆寫"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET ai_tagged_at = CURRENT_TIMESTAMP WHERE path = ? AND ai_tagged_at IS NULL",
                (path,),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def count_ai_tag_progress(self, scope_uris: Optional[set] = None) -> Tuple[int, int]:
        """(total, pending)：total＝有封面的片數；pending＝其中 ai_tagged_at 為 NULL 的片數（188c-T1）"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT path, ai_tagged_at IS NULL "
                "FROM videos WHERE cover_path <> ''"
            )
            rows = cursor.fetchall()
            if scope_uris is not None:
                from core.path_utils import is_path_under_dir
                rows = [r for r in rows if any(is_path_under_dir(r[0], u) for u in scope_uris)]
            total = len(rows)
            pending = sum(1 for r in rows if r[1])
            return (total, pending)
        finally:
            conn.close()

    def list_ai_pending_paths(self, scope_uris: Optional[set] = None) -> List[str]:
        """待 AI 標籤的片 path（有封面且從未跑過），依 id 順序；條件與 count_ai_tag_progress 的 pending 同一個"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT path FROM videos "
                "WHERE cover_path <> '' AND ai_tagged_at IS NULL "
                "ORDER BY id"
            )
            paths = [r[0] for r in cursor.fetchall()]
            if scope_uris is not None:
                from core.path_utils import is_path_under_dir
                paths = [p for p in paths if any(is_path_under_dir(p, u) for u in scope_uris)]
            return paths
        finally:
            conn.close()

    def reset_all_ai_tagged(self, scope_uris: Optional[set] = None) -> int:
        """全部重建用：只清「跑過」記號，不動使用者標籤與 updated_at；回被清掉的列數"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            if scope_uris is None:
                cursor.execute("UPDATE videos SET ai_tagged_at = NULL WHERE ai_tagged_at IS NOT NULL")
                conn.commit()
                return cursor.rowcount
            cursor.execute(
                "SELECT path FROM videos WHERE ai_tagged_at IS NOT NULL AND cover_path <> ''")
            in_scope = [r[0] for r in cursor]
            from core.path_utils import is_path_under_dir
            paths = [p for p in in_scope if any(is_path_under_dir(p, u) for u in scope_uris)]
            for p in paths:
                cursor.execute("UPDATE videos SET ai_tagged_at = NULL WHERE path = ?", (p,))
            conn.commit()
            return len(paths)
        finally:
            conn.close()

    def update_titles(self, path: str, title: str, original_title: str, nfo_mtime: float) -> bool:
        """安全更新 title / original_title / nfo_mtime（不碰其他欄位，鏡射 update_user_tags）。

        original_title 原樣寫入，空字串就寫空字串（復原＝改回空原文）；三態判斷是呼叫端的事。
        不做相似排序快取失效——標題不是相似排序語料欄位。

        Returns:
            bool: path 是否命中（rowcount > 0）。path 不存在時回 False，不拋例外。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET title = ?, original_title = ?, nfo_mtime = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (title, original_title, nfo_mtime, path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_nfo_fields(self, path: str, fields: dict, nfo_mtime: float) -> bool:
        """窄更新 NFO 回寫欄位（只寫傳入的欄位，不碰其他欄位，鏡射 update_titles）。

        白名單外名字或空 dict → ValueError（開連線前拋，DB 不動）。
        命中才 SimilarRankerCache.invalidate()（排序語料欄位）。

        Returns:
            bool: path 是否命中（rowcount > 0）。path 不存在時回 False，不拋例外。
        """
        if not fields or any(col not in _NFO_EDITABLE_FIELDS for col in fields):
            raise ValueError(f"update_nfo_fields: unsupported fields: {sorted(fields)}")
        assignments = ", ".join(f"{col} = ?" for col in fields)
        values = [_nfo_field_value(col, fields[col]) for col in fields]
        values.extend([nfo_mtime, path])
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                f"UPDATE videos SET {assignments}, nfo_mtime = ?, "
                "updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                values,
            )
            conn.commit()
            updated = cursor.rowcount > 0
            if updated:
                try:
                    from core.similar.ranker_cache import SimilarRankerCache
                    SimilarRankerCache.invalidate()  # 200c-T3：新方法自帶失效（B13）
                except Exception:
                    logger.exception("SimilarRankerCache invalidate failed (non-fatal)")
            return updated
        finally:
            conn.close()

    def get_plot_unknown_rows(self) -> List[Video]:
        """回填候選：has_plot IS NULL 且 nfo_mtime > 0（CD-187b-3）。

        回輕量 Video（只填 path / output_dir / nfo_mtime），供 locate_video_nfo 使用。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT path, output_dir, nfo_mtime FROM videos "
                "WHERE has_plot IS NULL AND nfo_mtime > 0"
            )
            return [
                Video(path=row[0], output_dir=row[1] or "", nfo_mtime=row[2] or 0.0)
                for row in cursor.fetchall()
            ]
        finally:
            conn.close()

    def set_has_plot_bulk(self, pairs: List[Tuple[str, bool]]) -> int:
        """批次寫入已確認的 has_plot（只 SET has_plot，不碰 updated_at／其他欄）。

        # ranker-invalidate-ok: has_plot 非相似排序語料欄位，同 _sync_nfo_mtime
        空 pairs 直接回 0，不開連線。單一交易 executemany ＋ 一次 commit。
        """
        if not pairs:
            return 0
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.executemany(
                "UPDATE videos SET has_plot = ? WHERE path = ?",
                [(1 if flag else 0, path) for path, flag in pairs],
            )
            conn.commit()
            return cursor.rowcount if cursor.rowcount is not None and cursor.rowcount >= 0 else len(pairs)
        finally:
            conn.close()

    def set_cover_signature(self, path: str, mtime_ns: int, size: int) -> bool:
        """記一列封面簽章（只 SET 兩欄，不碰 updated_at／其他欄；CD-200b-4）。

        # ranker-invalidate-ok: cover_* 非相似排序語料欄位
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET cover_mtime_ns = ?, cover_size = ? WHERE path = ?",
                (mtime_ns, size, path),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def set_cover_signatures(self, rows) -> int:
        """批次記封面簽章（只 SET 兩欄；空序列回 0 不開連線；單一交易）。

        # ranker-invalidate-ok: cover_* 非相似排序語料欄位
        """
        rows = list(rows)
        if not rows:
            return 0
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.executemany(
                "UPDATE videos SET cover_mtime_ns = ?, cover_size = ? WHERE path = ?",
                [(mtime_ns, size, path) for path, mtime_ns, size in rows],
            )
            conn.commit()
            return cursor.rowcount if cursor.rowcount is not None and cursor.rowcount >= 0 else len(rows)
        finally:
            conn.close()

    def get_cover_sig(self, path: str):
        """讀一列封面簽章；任一欄 NULL／無列 → None。"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT cover_mtime_ns, cover_size FROM videos WHERE path = ?", (path,)
            )
            row = cursor.fetchone()
            if row is None or row[0] is None or row[1] is None:
                return None
            return (row[0], row[1])
        finally:
            conn.close()

    def get_cover_sig_map(self) -> dict:
        """已記過的列 → {path: (mtime_ns, size)}；任一欄 NULL 不收。"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT path, cover_mtime_ns, cover_size FROM videos "
                "WHERE cover_mtime_ns IS NOT NULL AND cover_size IS NOT NULL"
            )
            return {row[0]: (row[1], row[2]) for row in cursor.fetchall()}
        finally:
            conn.close()

    def update_plot_flag(self, path: str, has_plot: bool, nfo_mtime: float) -> bool:
        """同一條 UPDATE 寫 has_plot 與 nfo_mtime（不碰 updated_at；CD-187b-6.5）。

        # ranker-invalidate-ok: has_plot／nfo_mtime 非相似排序語料欄位，同 _sync_nfo_mtime
        Returns:
            bool: path 是否命中。不存在時回 False。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET has_plot = ?, nfo_mtime = ? WHERE path = ?",
                (1 if has_plot else 0, nfo_mtime, path),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def set_user_rating(self, path: str, value: int) -> bool:
        """安全更新 user_rating 欄位（不碰其他欄位，鏡射 update_user_tags）。

        值域（201-T1 等級制）：0 未精選／1 銅／2 銀／3 金；此處不驗值域，原值寫入。

        不呼叫 SimilarRankerCache.invalidate()——精選不是排序特徵欄位（spec-123 §4.8）。

        Returns:
            bool: path 是否命中（rowcount > 0）。path 不存在時回 False，不拋例外。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET user_rating = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (value, path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def set_user_rating_bulk(self, paths: list[str], value: int) -> dict[str, bool]:
        """批次版，逐路徑回報命中與否（供 T2 §4.12 逐路徑回報）。

        值域（201-T1 等級制）：0 未精選／1 銅／2 銀／3 金；此處不驗值域，原值寫入。

        空 paths → 直接回 {}，不查詢。單一連線、逐路徑 execute、最後一次 commit。
        不呼叫 SimilarRankerCache.invalidate()（同 set_user_rating）。
        """
        if not paths:
            return {}
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            results: dict[str, bool] = {}
            for path in paths:
                cursor.execute(
                    "UPDATE videos SET user_rating = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                    (value, path)
                )
                results[path] = cursor.rowcount > 0
            conn.commit()
            return results
        finally:
            conn.close()

    def update_tags_if_changed(self, path: str, tags: List[str]) -> bool:
        """只在值真的不同時才更新 tags 欄位（不碰其他欄位）。

        `tags` 是相似排序 IDF 的語料（見 tests/unit/test_similar_invalidate_completeness.py
        的 AST 守衛），寫入成功才 invalidate SimilarRankerCache；值沒變則直接
        return False，不執行 UPDATE、不 invalidate（TASK-121a-T4 / CD-9 延伸要求，
        避免補完/重刮批次跑一輪就對每支片都無謂寫一次 DB 並清掉 ranker cache）。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            tags: 新的 tags 列表

        Returns:
            bool: 是否真的寫入（值不同且該 path 存在對應 row）
        """
        conn = self._get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT tags FROM videos WHERE path = ?", (path,))
            row = cursor.fetchone()
            if row is None:
                return False

            try:
                existing_tags = json.loads(row[0]) if row[0] else []
            except (json.JSONDecodeError, TypeError):
                existing_tags = []

            if existing_tags == tags:
                return False

            cursor.execute(
                "UPDATE videos SET tags = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (json.dumps(tags, ensure_ascii=False), path)
            )
            conn.commit()

            try:
                from core.similar.ranker_cache import SimilarRankerCache
                SimilarRankerCache.invalidate()
            except Exception:
                logger.exception("SimilarRankerCache invalidate failed (non-fatal)")

            return cursor.rowcount > 0
        finally:
            conn.close()

    def set_output_dir_if_empty(self, path: str, output_dir: str) -> bool:
        """安全設定 output_dir 欄位，僅在既有值為空時寫入（P2-B parity closeout）。

        鏡射 update_scrape_attempted_at() 的單欄安全更新範本。用途：samples_only
        補劇照這類「不建構完整 Video row」的呼叫路徑，仍需要讓一個尚未被完整 ingest
        過的 row 記到 output_dir（供後續完整 ingest 依賴），但絕不能覆蓋掉已經存在
        的真實 output_dir（idempotent — 重跑 samples-only 不可清掉既有值）。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            output_dir: 新的 output_dir 值（file:/// URI 格式）

        Returns:
            bool: 是否成功寫入（path 不存在，或既有 output_dir 已非空 → False，
                  不拋例外、不新建 row）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET output_dir = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE path = ? AND (output_dir IS NULL OR output_dir = '')",
                (output_dir, path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_scrape_attempted_at(self, path: str, ts: float) -> bool:
        """安全更新 scrape_attempted_at 欄位（不碰其他欄位）（TASK-89b-T1）。

        鏡射 update_user_tags() 的單欄安全更新範本。ts 由呼叫端（T2 producer/enricher）
        傳入 time.time()，本方法不自行取時間（保持純寫入語意，供單元測試可控時間值）。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            ts: 新的 scrape_attempted_at 值（Unix float 時間戳）

        Returns:
            bool: 是否成功更新（path 不存在 → False，不拋例外、不新建 row）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET scrape_attempted_at = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (ts, path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_auto_focal(
        self, path: str, focal: str, expected_cover_path: str, model: str = 'local-pigo',
    ) -> bool:
        """安全更新 auto_focal 欄位（不碰其他欄位，CD-98a-6 mutator，鏡射 update_user_tags）。

        同時蓋章 focal_attempted_at = CURRENT_TIMESTAMP，並寫入 focal_model（單條 UPDATE
        原子寫，Codex PR#105 P2 + 187a-T2）：背景 worker 與 force-detect endpoint 都經
        此方法 commit 偵測結果——不論找到臉（focal='x,y'）或無臉（focal=''），都代表
        「偵測跑過了」，須排除於後續 get_empty_focal_candidates 的重掃 backfill 之外，
        否則無臉封面每次重掃都被當「沒偵測過」無限重排。

        `AND crop_mode != 'manual'`（CD-9/99a-T1b）：本方法現為 update_auto_focal
        唯一 production caller（core/focal_trigger.py 的 worker commit lambda）——
        擋掉 in-flight stale worker（開跑後使用者才手存 manual）commit 時偷換剛存的
        手動座標。manual row 被擋下時 rowcount 為 0，focal_attempted_at 不蓋章，但
        安全：manual row 的 auto_focal 恆非空字串，天然被 get_empty_focal_candidates
        的 `auto_focal = ''` 篩選排除，不會被誤重排。

        `AND cover_path = ?`（99b-T2 CD-99b-3/4/5/9，換封面 compare-and-store）：
        row 若在 in-flight worker 分析當下之後又被換了封面（scanner upsert / 重刮 /
        repath 落既有 row），舊 job commit 時 `expected_cover_path` 對不上目前
        `cover_path` → rowcount 0，不寫入 stale 焦點、不蓋 focal_attempted_at 章。
        `expected_cover_path` 為必填、不可傳 `None`——`cover_path=''` 是真實存在的
        合法值（封面下載失敗時 `_db_upsert` 會寫 `''`），必須由呼叫端顯式帶入「被
        分析的那張封面」的 DB-key URI，不可省略。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            focal: 新的 auto_focal 值（背景 focal 演算法算出的座標字串，如 '0.5,0.4'，
                無臉時為 format_focal(None) == ''）
            expected_cover_path: 被分析的那張封面的 DB-key `cover_path`（file:/// URI
                或空字串）。必須與呼叫端分析封面時使用的值同源（CD-99b-4），不可用
                反解後的 FS path。
            model: 焦點來源模型標籤（187a-T2）；預設 'local-pigo'。與 auto_focal
                同條 UPDATE 寫入；守衛擋下時兩欄皆不變。

        Returns:
            bool: 是否成功更新（path 不存在、crop_mode='manual'、或 cover_path 已不
                符 expected_cover_path → False，不拋例外、不新建 row）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET auto_focal = ?, focal_model = ?, "
                "focal_attempted_at = CURRENT_TIMESTAMP, "
                "updated_at = CURRENT_TIMESTAMP WHERE path = ? AND crop_mode != 'manual' "
                "AND cover_path = ?",
                (focal, model, path, expected_cover_path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_manual_focal(self, path: str, focal: str, expected_cover_path: str) -> bool:
        """原子寫入使用者手動指定的焦點座標（99a-T1a mutator，CD-2；99b Codex P2
        補 cover_path compare-and-store，鏡射 update_auto_focal 的 99b-T2 修法）。

        同一 UPDATE 內把 crop_mode 蓋為 'manual'，代表「使用者手動存過」——與
        update_auto_focal（背景/預覽偵測寫入，不動 crop_mode）語意分離。刻意不碰
        focal_attempted_at：手動存入的 auto_focal 恆非空字串（mutator 呼叫方已用
        parse_focal 擋掉空字串/非法輸入），get_empty_focal_candidates 的
        `auto_focal = ''` 篩選天然排除 manual row，不需要額外蓋章。

        `AND cover_path = ?`（Codex PR#107 第二輪 P2）：使用者開遮罩觀察的是某張
        封面，若期間 rescan/rescrape 換了封面（row.cover_path 變了），這支 UPDATE
        必須拒絕把舊封面算出的座標蓋進新封面、且標成 manual——一旦寫入，
        update_auto_focal 的 `AND crop_mode != 'manual'` 守衛會永久擋住背景 worker
        重新分析新封面，`get_empty_focal_candidates` 的 `auto_focal = ''` 篩選也
        因 row 已有非空值而永不重排，新封面座標會卡死。expected_cover_path 為
        必填、不可傳 None——`cover_path=''` 是真實存在的合法值（封面下載失敗時
        `_db_upsert` 會寫 `''`），把 None 解釋成「比對空字串」會命中錯的 row。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）
            focal: 正規化後的焦點座標字串（如 '0.5000,0.4000'）
            expected_cover_path: 使用者編輯遮罩當下觀察到的 `cover_path`（DB-key
                file:/// URI 或空字串），必須是 server 端當時回傳給前端的原始值，
                不可用反解後的 FS path（namespace 對不上會讓 UPDATE 恆命中 0 列）。

        Returns:
            bool: 是否成功更新（path 不存在、或 cover_path 已不符
                expected_cover_path → False，不拋例外、不新建 row）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET auto_focal = ?, crop_mode = 'manual', "
                "updated_at = CURRENT_TIMESTAMP WHERE path = ? AND cover_path = ?",
                (focal, path, expected_cover_path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_cover_path_preserve_focal(
        self, path: str, new_cover_path: str, expected_old_cover_path: str
    ) -> bool:
        """補封面時比較並儲存路徑，保留焦點欄位。

        NULL 與空字串皆視為沒有封面；原值已變更或影片不存在時回傳 False。
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET cover_path = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE path = ? AND COALESCE(cover_path, '') = ?",
                (new_cover_path, path, expected_old_cover_path)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def reset_focal_to_auto(self, path: str) -> bool:
        """作廢手動焦點、降回未偵測狀態（99a-T1b mutator，CD-4）。

        單一 UPDATE 原子清空 auto_focal、降回 crop_mode='auto'、且把
        focal_attempted_at 清 NULL（比照 upsert() 的 _FOCAL_ATTEMPTED_AT_CASE_SQL：
        換封面視同「從未偵測過」，Codex review 補修）。呼叫端（enricher 重刮流程）
        於確認 cover_written=True（實際寫入新封面內容）時呼叫，且必須在排入新的
        背景 focal 偵測（maybe_submit_video_focal）之前——先清舊值、再讓 gate
        判斷是否排 worker，避免有碼片在極端時序下短暫殘留 manual。

        若不清 focal_attempted_at：worker 若在 submit 後失敗/未 commit（未呼叫
        update_auto_focal 蓋章），row 停在 auto_focal='' + focal_attempted_at 仍是
        舊封面留下的非 NULL 值——get_empty_focal_candidates 的
        `auto_focal='' AND focal_attempted_at IS NULL` gate 會判定「已偵測過」而
        永遠跳過，新封面就再也不會被排入偵測（除非手動 force-detect）。

        Args:
            path: 影片路徑（DB key，file:/// URI 格式）

        Returns:
            bool: 是否成功更新（path 不存在 → False，不拋例外、不新建 row）
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET auto_focal = '', crop_mode = 'auto', "
                "focal_attempted_at = NULL, "
                "updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (path,)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def update_sample_images(self, path: str, sample_images: List[str]) -> bool:
        """只更新 sample_images 欄位（§b1 scanner cleanup + §b3 fetch-samples 使用）"""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET sample_images = ?, updated_at = CURRENT_TIMESTAMP WHERE path = ?",
                (json.dumps(sample_images, ensure_ascii=False), path),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    @staticmethod
    def _escape_like(s: str) -> str:
        """Python 側先 escape LIKE wildcards，順序：\\ → % → _。
        ESCAPE '\\' 子句只定義 escape 字元，不會自動處理參數——`count_videos_in_folder()`
        與 `get_by_folder_uri_prefix()` 共用同一份跳脫規則，不重複寫一次。
        """
        return (s
                .replace('\\', '\\\\')
                .replace('%', '\\%')
                .replace('_', '\\_'))

    def count_videos_in_folder(self, folder_uri_prefix: str) -> int:
        """計算「直接在此目錄下」的影片數（不含子目錄）。
        folder_uri_prefix 必須以 '/' 結尾，例如 'file:///A/'。
        """
        assert folder_uri_prefix.endswith('/'), "prefix 必須以 '/' 結尾"
        escaped = self._escape_like(folder_uri_prefix)
        conn = self._get_connection()
        try:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM videos
                WHERE path LIKE ? ESCAPE '\\'
                  AND path NOT LIKE ? ESCAPE '\\'
                """,
                (escaped + '%', escaped + '%/%'),
            ).fetchone()
            return row[0] if row else 0
        finally:
            conn.close()

    def get_by_folder_uri_prefix(self, folder_uri_prefix: str) -> List['Video']:
        """取得「直接在此目錄下」的全部影片列（不含子目錄），供 feature/122
        分集片分組使用（同資料夾候選列）。folder_uri_prefix 必須以 '/' 結尾，
        例如 'file:///A/'。與 `count_videos_in_folder()` 同構，但回傳 Video 列表
        而非 count，且共用同一份 `_escape_like()` 跳脫規則。
        """
        assert folder_uri_prefix.endswith('/'), "prefix 必須以 '/' 結尾"
        escaped = self._escape_like(folder_uri_prefix)
        conn = self._get_connection()
        try:
            cursor = conn.execute(
                """
                SELECT * FROM videos
                WHERE path LIKE ? ESCAPE '\\'
                  AND path NOT LIKE ? ESCAPE '\\'
                """,
                (escaped + '%', escaped + '%/%'),
            )
            columns = self._get_columns()
            return [Video.from_row(row, columns) for row in cursor.fetchall()]
        finally:
            conn.close()

    def is_known_cover_path(self, fs_path: str) -> bool:
        """
        驗證 fs_path 是否為 DB 中某個 video 的 cover_path（防任意檔案讀取）。

        DB 主要存 file:/// URI（gallery_scanner / enricher 寫入），但 legacy migrate 路徑
        可能保留裸 FS 路徑（migrate_json_to_sqlite 未正規化）。為保留相容性，同時查兩種 key。
        走 idx_videos_cover_path index（O(log N)）。
        """
        from core.path_utils import to_file_uri
        if not fs_path:
            return False
        try:
            uri = to_file_uri(fs_path)
        except Exception:
            uri = None
        conn = self._get_connection()
        try:
            if uri is not None:
                row = conn.execute(
                    "SELECT 1 FROM videos WHERE cover_path IN (?, ?) LIMIT 1",
                    (uri, fs_path)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT 1 FROM videos WHERE cover_path = ? LIMIT 1",
                    (fs_path,)
                ).fetchone()
        finally:
            conn.close()
        return row is not None

    def is_output_dir_taken(self, output_dir: str, exclude_path: str) -> bool:
        """查詢 output_dir 是否已被別筆 source_uri（videos.path）佔用（TASK-89a-T1）。

        供 T3 判斷候選輸出夾是否需要 increment 另尋。純 SELECT，唯讀 connection
        pattern（鏡射 is_known_cover_path() / get_by_path()），不需 commit。

        Args:
            output_dir: 候選輸出夾（file:/// URI）。呼叫端須保證候選為非空路徑
                （一般 enrich/scan row 的 output_dir 恆為 ''，若誤傳空字串會匹配
                到大量一般 row，本 method 不做防呆）。
            exclude_path: 排除的 source_uri（自己那筆的 videos.path），避免跟自己比對
                （CD-89a-3「讀存原地覆蓋」情境：候選 = 自己既有值時不應誤判為佔用）。

        Returns:
            True 表示已被別筆佔用；False 表示可用（含無人持有 / 只被自己持有兩種情況）。
        """
        conn = self._get_connection()
        try:
            row = conn.execute(
                "SELECT 1 FROM videos WHERE output_dir = ? AND path != ? LIMIT 1",
                (output_dir, exclude_path)
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    def update_media_probe(self, path, result, expected_mtime, expected_size) -> bool:
        """唯一寫手：compare-and-store 探針結果（CD-198a-3）。

        # ranker-invalidate-ok: media_* 非相似排序語料欄位
        ok → 'ok'；no_video → 'failed'；unreadable 不得呼叫本方法。
        單條 UPDATE 寫全部 media 欄（舊值不殘留）；不碰 updated_at。
        """
        if getattr(result, "status", None) == "unreadable":
            return False
        status = "ok" if result.status == "ok" else "failed"
        audio_langs = json.dumps(list(result.audio_langs or ()), ensure_ascii=False)
        subtitle_langs = json.dumps(list(result.subtitle_langs or ()), ensure_ascii=False)
        truncated = None if result.truncated is None else (1 if result.truncated else 0)
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE videos SET "
                "media_probe_status = ?, media_probe_mtime = ?, media_probe_size = ?, "
                "media_probed_at = CURRENT_TIMESTAMP, "
                "media_width = ?, media_height = ?, media_video_format = ?, "
                "media_duration_ms = ?, media_hdr_format = ?, media_frame_rate = ?, "
                "media_bitrate = ?, media_container = ?, "
                "media_audio_langs = ?, media_subtitle_langs = ?, media_truncated = ? "
                "WHERE path = ? AND mtime IS ? AND size_bytes IS ?",
                (
                    status,
                    expected_mtime,
                    expected_size,
                    result.width,
                    result.height,
                    result.video_format,
                    result.duration_ms,
                    result.hdr_format,
                    result.frame_rate,
                    result.overall_bitrate,
                    result.container,
                    audio_langs,
                    subtitle_langs,
                    truncated,
                    path,
                    expected_mtime,
                    expected_size,
                ),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def get_media_probe_map(self) -> dict:
        """已讀過的列（status IS NOT NULL）→ {path: MediaProbeView}。"""
        conn = self._get_connection()
        try:
            rows = conn.execute(
                f"SELECT {_MEDIA_PROBE_SELECT_COLS} FROM videos "
                "WHERE media_probe_status IS NOT NULL"
            ).fetchall()
            out = {}
            for row in rows:
                data = dict(zip(_MEDIA_PROBE_COLS, row, strict=True))
                view = MediaProbeView.from_row_dict(data)
                out[view.path] = view
            return out
        finally:
            conn.close()

    def get_media_probe_view(self, path: str):
        """單列視圖；無列 → None；未讀過 → status=NULL 的 view。"""
        conn = self._get_connection()
        try:
            row = conn.execute(
                f"SELECT {_MEDIA_PROBE_SELECT_COLS} FROM videos WHERE path = ?",
                (path,),
            ).fetchone()
            if row is None:
                return None
            return MediaProbeView.from_row_dict(
                dict(zip(_MEDIA_PROBE_COLS, row, strict=True))
            )
        finally:
            conn.close()

    def _iter_media_probe_scope(self, configured_dir_uris, *, key_matches: bool):
        """現行資料夾＋非 .strm 範圍迭代，yield (view, number)。

        key_matches 判斷在路徑判斷之前（維持 pending 現有短路順序）。
        """
        import os

        from core.path_utils import is_path_under_dir, uri_to_fs_path
        from core.video_extensions import ZERO_SIZE_EXTENSIONS

        conn = self._get_connection()
        try:
            rows = conn.execute(
                f"SELECT {_MEDIA_PROBE_SELECT_COLS}, number FROM videos"
            ).fetchall()
        finally:
            conn.close()
        for row in rows:
            data = dict(zip(_MEDIA_PROBE_COLS + ("number",), row, strict=True))
            view = MediaProbeView.from_row_dict(data)
            if view.key_matches != key_matches:
                continue
            path = view.path
            if not any(is_path_under_dir(path, uri) for uri in configured_dir_uris):
                continue
            if os.path.splitext(uri_to_fs_path(path))[1].lower() in ZERO_SIZE_EXTENSIONS:
                continue
            yield view, data["number"]

    def list_media_probe_failed_current(self, configured_dir_uris) -> list:
        """failed 且 key 相符、在現行資料夾、非 .strm 的列；回 (path, number) list。

        不看唯讀旗標；number 為 NULL 回空字串。
        """
        out = []
        for view, number in self._iter_media_probe_scope(configured_dir_uris, key_matches=True):
            if view.media_probe_status != 'failed':
                continue
            out.append((view.path, number if number is not None else ''))
        return out

    def list_media_probe_pending(
        self,
        *,
        include_readonly: bool,
        readonly_prefixes,
        writable_prefixes,
        configured_dir_uris,
    ) -> list:
        """不滿足 key_matches（status NULL 或探針 key 對不上；failed＋key 相符不入 pending）的列；限目前設定資料夾；include_readonly 假時剔除唯讀。

        回 (path, mtime, size_bytes) list。含從未讀過的列（與 get_media_probe_map 範圍不同）。
        已移除來源仍留在 DB 的列、以及 ZERO_SIZE_EXTENSIONS（.strm 等）不入 pending。
        """
        from core.readonly_source import is_path_readonly

        out = []
        for view, _number in self._iter_media_probe_scope(configured_dir_uris, key_matches=False):
            path = view.path
            if not include_readonly and is_path_readonly(path, readonly_prefixes, writable_prefixes):
                continue
            out.append((view.path, view.mtime, view.size_bytes))
        return out
