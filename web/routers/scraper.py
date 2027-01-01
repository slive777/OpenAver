"""
Scraper API 路由 - 單檔刮削

端點：
- POST /api/scrape-single  — 單一影片刮削（搜尋元數據、建資料夾、重命名、下載封面、產生 NFO）
- POST /api/batch-enrich   — 批次原地補完（SSE streaming）
"""

import asyncio
import contextvars
import functools
import json
import os
from dataclasses import asdict
from urllib.parse import urlparse

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Literal, Optional

from core import busy_gate, cover_prefetch, cover_upload, dmm_prefetched
from core.actress_photo import CONTENT_TYPE_MAP
from core.database import VideoRepository, organize_failures
from core.folder_card import check_db_folder
from core.db_inflow import try_inflow_upsert
from core.ai_services import post_ingest
from core.cover_signature import commit_cover, snapshot_cover
from core.focal_trigger import maybe_submit_video_focal
from core.media_probe_trigger import maybe_submit_media_probe
from core.enricher import enrich_single, fetch_samples_only, resolve_nfo_cover_paths
from core.enrich_contract import did_enrich_something, enrich_success, should_preserve_cover
from core.nfo_updater import update_nfo_user_tags
from core.organize_shared import Shared, add_shared_tags, carry_manual_crop
from core.organizer import fetch_cover_for_prefetch, organize_file
from core.path_utils import normalize_path, to_file_uri, uri_to_fs_path, uri_to_local_fs_path, coerce_to_file_uri
from core.user_tags_write import hold_nfo_write, read_sidecar_user_tags
from core.scraper import (
    search_jav, search_jav_single_source, access_error_info, search_jav_first_with,
    search_javlib_versions, fetch_javlib_by_detail_url, internal_nfo_carriers,
    smart_search, is_number_format, prefetch_dmm,
)
from core.scrapers.errors import SourceBlocked, SourceUnreachable
from ._manual_action import ManualParam, call_with_login_scope
from web.routers._custom_gate import refusal_for # noqa: PLC2701 — 卡片指定的 web 內部底線模組（165-T7b），同 router 層共用 gate 句表，尚未升格為公開名
from core.source_config import validate_source_id
from core.source_settings import is_uncensored_mode_effective
from core import cf_handoff
from core.cf_transport import get_cf_transport, CfChallengeRequired, CfTransportUnavailable
from core.scrapers.javlibrary import JAVLIBRARY_ORIGIN
from core.logger import get_logger
from core.config import load_config, STEM_IMAGE_MODES
from core.readonly_source import is_path_readonly, readonly_source_prefixes, writable_source_prefixes
from core.readonly_paths import resolve_owning_output_root
from core.readonly_producer import (
    _produce_one,  # noqa: PLC2701 — fetch_samples_endpoint 合法把 _produce_one 當 primitive 用，109 已收斂單片/批次兩處；剩這條待未來升格公開名
    _readonly_enrich_failure,  # noqa: PLC2701 — enrich 端點群需要與 producer 內部共用同一套「唯讀失敗」錯誤形狀建構器，確保所有唯讀相關錯誤 response 的欄位與語意一致，避免 router 層各自兜出不同形狀的錯誤 dict
    enrich_one_readonly, ReadonlyProduceError,
)
from core import thumbnail_cache
from core import auto_organize_state
from web.routers.notifications import emit_notification as _emit_notif
from core.wishlist_reconcile import reconcile_wishlist, format_wishlist_removed_message

logger = get_logger(__name__)

# 互動 CF 的 site → origin 查表。值來自各 scraper 模組的公開常數（CD-118a-12）。
# 新增 manual_only CF 來源時必須同步這張表（F-1 parity 測試會擋漂移）。
# 查不到不得 .get(source, JAVLIBRARY_ORIGIN)——那正是「解完驗證去刮錯站」的原 bug。
# 168d：單一來源在 core.cf_handoff.CF_SITE_ORIGINS（殼註冊表與此處共用），這裡留別名給既有呼叫端與 F-1 測試。
_CF_SITE_ORIGINS = cf_handoff.CF_SITE_ORIGINS


def _begin_solve_for_source(source: Optional[str]) -> Optional[str]:
    """查表後 begin_solve。回傳 'cf_needed' / 'cf_unavailable'；查不到回 None（不 begin_solve）。"""
    origin = _CF_SITE_ORIGINS.get(source)
    if origin is None:
        logger.error("CF origin 查表失敗：未知來源 %r，不呼叫 begin_solve", source)
        return None
    t = get_cf_transport()
    if t:
        try:
            t.begin_solve(origin, source)
        except Exception:
            logger.exception("begin_solve 失敗，回 cf_unavailable")
            return "cf_unavailable"
    return "cf_needed"


def _readonly_cf_response(source, outcome: str) -> dict:
    """唯讀分支的 CF 回應：完整 EnrichResult 形狀 ＋ additive 旗標（F-0，不得回 partial dict）。"""
    if outcome == "cf_unavailable":
        return {
            **asdict(_readonly_enrich_failure("僅限桌面應用程式（standalone）可用", "error")),
            "cf_unavailable": True,
            "cf_source": source,
        }
    return {
        **asdict(_readonly_enrich_failure("需要通過驗證後才能繼續", "error")),
        "cf_needed": True,
        "cf_source": source,
    }


router = APIRouter(prefix="/api", tags=["scraper"])

# SSRF 防護：confirm 階段的 detail_url 來自 client（不可信），會被丟給 CF transport
# （standalone 真瀏覽器 fetch）。限定 scheme+netloc 精確等於 javlibrary origin，
# 擋掉 169.254.169.254 / evil.com / www.javlibrary.com.evil.com 之類 prefix 繞過
# （netloc 精確比對，非 startswith 字串）。preview candidates 的 url 是後端自產（可信），
# 不在此驗證面（PR #89 Codex P3）。
_JAVLIB_ORIGIN_PARSED = urlparse(JAVLIBRARY_ORIGIN)


def _is_javlibrary_url(url: str) -> bool:
    try:
        p = urlparse(url)
    except (ValueError, TypeError):
        return False
    # netloc 大小寫不敏感（RFC 3986 host）：lower 後比對，避免大寫合法 URL 被誤拒；
    # scheme urlparse 已 lower。安全方向不變（netloc 仍精確等於 javlibrary host）。
    return (
        p.scheme == _JAVLIB_ORIGIN_PARSED.scheme
        and p.netloc.lower() == _JAVLIB_ORIGIN_PARSED.netloc.lower()
    )


class ScrapeRequest(BaseModel):
    file_path: str
    number: Optional[str] = None
    # 前端可直接傳入 metadata，避免重新搜尋
    metadata: Optional[dict] = None
    # 183-T5a：空白卡上傳封面後拿到的暫存 token（見 POST /api/scrape-cover/upload）
    cover_upload_token: Optional[str] = None
    # 227b-T6：批次整理時順便預抓下幾部封面
    prefetch_covers: Optional[list] = None
    batch_remaining: Optional[int] = Field(default=None, ge=0)


# 唯讀來源 guard 的錯誤訊息（單一真理來源；sync helper 與 batch async loop 共用）。
_READONLY_SOURCE_ERROR_MSG = (
    "此來源路徑為唯讀（readonly），無法搬移或重新命名檔案。"
    "請改用掃描頁『產生』生成本地媒體庫，或確認你對此路徑有寫入權限。"
)

# P2 review round 3 (FIX#4)：readonly 來源 + mode='db_to_sidecar' 的拒絕訊息（單一
# 真理來源；enrich-single 與 batch 的 _do_readonly 共用）。db_to_sidecar 意指「把 DB
# 現有 metadata 寫回來源 sidecar NFO、不刮網」——唯讀來源零寫入牆下，來源 sidecar 本來
# 就不可寫；output_dir 的 NFO 又是產生流程自動管理，故此 mode 對唯讀來源無意義。
_READONLY_DB_TO_SIDECAR_ERROR_MSG = (
    "唯讀來源不支援 db_to_sidecar（產物 NFO 由產生流程自動管理，來源零寫入）"
)

# P1 revert + reject (round-3 review 2026-07-21，owner-confirmed)：Codex PR#113
# round-3 threaded a write_nfo=false skip-NFO gate into the readonly produce
# path — that was a P1 data-loss (a title-changing rescrape with
# write_nfo=False skipped writing the new NFO while stale-cleanup still
# unlinked the old one, losing the NFO while the DB kept a stale nfo_mtime
# claiming it exists). Readonly produce is HOLISTIC — a library entry always
# has an NFO — so write_nfo=false is rejected here exactly like
# db_to_sidecar above (both are granular flags the holistic produce model
# doesn't support), instead of threading a skip flag down into
# _produce_one/_write_movie_assets.
_READONLY_NO_NFO_ERROR_MSG = (
    "唯讀來源產生一律含 NFO（holistic 產物），不支援 write_nfo=false"
)


def _readonly_source_error(file_path: str) -> Optional[dict]:
    """唯讀來源 guard：只依 file_path 判斷所屬來源是否唯讀（readonly）。

    P3 grok-review（pre-merge 2026-07-21）：TASK-104-T3 之後，`enrich-single`／
    `fetch-samples`／`batch-enrich` 的唯讀項已不再走「拒絕」——改道 `_produce_one`
    落 output_dir（見 `resolve_owning_output_root`/`resolve_ingest_plan`）。本
    helper 現僅供 **`scrape-single`** 使用，該端點語意是「搬移/改名來源檔案」，
    唯讀來源本就無法安全支援，維持一律拒絕、不寫任何 sidecar。

    是 → 回既有錯誤形狀 plain dict（scrape-single 不搬檔、不刮削、不寫任何 sidecar）；
    否則回 None。兩端一律用 UNC-tolerant coerce_to_file_uri，不做原生路徑正規化
    （Codex P2：對 UNC 在 WSL/Linux 會拋 ValueError，而 UNC 正是 readonly 主場景）。
    coerce_to_file_uri 對「已是 DB canonical file:/// URI」原樣回、對 FS path 才轉，
    避免 to_file_uri 雙重包成 file:///file:/// 繞過 guard（Codex P1）。helper 自己讀
    config（每次呼叫重判，安全側）。

    ⚠️ 本 helper 內含 load_config()（阻塞 I/O），僅可用於 sync 端點（threadpool）；async
    路由（如 batch_enrich）須改為「入口一次載入 config → readonly_source_prefixes 算一次
    → 逐項 is_path_readonly 純比對」，勿在 event loop 上裸呼叫本 helper（async-offload 守衛）。
    """
    _gallery_config = load_config().get('gallery', {})
    _path_mappings = _gallery_config.get('path_mappings', {})
    _prefixes = readonly_source_prefixes(_gallery_config, _path_mappings)
    _writable = writable_source_prefixes(_gallery_config, _path_mappings)
    # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
    if is_path_readonly(coerce_to_file_uri(file_path, _path_mappings), _prefixes, _writable):
        return {"success": False, "error": _READONLY_SOURCE_ERROR_MSG}
    return None


_COVER_UPLOAD_EXPIRED_MSG = "封面暫存已失效，請重新上傳封面"
_COVER_UPLOAD_FAILED_MSG = "上傳封面失敗，請稍後再試"
_COVER_NOT_FOUND_MSG = "查無此封面"

# ruff B008：fastapi.File 不在 immutable-calls 允許清單，用模組層單例（同 actress.py）。
_COVER_UPLOAD_FILE_PARAM = File(...)


@router.post("/scrape-cover/upload")
async def upload_scrape_cover(file: UploadFile = _COVER_UPLOAD_FILE_PARAM):
    """
    空白卡上傳封面（multipart 欄位 `file`）：驗證＋正規化成 JPEG 暫存，回 token。

    驗證順序（全部先於任何寫入）：大小 >10MB → 413；Content-Type 不在白名單 → 415；
    像素 >50M → 413；PIL 驗證失敗 → 415。UI 專用兩步暫存，不揭露進 capabilities。
    """
    try:
        if file.size is not None and file.size > cover_upload.MAX_BYTES:
            return JSONResponse(status_code=413, content={"error": cover_upload.ERR_TOO_LARGE})
        data = await file.read()
        if len(data) > cover_upload.MAX_BYTES:
            return JSONResponse(status_code=413, content={"error": cover_upload.ERR_TOO_LARGE})
        if file.content_type not in CONTENT_TYPE_MAP:
            return JSONResponse(
                status_code=415, content={"error": cover_upload.ERR_UNSUPPORTED_FORMAT})
        jpeg, err = await asyncio.to_thread(cover_upload.validate_and_normalize_cover, data)
        if err is not None:
            return JSONResponse(status_code=err[0], content={"error": err[1]})
        await asyncio.to_thread(cover_upload.sweep_expired_covers)
        token = await asyncio.to_thread(cover_upload.store_cover, jpeg)
        return {"token": token, "url": f"/api/scrape-cover/{token}"}
    except Exception:
        logger.exception("[scraper] 上傳封面失敗")
        return JSONResponse(status_code=500, content={"error": _COVER_UPLOAD_FAILED_MSG})


@router.get("/scrape-cover/{token}")
def get_scrape_cover(token: str):
    """回暫存封面（同步 def，磁碟呼叫交 threadpool）；token 無效／逾期 → 404。"""
    path = cover_upload.resolve_cover_token(token)
    if path is None:
        return JSONResponse(status_code=404, content={"error": _COVER_NOT_FOUND_MSG})
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


def _post_ingest_after_scrape(
    target_file, db_sync_status, path_mappings, *, skip_translate: bool = False, keep_nfo: bool = False,
) -> None:
    """整理入庫後排 AI 後處理（189a-T5）：只在片庫追蹤夾內（有 DB 列）才叫；失敗不影響整理結果。"""
    if db_sync_status != "synced":
        return
    try:
        post_ingest.run_after_ingest(
            to_file_uri(target_file, path_mappings), route="scrape_single", skip_faces=True, skip_translate=skip_translate,
            keep_nfo=keep_nfo,
        )
    except Exception:
        logger.warning("scrape_single: 入庫後 AI 掛勾排程失敗（不影響整理結果）", exc_info=True)


def _media_probe_after_scrape(target_file, db_sync_status, path_mappings) -> None:
    """整理入庫後排 media probe（198a-T2b）：只在 synced 且有目標檔時呼叫；失敗不影響整理結果。"""
    if db_sync_status != "synced" or not target_file:
        return
    try:
        gallery = load_config().get("gallery", {}) or {}
        mappings = path_mappings if path_mappings is not None else (gallery.get("path_mappings", {}) or {})
        maybe_submit_media_probe(
            to_file_uri(target_file, mappings),
            readonly_prefixes=readonly_source_prefixes(gallery, mappings),
            writable_prefixes=writable_source_prefixes(gallery, mappings),
            path_mappings=mappings,
        )
    except Exception:
        logger.warning("scrape_single: 入庫後 media probe 排程失敗（不影響整理結果）", exc_info=True)


def _collect_initial_user_tags(file_path: str, incoming: Any, path_mappings: dict) -> List[str]:
    """整理前收集舊列、舊 sidecar NFO 與前端傳入的 user_tags，必要時補寫回舊列。"""
    front = list(incoming) if isinstance(incoming, list) and all(isinstance(t, str) for t in incoming) else []
    with hold_nfo_write():
        old_uri = ""
        old_row = None
        row_tags: List[str] = []
        repo = None
        try:
            repo = VideoRepository()
            old_uri = to_file_uri(file_path, path_mappings)
            old_row = repo.get_by_path(old_uri)
            row_tags = list(old_row.user_tags or []) if old_row else []
        except Exception:
            logger.warning("scrape_single: 整理前讀取舊列 user_tags 失敗，改以 NFO／前端值繼續", exc_info=True)
            old_row = None
            row_tags = []
        try:
            nfo_tags = read_sidecar_user_tags(normalize_path(file_path))
        except ValueError:
            nfo_tags = []
        initial = list(dict.fromkeys([*row_tags, *nfo_tags, *front]))
        if old_row and (set(initial) - set(row_tags)):
            try:
                repo.update_user_tags(old_uri, initial)
            except Exception:
                logger.warning("scrape_single: 整理前補寫舊列 user_tags 失敗", exc_info=True)
    return initial


def _settle_user_tags_and_upsert(
    file_path: str,
    initial: List[str],
    path_mappings: dict,
    result: dict,
    shared: Optional[Shared] = None,
) -> str:
    """收尾 user_tags（讀舊列到入庫全程持有 NFO 寫入鎖，勿在內層呼叫 apply_user_tags）。"""
    target_file, nfo_path = result["new_filename"], result.get("nfo_path")
    with hold_nfo_write():  # 收尾：讀舊列到入庫
        try:
            repo = VideoRepository()
            old_uri = to_file_uri(file_path, path_mappings)
            new_uri = to_file_uri(target_file, path_mappings)
            old_row = repo.get_by_path(old_uri)
            new_row = repo.get_by_path(new_uri) if new_uri != old_uri else None
            base = old_row.user_tags if old_row else initial
            new_tags = list(new_row.user_tags or []) if new_row else []
            final = list(dict.fromkeys([*base, *new_tags]))
            if shared:  # 共用的 NFO 不准整組換掉標籤，只加
                if not add_shared_tags(shared, nfo_path, list(dict.fromkeys([*initial, *final]))):
                    result["nfo_failed"] = True
                    result["tags_not_saved"] = True
            elif final != initial and nfo_path:
                update_nfo_user_tags(nfo_path, final)
            if new_row and new_row.user_tags != final:
                repo.update_user_tags(new_uri, final)
        except Exception:
            logger.warning("scrape_single: 收尾 user_tags 失敗，仍繼續入庫", exc_info=True)
            if shared:
                result.update(nfo_failed=True, tags_not_saved=True)
        return try_inflow_upsert(target_file, old_file_path=file_path)


def _crop_and_focal_after_scrape(target_file, path_mappings, number, metadata, shared: Optional[Shared]) -> None:
    """入庫後（synced）：先抄同一張封面的手動裁切，再排首刮 focal。失敗都不影響整理結果。"""
    if shared:
        try:
            carry_manual_crop(shared, target_file)
        except Exception:
            logger.warning("scrape_single: 抄手動裁切失敗（不影響整理結果）", exc_info=True)
    # 首刮 focal trigger（TASK-98b-T2 / 99b-T2 read-back 重構）：只在 file 在
    # Scanner 追蹤夾（有 DB row）才排——非 synced 無 row，submit 也 silent-miss。
    # 重建 to_file_uri(target_file, path_mappings) 必等於 db_inflow 寫入的
    # video.path（禁 normalize 疊加）。
    #
    # ⚠️ 99b-T2 CD-99b-4：不可用 result['cover_path']（scraper 分析用的封面）
    # 當分析檔 + expected URI——db_inflow.try_inflow_upsert 內部呼叫
    # VideoScanner().scan_file() 在磁碟上重新偵測封面/sidecar，external-manager
    # 模式下可能選到不同的 poster/fanart 檔，與 result['cover_path'] 不同源
    # （db_inflow.py 全檔 grep cover 零命中）。改為 read-back 權威 `row.cover_path`
    # ——分析檔與 expected URI 同源，免除任何推導證明，且順手修正「焦點對 A
    # 算、render 卻裁 B」的既有隱性錯誤。
    #
    # ⚠️ 致命細節 1：focal 區塊自建 focal_repo，獨立於 _settle_user_tags_and_upsert。
    # ⚠️ 致命細節 2：`VideoRepository()`/`get_by_path()`/`uri_to_local_fs_path()`
    # 都在 maybe_submit_video_focal 內部 try/except 的保護邊界外，此區塊必須
    # 自帶 try/except，否則任何例外會把已成功的刮削請求打成 500（CD-99b-7）。
    try:
        focal_repo = VideoRepository()
        row = focal_repo.get_by_path(to_file_uri(target_file, path_mappings))
        if row and row.cover_path:  # row is None 或 cover_path='' → 不排、不炸
            cover_fs = uri_to_local_fs_path(row.cover_path, path_mappings)
            maybe_submit_video_focal(
                number,
                metadata.get("maker") if isinstance(metadata, dict) else "",
                row.path,
                cover_fs,
                cover_path_uri=row.cover_path,
            )
    except Exception:
        logger.warning("scrape_single: 首刮 focal 排程失敗（不影響整理結果）", exc_info=True)


@router.post("/scrape-single")
@busy_gate.holds_batch("organize")
def scrape_single(request: ScrapeRequest) -> dict:
    """
    單檔刮削 API

    流程:
    1. 搜尋元數據
    2. 建立資料夾
    3. 重命名影片
    4. 下載封面
    5. 生成 NFO
    """
    auto_organize_state.mark_manual_activity()
    file_path = request.file_path
    number = request.number

    # U7 readonly guard：只依 file_path 判斷所屬來源是否唯讀（readonly）。
    # 是 → 不搬檔、不刮削、不解析番號，回既有錯誤形狀 plain dict。
    # 必須在 extract_number / search_jav / organize_file 之前（Codex P1）。
    _err = _readonly_source_error(file_path)
    if _err:
        return _err

    # 183-T5a：封面上傳 token 失效 → 整理不開始、影片不動（fail-closed）。
    uploaded_cover = None
    if request.cover_upload_token:
        uploaded_cover = cover_upload.resolve_cover_token(request.cover_upload_token)
        if uploaded_cover is None:
            return {"success": False, "error": _COVER_UPLOAD_EXPIRED_MSG}

    # 如果沒有提供番號，嘗試從檔名提取
    if not number:
        from core.scraper import extract_number
        number = extract_number(file_path)

    if not number:
        return {
            "success": False,
            "error": "無法識別番號，請手動輸入"
        }

    # 載入設定
    config = load_config()
    scraper_config = config.get('scraper', {})
    path_mappings = config.get('gallery', {}).get('path_mappings', {})

    # 優先使用前端傳來的 metadata
    if request.metadata:
        metadata = request.metadata
        metadata['number'] = number
    else:
        # 沒有 metadata 才重新搜尋
        uncensored_mode = is_uncensored_mode_effective(config)
        if is_number_format(number) or uncensored_mode:
            results = smart_search(number, uncensored_mode=uncensored_mode)
            metadata = dict(results[0]) if results else None
        else:
            metadata = search_jav(number)
        if not metadata:
            return {
                "success": False,
                "error": f"找不到 {number} 的資料"
            }
        metadata['number'] = number

    logger.debug(f"[scraper] cover URL: {metadata.get('cover', 'NO COVER')}")

    # 整理前收集既有 user_tags（舊列／舊 NFO／前端聯集），鎖外執行整理
    initial = _collect_initial_user_tags(file_path, metadata.get('user_tags'), path_mappings)
    metadata['user_tags'] = initial

    # 執行整理（scraper_config 已包含 suffix_keywords，organize_file 自行偵測）
    cover_prefetch.submit(request.prefetch_covers, fetch_cover_for_prefetch)
    old_uri = to_file_uri(file_path, path_mappings)
    cover_before = snapshot_cover(VideoRepository(), old_uri, path_mappings)
    result = organize_file(file_path, metadata, scraper_config, uploaded_cover=uploaded_cover)
    if result.get('success') and request.cover_upload_token:
        cover_upload.discard_cover_token(request.cover_upload_token)

    shared = result.pop('shared_with', None)  # 伺服器路徑清單，不回前端

    # 覆蓋保護：目標路徑已存在時回傳 duplicate 狀態（不覆蓋）
    if result.get('duplicate'):
        return {
            "success": False,
            "duplicate": True,
            "duplicate_target": result.get('duplicate_target', ''),
        }

    # 刮削成功後清除失敗記憶（spec §F3，CD-144-8）
    if result.get('success'):
        try:
            organize_failures.clear_on_success(number)
        except Exception:
            logger.warning(f"scrape_single: clear_on_success 失敗（{number}）", exc_info=True)

    # in-flow upsert：整理成功後在鎖內收尾 user_tags 並條件式寫入 DB（只在 Scanner 追蹤目錄內才執行）
    db_sync_status = "not_linked"
    if result.get("success"):
        target_file = result.get("new_filename")
        if target_file:
            db_sync_status = _settle_user_tags_and_upsert(file_path, initial, path_mappings, result, shared)
        else:
            logger.warning("scrape_single: organize_file 回傳缺 new_filename，skip in-flow upsert")

        if target_file and db_sync_status == "synced":
            commit_cover(
                VideoRepository(), to_file_uri(target_file, path_mappings), cover_before, path_mappings,
                wrote=bool(result.get("cover_path")), old_uri=old_uri,
                submit_focal=False,
            )
            _crop_and_focal_after_scrape(target_file, path_mappings, number, metadata, shared)
        _media_probe_after_scrape(target_file, db_sync_status, path_mappings)
        _post_ingest_after_scrape(target_file, db_sync_status, path_mappings, skip_translate=metadata.get('_titleEdited') is True, keep_nfo=bool(shared))

    return {**result, "db_sync_status": db_sync_status}


class EnrichRequest(BaseModel):
    file_path: str
    number: str
    mode: Literal["refresh_full", "fill_missing", "db_to_sidecar"] = "fill_missing"
    write_nfo: bool = True
    write_cover: Optional[bool] = None
    write_extrafanart: bool = False
    overwrite_existing: bool = False
    source: Optional[str] = None
    javbus_lang: Optional[str] = None
    detail_url: Optional[str] = None
    # TASK-104-T3 (CD-104-5): readonly-source intent — 'ingest' (放大鏡, local-first)
    # or 'rescrape' (gear, always-remote). MUST stay optional: existing non-readonly
    # / batch / integration callers never send it and must not 422 (Codex P1-2).
    # Non-readonly files ignore this field entirely (byte-identical); a readonly
    # file with it omitted defaults to 'ingest', except when metadata is also
    # present — then omitted defaults to 'rescrape' (D-151b-2 / CD-151b-6).
    readonly_action: Optional[Literal['rescrape', 'ingest']] = None
    metadata: Optional[Dict[str, Any]] = None
    allow_number_change: bool = False
    preserve_title: bool = False
    skip_format_check: bool = False  # 進階搜尋 / 燈箱 ⚙：source 為 javdb 時照原樣查（rescrape 分支與 refresh_full 才生效）


class BatchEnrichItem(BaseModel):
    file_path: str
    number: str
    source: Optional[str] = None       # per-item override（優先於 batch default）
    javbus_lang: Optional[str] = None  # per-item override
    category: Optional[str] = None     # missing-check 分類；未知值退回舊行為（不用 Literal）


# 產出 category 的地方：web/routers/scanner.py::check_missing
# both＝沒 NFO 也沒封面、nfo＝沒 NFO 有封面；cover＝有 NFO 只缺封面（保留補缺模式）
FROM_ZERO_CATEGORIES = frozenset({"both", "nfo"})


def _enrich_dispatch(request_mode: str, category: Optional[str]) -> str:
    """fill_missing 從 0 開始時升級為 refresh_full；其餘原樣。"""
    if request_mode == "fill_missing" and category in FROM_ZERO_CATEGORIES:
        return "refresh_full"
    return request_mode


class BatchEnrichRequest(BaseModel):
    items: List[BatchEnrichItem]       # max 20，超過返回 422
    mode: Literal["refresh_full", "fill_missing", "db_to_sidecar"] = "refresh_full"
    source: Optional[str] = None       # batch default（item 未指定時用此值）
    javbus_lang: Optional[str] = None  # batch default
    write_nfo: bool = True
    write_cover: bool = True
    write_extrafanart: bool = False
    overwrite_existing: bool = False
    batch_remaining: Optional[int] = Field(default=None, ge=0)


class RescrapePreviewRequest(BaseModel):
    number: str
    source: str = "auto"
    skip_format_check: bool = False  # 進階搜尋：source 為 javdb 時照原樣查


@router.post("/rescrape/preview")
def rescrape_preview_endpoint(request: RescrapePreviewRequest, manual: ManualParam = False) -> dict:
    """重刮預覽（CD-62-3）：只搜不寫，復用 B1 搜尋路徑。

    - source=auto → search_jav（走 merger）。
    - 具體來源 → search_jav_single_source（明確選源繞 merger，CD-62-6）。
    回傳成功 dict + success:True；not-found（None）→ 200 {success:False}。
    不下載 cover（cover 是遠端 URL，原樣回前端，無 SSRF 面）。
    """
    try:
        if (request.source or '').startswith('custom:'):
            from web.routers._custom_preview import preview_custom  # noqa: PLC2701 — 卡片指定的 web 內部底線模組（165-T7b）；lazy import 以免 import 時載入 core.custom_source*（AC-165-8）
            return preview_custom(request.source, request.number)
        if request.source == 'javlibrary':
            versions = search_javlib_versions(request.number)  # Cf* 例外由外層 except 接
            if not versions:
                return {"success": False}
            if len(versions) == 1:
                return {"success": True, **versions[0]}
            return {"success": True, "candidates": versions}
        elif request.source == "auto":
            result = call_with_login_scope(manual, search_jav,
                request.number,
                source="auto", skip_format_check=request.skip_format_check, first_hit=True,
            )
        else:
            result = call_with_login_scope(manual, search_jav_single_source,
                request.number, request.source,
                surface_access_errors=True, skip_format_check=request.skip_format_check,
            )

        if result is None:
            return {"success": False}
        return {"success": True, **result}
    except CfChallengeRequired:
        outcome = _begin_solve_for_source(request.source)
        if outcome is None:
            return {"success": False, "error": "預覽搜尋失敗，請查閱日誌"}
        if outcome == "cf_unavailable":
            return {"success": False, "cf_unavailable": True}
        return {"success": False, "cf_needed": True, "cf_source": request.source}
    except CfTransportUnavailable:
        return {"success": False, "cf_unavailable": True}
    except (SourceBlocked, SourceUnreachable) as e:
        info = access_error_info(e, request.source)
        return {"success": False, "access_error": info["access_error"], "source": request.source}
    except Exception:
        logger.exception("rescrape_preview_endpoint 失敗")
        return {"success": False, "error": "預覽搜尋失敗，請查閱日誌"}


def _custom_candidate_scraper_data(request: "EnrichRequest"):
    """custom:* 的 detail_url 預抓（確認選定那一版）；形狀同 _javlib_candidate_scraper_data。"""
    from web.routers._custom_preview import custom_candidate_data  # noqa: PLC2701 — 卡片指定的 web 內部底線模組（165-T7b）；lazy import 以免 import 時載入 core.custom_source*（AC-165-8）
    return custom_candidate_data(request.source, request.detail_url, request.number)


def _javlib_candidate_scraper_data(request: "EnrichRequest"):
    """Fetch a javlibrary detail_url candidate for the readonly gear-rescrape
    branch (TASK-104-T3). Reuses the exact SSRF guard + CfChallengeRequired/
    CfTransportUnavailable handling as `enrich_single_endpoint`'s own (non-
    readonly) detail_url block below — deliberately NOT shared/called from
    there, to keep that inline block byte-identical (zero risk to
    tests/integration/test_rescrape_javlib.py's existing coverage, which is
    outside this task's file allowlist).

    Returns `(scraper_data, error_response)`: on any guard-trip/failure,
    `error_response` is the exact structured dict the endpoint must return
    verbatim (never raise — CD-104-10 lifecycle symmetry); on success
    `scraper_data` is the `to_legacy_dict()` + `internal_nfo_carriers()` merge
    and `error_response` is None.
    """
    if not _is_javlibrary_url(request.detail_url):
        logger.warning("enrich_single: 拒絕非法 detail_url origin")
        return None, {"success": False, "error": "detail_url 來源不合法"}
    try:
        video = fetch_javlib_by_detail_url(request.detail_url, request.number)
    except CfChallengeRequired:
        t = get_cf_transport()
        if t:
            try:
                t.begin_solve(JAVLIBRARY_ORIGIN, 'javlibrary')
            except Exception:
                logger.exception("enrich_single: begin_solve 失敗，回 cf_unavailable")
                return None, {"success": False, "cf_unavailable": True}
        return None, {"success": False, "cf_needed": True}
    except CfTransportUnavailable:
        return None, {"success": False, "cf_unavailable": True}
    if video is None:
        return None, {"success": False, "error": "javlibrary 無法取得指定版本資料"}
    # to_legacy_dict 省略 _summary/_rating 內部 carrier；補回以對齊既有 javlibrary
    # 重刮的 NFO 輸出（search_jav 走 internal_nfo_carriers 注入同組，PR #89 Codex P2）
    scraper_data = video.to_legacy_dict()
    scraper_data.update(internal_nfo_carriers(video))
    return scraper_data, None


# metadata 白名單提升為 module-level 常數：capabilities 的揭露文字必須逐欄位對得上這裡
# （`tests/integration/test_capabilities_metadata.py` 直接 import 這幾個名字做集合比對）。
# 過去它在 capabilities 說明、驗證函式、測試三處各抄一份，改一處另兩處不會紅（SA-pre-9 P3-2）。
METADATA_WHITELIST_STR = {
    "title", "original_title", "maker", "director", "series",
    "label", "date", "cover", "preview_cover_url", "url", "_summary",
}
METADATA_WHITELIST_LIST_STR = {
    "actors", "tags", "preview_sample_images", "sample_images",
}
METADATA_IGNORED_KEYS = {
    "number", "source", "mode", "success", "total",
    "_source", "_mode", "_all_variant_ids", "candidates",
}
# 揭露給 AI 的完整可落地欄位集合（白名單兩組 ＋ 只驗數值型別的 duration/_rating）。
METADATA_ALLOWED_FIELDS = METADATA_WHITELIST_STR | METADATA_WHITELIST_LIST_STR | {"duration", "_rating"}


def _validate_metadata_shape(metadata: dict) -> None:
    """嚴格白名單驗證 metadata 欄位形狀與型別（CD-135-2 / CD-135-3 / CD-135-14）。"""
    whitelist_str = METADATA_WHITELIST_STR
    whitelist_list_str = METADATA_WHITELIST_LIST_STR
    ignored_keys = METADATA_IGNORED_KEYS

    for k, v in metadata.items():
        if k in ignored_keys:
            # `source` 是忽略清單裡唯一「有 sink」的 key（spec-135 §忽略清單 / CD-135-3）：
            # 它不寫進 NFO／DB，但會原樣路過 enrich_single 的 `source_used`，而
            # core/enricher.py:677 用 `source_used not in ("db", "nfo", "")` 當「跳過
            # _db_upsert」的內部哨兵（那兩個值是 db_to_sidecar／fill_missing 命中 DB 或
            # sidecar NFO 時自己填的）。送進來的字面值若撞上哨兵，NFO 會被整份改寫、DB
            # 主欄位（title/maker/director/series/label/duration/cover_path/release_date）
            # 全部留舊值，只有 tags 經 _sync_tags_to_db 同步——靜默分裂且回 200。
            # 只擋邊界，不動 :677 的判準：那條閘是內部兩個 mode 的正常語意，改判準會牽動
            # test_cover_canonical_contract 整份契約表的前提（PR #167 Codex P2）。
            if k == "source":
                if not isinstance(v, str):
                    raise HTTPException(400, detail="metadata.source 型別錯誤，必須是字串")
                if v in ("db", "nfo"):
                    raise HTTPException(
                        400,
                        detail='metadata.source 不可為 "db" 或 "nfo"（後端保留值）；'
                               "請填實際來源代號（如 javdb／dmm／metatube:xxx）或省略此欄位",
                    )
            continue
        if k in whitelist_str:
            if not isinstance(v, str):
                raise HTTPException(400, detail=f"metadata.{k} 型別錯誤，必須是字串")
            if k == "original_title" and v == "":
                raise HTTPException(400, detail="metadata.original_title 無法透過本入口清空")
        elif k in whitelist_list_str:
            if not isinstance(v, list) or not all(isinstance(item, str) for item in v):
                raise HTTPException(400, detail=f"metadata.{k} 型別錯誤，必須是字串列表")
        elif k == "duration":
            if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
                raise HTTPException(400, detail="metadata.duration 型別錯誤，必須是整數或 null")
        elif k == "_rating":
            if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool)):
                raise HTTPException(400, detail="metadata._rating 型別錯誤，必須是數字或 null")
        else:
            raise HTTPException(400, detail=f"metadata 包含未知欄位: {k}")


def _validate_enrich_request(request: EnrichRequest, owning, action: Optional[str], canonical: str) -> None:
    """共用驗證階段：模式閘、互斥檢查、欄位型別驗證（CD-135-1 / CD-135-11 / CD-135-12）。"""
    # 1a. 模式閘（CD-135-1）
    if request.metadata is not None and request.mode != "refresh_full":
        raise HTTPException(400, detail="metadata 只在 mode=refresh_full 時合法")

    # 1b. 唯讀路徑的 action 閘（CD-135-12 item 1b）
    if request.metadata is not None and owning is not None and action != 'rescrape':
        raise HTTPException(400, detail="唯讀來源：metadata 只在 rescrape（重刮）意圖下生效，補完（ingest）不讀取預先取得的內容")

    # 1c. 自訂來源 gate（在任何抓取之前；不放進 try 內避免被吞成 200）
    if (request.source or '').startswith('custom:'):
        refused = refusal_for(request.source, request.number)
        if refused:
            raise HTTPException(400, detail=refused[1])

    # 2. 互斥檢查（CD-135-11）
    if request.metadata is not None and request.detail_url and (request.source == "javlibrary" or (request.source or '').startswith('custom:')):
        raise HTTPException(400, detail="metadata 與 javlibrary／自訂來源明細網址（detail_url）不可同時提供")

    # 3. key／型別驗證
    if request.metadata is not None:
        _validate_metadata_shape(request.metadata)
        if owning is not None and action == 'rescrape':
            submitted_number = request.metadata.get('number')
            if not submitted_number:
                raise HTTPException(400, detail="唯讀來源重刮：metadata 缺 number")
            if not isinstance(submitted_number, str):
                raise HTTPException(400, detail="唯讀來源重刮：metadata.number 型別錯誤，必須是字串")
            if 'title' not in request.metadata:
                raise HTTPException(400, detail="唯讀來源重刮：metadata 缺 title")
            # 4. 番號守衛唯讀那一半（CD-135-7 點 2）：查 DB 用 canonical——執行本體
            # （core/readonly_producer.py 的 enrich_one_readonly/resolve_ingest_plan）
            # 自己查 DB 用的就是同一個 canonical key，守衛必須問同一筆記錄。
            if not request.allow_number_change:
                existing = VideoRepository().get_by_path(canonical)
                if existing and existing.number and existing.number != submitted_number:
                    raise HTTPException(400, detail=f"番號不符：metadata 給 {submitted_number}，DB 既有 {existing.number}；如確定要改號請帶 allow_number_change=true")
        else:
            # DB 的 path 欄位寫入時不套 path_mappings（core/enricher.py:504 同構），
            # 帶 path_mappings 會查到另一個命名空間、永遠對不上 → 守衛形同虛設。
            # db-ns-ok: uri_to_fs_path(request.file_path) 是 DB round-trip 值，不做反向映射
            existing = VideoRepository().get_by_path(to_file_uri(uri_to_fs_path(request.file_path)))
            if existing and existing.number and existing.number != request.number and not request.allow_number_change:
                raise HTTPException(400, detail=f"番號不符：請求 {request.number}，DB 既有 {existing.number}；如確定要改號請帶 allow_number_change=true")


def _clean_metadata_for_scraper_data(metadata: dict) -> dict:
    """非唯讀分支清洗：剔除 8 個忽略鍵，保留 source（CD-135-3）。"""
    return {
        k: v for k, v in metadata.items()
        if k not in ("number", "mode", "success", "total", "_source", "_mode", "_all_variant_ids", "candidates")
    }


def _resolve_write_cover(write_cover: Optional[bool], has_metadata: bool) -> bool:
    """三態解析（CD-135-4）：沒表態時，有 metadata → False，無 metadata → True（照舊）。"""
    if write_cover is not None:
        return write_cover
    return not has_metadata  # 無 metadata → True（照舊）；有 metadata → False（CD-135-4）



def _reconcile_wishlist_after_write() -> None:
    """單片重刮／補完成功後的書籤對帳 ＋ 通知（TASK-141a-T5，CD-4）。

    抽成 helper 有兩個理由，缺一都不成立：
    ① `enrich_single_endpoint()` 的唯讀分支與一般分支要跑**一模一樣**的事，
       inline 兩份就是兩份會漂的實作；
    ② inline 版本讓 `enrich_single_endpoint()` 的 ruff C901 從 30 撞到 34。

    **失敗一律吞在這裡**：對帳丟例外只發一筆 warn 通知，絕不讓它穿透到
    `enrich_single_endpoint()` 外層既有的 catch-all——否則一次**成功**的重刮
    （檔案已搬完、DB 已寫入）會被翻成 `{"success": false, ...}`，畫面說失敗。
    """
    try:
        _wl_removed = reconcile_wishlist()
    except Exception:
        logger.exception("wishlist 對帳失敗（單片重刮／補完完成）")
        _emit_notif("warn", "notif.wishlist_reconcile_failed", task_type="wishlist_reconcile")
        return
    if _wl_removed:
        _emit_notif(
            "info", "notif.wishlist_auto_removed",
            message=format_wishlist_removed_message(_wl_removed),
            task_type="wishlist_reconcile",
        )


def _first_ingest_policy(config, *, rescrape=False):
    return None if rescrape else post_ingest.make_first_ingest(config.get("scraper", {}), route="enrich_first_ingest")


def _post_ingest_after_enrich(request, canonical, success, readonly_action=None) -> None:
    """單片重刮成功後排 AI 後處理（189a-T5）：只有重刮算；補完（fill_missing／不覆蓋）一律不叫。"""
    if not success:
        return
    if readonly_action is not None:
        route = "readonly_rescrape" if readonly_action == "rescrape" else None
    elif request.mode == "refresh_full" and request.overwrite_existing is True:
        route = "enrich_rescrape"
    else:
        route = None
    if route is None:
        return
    try:
        post_ingest.run_after_ingest(
            canonical, route=route, skip_faces=True,
            skip_translate=bool(request.preserve_title),
        )
    except Exception:
        logger.warning("enrich_single: 入庫後 AI 掛勾排程失敗（不影響重刮結果）", exc_info=True)


def _check_refresh_full_overwrite_guard(request, config, path_mappings, resolved_write_cover) -> None:
    # CD-62-4 分裂陷阱智慧防呆：refresh_full + overwrite=false 時，若這組設定不會寫出任何
    # sidecar（NFO/cover）卻仍 _db_upsert，就是純分裂。一個 sidecar「會寫」需 write 旗標開 + 檔案缺
    # （此分支 overwrite 已為 false，既有檔不覆寫）。兩者皆不會寫 → 擋；任一會寫則放行（quick-enrich
    # 缺封面零回歸）。涵蓋 write_nfo/write_cover 皆 false 的純 DB-only 路徑（Codex P1）。
    # write_extrafanart 刻意排除：_write_extrafanart 只補缺的（既有檔一律不覆寫，CD-127c-1）且只在 scraper 回
    # sample_images 才寫；若 scraper 無 samples → 零磁碟寫出但 _db_upsert 照跑 = 分裂，
    # 故不得計入「保證會寫 sidecar」；補劇照請用 /api/scraper/fetch-samples（Codex PR#47 round-2 P2）。
    # 在 try 之前 raise，避免被下方 except Exception 吞成籠統 200。
    if request.mode == "refresh_full" and not request.overwrite_existing:
        # 72d-P2A：外部圖寫出機會也是合法的寫出路徑（72b-T6 加入 external_manager 後守衛未同步）
        # P2-5（feature/112a Stage 2 review）：resolve_nfo_cover_paths 的 external_manager
        # 參數 T3 之前是 stub（resolve_cover_target 不讀它），但提前於此傳真值——
        # 一來讓 T3 三步規則落地時零呼叫端改動即可生效，二來避免留一段「簽名已加、
        # 呼叫端仍傳預設值」的窗口期看起來像已接線。上移到 resolve_nfo_cover_paths
        # 呼叫之前，純屬計算順序調整，不改變下面既有邏輯。
        external_manager = config.get("scraper", {}).get("external_manager", "off")
        nfo_path, cover_path = resolve_nfo_cover_paths(
            request.file_path, path_mappings, external_manager
        )
        will_write_nfo = request.write_nfo and not os.path.exists(nfo_path)
        will_write_cover = not should_preserve_cover(
            resolved_write_cover, request.overwrite_existing, os.path.exists(cover_path)
        )
        # Codex PR review P1（pre-existing，早於 112）：guard 必須與實際寫出者
        # （core/enricher.py::_write_external_images 的 STEM_IMAGE_MODES 白名單，
        # core/enricher.py:270）同一套判準，不能用 `!= "off"` 當 proxy——非法值
        # （如 "plex"）不在白名單內，_write_external_images 對它是 no-op（回
        # {"poster": False, "fanart": False}，零檔案寫出），但 `!= "off"` 仍判真，
        # 導致 guard 誤信「有機會寫出」而放行，實際卻磁碟／DB 兩頭都不寫，正是
        # 這道 guard 要擋的分裂（BE-CONFIG-03：正向白名單，fail-closed）。
        if external_manager in STEM_IMAGE_MODES:
            stem = os.path.splitext(uri_to_local_fs_path(request.file_path, path_mappings))[0]
            poster_path = stem + "-poster.jpg"
            fanart_path = stem + "-fanart.jpg"
            # 底圖存在 + 至少一張外部圖缺 → _write_external_images 有寫出機會
            cover_exists_on_disk = os.path.exists(cover_path)
            will_write_external = resolved_write_cover and cover_exists_on_disk and (
                not os.path.exists(poster_path) or not os.path.exists(fanart_path)
            )
        else:
            will_write_external = False
        if not will_write_nfo and not will_write_cover and not will_write_external:
            raise HTTPException(
                status_code=400,
                detail="refresh_full + overwrite_existing=false 在此設定下不會寫出任何 NFO/封面，只會更新 DB 造成與磁碟分裂；請開 overwrite_existing、確保 NFO/封面有實際寫入，或補劇照請改用 /api/scraper/fetch-samples",
            )


def _readonly_enrich_exception_response(exc: Exception) -> dict:
    from core.readonly_producer import ReadonlyOutputRefused

    if isinstance(exc, ReadonlyOutputRefused):
        return asdict(_readonly_enrich_failure(str(exc), "error"))
    logger.exception("enrich_single_endpoint readonly 改道失敗")
    return asdict(_readonly_enrich_failure("enrich 處理失敗，請查閱日誌", "error"))


@router.post("/enrich-single")
def enrich_single_endpoint(request: EnrichRequest, manual: ManualParam = False) -> dict:
    config = load_config()
    # TASK-91-T3：讀取端 path_mappings，供 resolve_nfo_cover_paths / uri_to_local_fs_path /
    # enrich_single 共用一次算好的同一組值（避免重複 .get() chain）。
    path_mappings = config.get("gallery", {}).get("path_mappings", {})
    resolved_write_cover = _resolve_write_cover(request.write_cover, request.metadata is not None)  # CD-135-4

    # TASK-104-T3 (CD-104-5)：唯讀來源片不再一律拒絕——改道 output_dir。
    # resolve_owning_output_root 依 canonical URI 找最內層唯讀來源（尊重 writable
    # override）；None → 非唯讀，落到下方既有 400-guard + enrich_single 路徑
    # （byte-identical，零改動）。找到 → 早 return，絕不 fall-through 到 400-guard
    # （resolve_nfo_cover_paths 對唯讀路徑推 source-adjacent 路徑沒有意義，CD-104-10）。
    canonical = coerce_to_file_uri(request.file_path, path_mappings)  # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
    owning = resolve_owning_output_root(canonical, config)
    action = (request.readonly_action or ('rescrape' if request.metadata is not None else 'ingest')) if owning is not None else None
    _validate_enrich_request(request, owning, action, canonical)
    if owning is not None:
        source, output_root, output_uri = owning
        # Codex PR#113 one-pass alignment (2026-07-21): readonly branch now returns
        # the ACTUAL EnrichResult dataclass shape (asdict'd) on every path — success
        # AND failure — so the frontend badge/fly-in UI keyed off nfo_written/
        # cover_written/fields_filled/source_used/reason gets the same contract
        # whether the file came from a writable or readonly source (closes the
        # whole class of partial-shape divergences Codex peeled off one at a time).
        # P2 review round 3 (FIX#4): mode='db_to_sidecar' means "write current DB
        # metadata to the SOURCE sidecar NFO, no scrape" — for a readonly source
        # the source sidecar cannot be written at all (zero-write wall), and the
        # output_dir NFO is auto-managed by the produce flow (resolve_ingest_plan/
        # _produce_one), so this mode has no meaningful readonly behaviour. Reject
        # early — before resolve_ingest_plan/_produce_one — with a clean, full-shape
        # EnrichResult rather than silently doing a full ingest/rescrape instead
        # (this branch otherwise ignores request.mode entirely).
        if request.mode == 'db_to_sidecar':
            return asdict(_readonly_enrich_failure(_READONLY_DB_TO_SIDECAR_ERROR_MSG, 'error'))
        # P1 revert + reject (round-3 review 2026-07-21): readonly produce is
        # holistic (a library entry always has an NFO) — write_nfo=false is
        # rejected the same way db_to_sidecar is above, rather than threading
        # a skip-NFO flag down into resolve_ingest_plan/_produce_one (see
        # _READONLY_NO_NFO_ERROR_MSG). The frontend never sends
        # write_nfo=false, so this is zero UI impact.
        if not request.write_nfo:
            return asdict(_readonly_enrich_failure(_READONLY_NO_NFO_ERROR_MSG, 'error'))
        if not output_root:
            return asdict(_readonly_enrich_failure("未設定媒體庫輸出路徑", "error"))
        try:
            scraper_data = None
            _cand_err = None
            if action == 'rescrape' and request.source == 'javlibrary' and request.detail_url:
                scraper_data, _cand_err = _javlib_candidate_scraper_data(request)
            if action == 'rescrape' and (request.source or '').startswith('custom:') and request.detail_url:
                scraper_data, _cand_err = _custom_candidate_scraper_data(request)
            if _cand_err:
                return _cand_err
            if request.metadata is not None:
                scraper_data = dict(request.metadata)
            # TASK-109-T2: 產出核心（URI→FS 轉換到組 EnrichResult 為止）薄搬移進
            # core.readonly_producer.enrich_one_readonly；caller 只保留三個刻意
            # 缺口——javlib 預抓（上面已做）、reject guard + output_dir 解析
            # （上方已做）、縮圖失效（C4）。Codex PR review P1 修正：縮圖失效
            # 改用 after_produce 回呼注入，觸發時點回到 entry 內部 step 8/9
            # 之間（對應改前 scraper.py:528），修掉「_produce_one 成功但
            # step 10 compute_has_servable_cover 拋錯時漏 invalidate」的
            # 回歸——決定要不要失效／失效什麼仍在這裡（caller），entry 只給
            # 觸發時點；不包 try，維持在外層 try 之內、失敗即整個請求變錯誤。
            result = call_with_login_scope(manual, enrich_one_readonly,
                repo_factory=VideoRepository, ro_source=source, output_root=output_root,
                output_uri=output_uri, canonical=canonical, file_path=request.file_path,
                number=request.number, scraper_cfg=config.get("scraper", {}),
                path_mappings=path_mappings, action=action,
                scraper_data=scraper_data, scrape_source=request.source,
                javbus_lang=request.javbus_lang, write_cover=resolved_write_cover,
                overwrite_existing=request.overwrite_existing, preserve_title=request.preserve_title,
                skip_format_check=request.skip_format_check,
                first_ingest=_first_ingest_policy(config, rescrape=request.overwrite_existing is True),
                after_produce=lambda: thumbnail_cache.invalidate(canonical),
            )
            if result.success:
                _reconcile_wishlist_after_write()
            _post_ingest_after_enrich(request, canonical, result.success, action)
            return asdict(result)
        except CfChallengeRequired:
            # F-0：完整 EnrichResult 形狀 ＋ additive cf_needed/cf_source（不得回 partial dict）
            outcome = _begin_solve_for_source(request.source)
            if outcome is None:
                return asdict(_readonly_enrich_failure("enrich 處理失敗，請查閱日誌", "error"))
            return _readonly_cf_response(request.source, outcome)
        except CfTransportUnavailable:
            return _readonly_cf_response(request.source, "cf_unavailable")
        except Exception as exc:
            return _readonly_enrich_exception_response(exc)

    _check_refresh_full_overwrite_guard(request, config, path_mappings, resolved_write_cover)

    try:
        scraper_data = None
        if request.source == 'javlibrary' and request.detail_url:
            # SSRF guard：拒絕非 javlibrary origin 的 detail_url（不 fetch、不洩 URL）
            if not _is_javlibrary_url(request.detail_url):
                logger.warning("enrich_single: 拒絕非法 detail_url origin")
                return {"success": False, "error": "detail_url 來源不合法"}
            try:
                video = fetch_javlib_by_detail_url(request.detail_url, request.number)
            except CfChallengeRequired:
                t = get_cf_transport()
                if t:
                    try:
                        t.begin_solve(JAVLIBRARY_ORIGIN, 'javlibrary')
                    except Exception:
                        logger.exception("enrich_single: begin_solve 失敗，回 cf_unavailable")
                        return {"success": False, "cf_unavailable": True}
                return {"success": False, "cf_needed": True}
            except CfTransportUnavailable:
                return {"success": False, "cf_unavailable": True}
            if video is None:
                return {"success": False, "error": "javlibrary 無法取得指定版本資料"}
            # to_legacy_dict 省略 _summary/_rating 內部 carrier；補回以對齊既有 javlibrary
            # 重刮的 NFO 輸出（search_jav 走 internal_nfo_carriers 注入同組，PR #89 Codex P2）
            scraper_data = video.to_legacy_dict()
            scraper_data.update(internal_nfo_carriers(video))
        if (request.source or '').startswith('custom:') and request.detail_url:
            scraper_data, _cand_err = _custom_candidate_scraper_data(request)
            if _cand_err:
                return _cand_err
        if request.metadata is not None:
            scraper_data = _clean_metadata_for_scraper_data(request.metadata)
        result = call_with_login_scope(manual, enrich_single,
            file_path=request.file_path,
            number=request.number,
            mode=request.mode,
            write_nfo=request.write_nfo,
            write_cover=resolved_write_cover,
            write_extrafanart=request.write_extrafanart,
            overwrite_existing=request.overwrite_existing,
            external_manager=config.get("scraper", {}).get("external_manager", "off"), nfo_title_format=config.get("scraper", {}).get("nfo_title_format", '[{num}]{title}'),
            source=request.source,
            javbus_lang=request.javbus_lang,
            scraper_data=scraper_data,
            path_mappings=path_mappings, preserve_title=request.preserve_title,
            skip_format_check=request.skip_format_check,
            first_ingest=_first_ingest_policy(config, rescrape=request.overwrite_existing is True),
        )
        # feature/71 T8: 換封面成功 → 失效舊縮圖（下次進畫面時重生，CD-9 / spec 2.A.7）。
        # request.file_path 已是 DB 的 file:/// URI（前端送 currentLightboxVideo.path /
        # missing-check items / rescrape，皆 DB v.path）。縮圖 canonical key = v.path 原字串
        # hash（generate/serve 同源），故 invalidate 必須用同一 URI 原值——用冪等
        # coerce_to_file_uri（已是 URI 就原樣回），不可再套 to_file_uri 造成 file:///file:///
        # double-encode 砍錯 hash（PR #60 Codex P2）。
        if result.success:
            thumbnail_cache.invalidate(coerce_to_file_uri(request.file_path))  # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
            _reconcile_wishlist_after_write()
        # 掛勾的鍵必須與 enricher 寫 DB 的鍵同源（core/enricher.py:585，不套 path_mappings）
        _post_ingest_after_enrich(request, to_file_uri(uri_to_fs_path(request.file_path)), result.success)  # db-ns-ok: DB round-trip value, no reverse mapping applied  # uri-no-reverse: DB key must stay in DB's stored namespace
        return asdict(result)
    except CfChallengeRequired:
        outcome = _begin_solve_for_source(request.source)
        if outcome is None:
            return {"success": False, "error": "enrich 處理失敗，請查閱日誌"}
        if outcome == "cf_unavailable":
            return {"success": False, "cf_unavailable": True}
        return {"success": False, "cf_needed": True, "cf_source": request.source}
    except CfTransportUnavailable:
        return {"success": False, "cf_unavailable": True}
    except Exception:
        logger.exception("enrich_single_endpoint 失敗")
        return {"success": False, "error": "enrich 處理失敗，請查閱日誌"}


class FetchSamplesRequest(BaseModel):
    file_path: str
    number: str


@router.post("/scraper/fetch-samples")
def fetch_samples_endpoint(req: FetchSamplesRequest, manual: ManualParam = False) -> dict:
    config = load_config()
    # TASK-91-T3：站台5 outer to_file_uri 補傳 path_mappings（inner uri_to_fs_path 維持不變，
    # 見 TASK-91-T3.md 站台5 inner/outer 分析結論）。
    path_mappings = config.get("gallery", {}).get("path_mappings", {})

    # TASK-104-T3 (CD-104-5)：唯讀來源片改道 output_dir，僅補劇照（samples_only）。
    # 不走 resolve_ingest_plan——它會強制清空 sample_images（ingest/rescrape 皆不含
    # 劇照），故直接用 search_jav 取劇照 URL 列表。None → 非唯讀，落到下方既有
    # multi-video guard + fetch_samples_only 路徑（byte-identical）。
    canonical = coerce_to_file_uri(req.file_path, path_mappings)  # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
    owning = resolve_owning_output_root(canonical, config)
    if owning is not None:
        source, output_root, output_uri = owning
        # Codex PR#113 one-pass alignment (2026-07-21): mirror core.enricher.
        # fetch_samples_only's own EnrichResult field-for-field — nfo_written/
        # cover_written are always False here (samples-only never touches NFO or
        # cover), fields_filled is always [] (no metadata merge happens).
        if not output_root:
            return asdict(_readonly_enrich_failure("未設定媒體庫輸出路徑", "error"))
        try:
            trace = {}
            meta = call_with_login_scope(manual, search_jav_first_with, req.number, lambda c: bool(c.get("sample_images")), trace=trace)
            # 找不到任何資料卡時帶 lookup 分流（unreachable／empty／unknown）；
            # 拿到資料但沒有任何劇照網址時回 success=True、reason='not_found'。
            if not meta:
                return asdict(_readonly_enrich_failure(f"找不到 {req.number} 的資料", lookup=trace.get("lookup")))
            if not meta.get("sample_images"):
                return asdict(enrich_success(
                    nfo_written=False, cover_written=False,
                    extrafanart_written=0, fields_filled=[],
                    source_used=meta.get('source', ''),
                    reason='not_found',
                ))
            fs_path = uri_to_local_fs_path(req.file_path, path_mappings)
            repo = VideoRepository()
            existing = repo.get_by_path(canonical)
            file_info = {
                "path": fs_path,
                "size": existing.size_bytes if existing else os.path.getsize(fs_path),
                "mtime": existing.mtime if existing else os.path.getmtime(fs_path),
            }
            # P2 review (2026-07-21): report the ACTUALLY-downloaded count, not the
            # requested one — `len(meta["sample_images"])` used to be returned
            # verbatim regardless of how many downloads actually succeeded, so a
            # partial/total download failure still reported full success.
            # `assets['sample_fs']` (from _produce_one's new (movie_dir, assets)
            # return) only contains the files `_write_movie_assets` actually wrote
            # — the same source `_upsert_db` uses to (conditionally) update
            # sample_images, so this count and the DB state can never disagree.
            _, assets = _produce_one(
                repo, source, config.get("scraper", {}), file_info=file_info,
                meta=meta, cover_strategy=('none',), assets_mode='samples_only',
                existing=existing, output_root=output_root, output_uri=output_uri,
                allocated_this_run=set(), path_mappings=path_mappings,
            )
            written = len(assets.get('sample_fs', []))
            return asdict(enrich_success(
                nfo_written=False, cover_written=False,
                extrafanart_written=written, fields_filled=[],
                source_used=meta.get('source', ''),
                reason='error' if written == 0 else None,
            ))
        except Exception:
            logger.exception("fetch_samples_endpoint readonly 改道失敗")
            # 端點最外層例外維持 reason=None、lookup=None。
            return asdict(_readonly_enrich_failure("fetch_samples 處理失敗，請查閱日誌"))

    try:
        fs_path = uri_to_local_fs_path(req.file_path, path_mappings)
        check = check_db_folder(VideoRepository(), fs_path, path_mappings)
    except Exception:
        logger.exception("fetch_samples_endpoint 資料夾檢查失敗")
        return {"success": False, "error": "fetch_samples 處理失敗，請查閱日誌"}
    if not check.ok:
        return {"success": False, "error": "multi_video_folder", "count": len(check.rows), "extrafanart_written": 0}

    try:
        result = call_with_login_scope(manual, fetch_samples_only,
            file_path=req.file_path,
            number=req.number,
            path_mappings=path_mappings,
        )
        return asdict(result)
    except Exception:
        logger.exception("fetch_samples_endpoint 失敗")
        return {"success": False, "error": "fetch_samples 處理失敗，請查閱日誌"}


def _emit_batch_enrich_done(success_count, failed_count, errors):
    reasons = list(dict.fromkeys(error for error in errors if error and error.startswith("無法寫入")))[:2]
    if failed_count > 0:
        suffix = f"（{'；'.join(reasons)}）" if reasons else ""
        _emit_notif("warn", "notif.batch_enrich_done_with_errors",
                    message=f"補完 {success_count} 部，{failed_count} 部失敗{suffix}", task_type="batch_enrich")
    else:
        _emit_notif("success", "notif.batch_enrich_done",
                    message=f"補完 {success_count} 部", task_type="batch_enrich")


def _batch_item_source(requested: str) -> str:
    if requested.startswith('custom:') or requested == "auto" or validate_source_id(requested):
        return requested
    return "auto"


def _batch_dmm_numbers(items, request) -> List[str]:
    if request.mode == 'db_to_sidecar':
        return []
    numbers: List[str] = []
    for item in items:
        if _batch_item_source(item.source or request.source or "auto") != "auto":
            continue
        numbers.append(item.number)
    return numbers


def _context_with_dmm(outcomes) -> contextvars.Context:
    with dmm_prefetched.bound(outcomes):
        return contextvars.copy_context()


async def _hold_batch_stream(stream, remaining):
    with busy_gate.batch_hold("enrich", remaining):
        async for chunk in stream:
            yield chunk


@router.post("/batch-enrich")
async def batch_enrich_endpoint(request: BatchEnrichRequest):
    """批次 enrich — SSE streaming，最多 20 筆，按 file_path 去重"""
    if len(request.items) > 20:
        raise HTTPException(status_code=422, detail="items 上限為 20 筆")

    config = await asyncio.to_thread(load_config)

    # 90c-T1 唯讀 guard（async-safe）：config 已於上方 to_thread 載入，這裡從既載入的
    # config 算一次唯讀前綴集（純比對、無 I/O），逐項用 is_path_readonly 純比對——不可在
    # async event loop 上裸呼叫含 load_config 的 _readonly_source_error（async-offload 守衛）。
    _ro_gallery = config.get("gallery", {})
    _ro_mappings = _ro_gallery.get("path_mappings", {})
    _ro_prefixes = readonly_source_prefixes(_ro_gallery, _ro_mappings)
    _ro_writable = writable_source_prefixes(_ro_gallery, _ro_mappings)

    # 去重（按 file_path）
    seen_paths: set = set()
    deduped_items = []
    for item in request.items:
        if item.file_path not in seen_paths:
            seen_paths.add(item.file_path)
            deduped_items.append(item)

    total = len(deduped_items)

    async def event_generator():
        write_errors: list = []
        success_count = 0
        failed_count = 0
        # 53b-T3: 補完開始通知
        _emit_notif(
            "info", "notif.batch_enrich_started",
            message=f"共 {total} 部",
            task_type="batch_enrich",
        )
        # scraper cache：只對 refresh_full 生效（100% 需要 scraper data）
        # fill_missing 由 enrich_single 內部判斷是否需要打外站，不 pre-fetch
        # value 為 dict（成功）或 {}（search_jav 回 None，負向 cache）
        scraper_cache: dict = {}

        try:
            dmm = await asyncio.get_running_loop().run_in_executor(None, contextvars.copy_context().run, prefetch_dmm, _batch_dmm_numbers(deduped_items, request))
            for idx, item in enumerate(deduped_items, start=1):
                requested_source = item.source or request.source or "auto"
                effective_source = _batch_item_source(requested_source)
                _custom_refused = effective_source.startswith('custom:')
                if effective_source != requested_source:
                    logger.warning("batch_enrich: 未知 source %r（number=%s），退回 'auto'", requested_source, item.number)
                effective_lang = item.javbus_lang or request.javbus_lang

                # progress 事件
                yield f"data: {json.dumps({'type': 'progress', 'current': idx, 'total': total, 'number': item.number})}\n\n"

                if _custom_refused:
                    # spec §8：自訂來源不參與批次補完（含已驗收已啟用者）；純字串判斷，不抓取不寫入
                    failed_count += 1
                    yield f"data: {json.dumps({'type': 'result-item', 'number': item.number, 'file_path': item.file_path, 'success': False, 'error': '自訂來源不參與批次補完，請改用單片重刮', 'reason': 'error'})}\n\n"
                    continue

                # TASK-104-T3 (CD-104-5)：唯讀項不再拒絕，改道 output_dir（action 固定
                # 'ingest'——batch 語意是補缺、非撞號選版；撞號選版走單片 enrich-single
                # gear rescrape，見 CD-104-5 P1-b）。混合批中可寫項照常 enrich，整批不中斷
                # （spec-90 §90b(iii) 驗收 2）。`_produce_one`/`resolve_ingest_plan` 是阻塞
                # I/O（寫檔、可能刮網）→ 須比照既有 :557-574 offload 慣例包進
                # run_in_executor，不可在 event loop 上裸呼叫（async-offload 守衛）。
                # item/canonical 用預設參數綁定，避免 for-loop 變數 late-binding
                # （同既有 :559 lambda 慣例）。
                # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
                canonical = coerce_to_file_uri(item.file_path, _ro_mappings)
                if is_path_readonly(canonical, _ro_prefixes, _ro_writable):
                    @busy_gate.registered("enrich", ("error", "生成失敗"))
                    def _do_readonly(itm=item, uri=canonical, es=effective_source, el=effective_lang):
                        # P2 review round 3 (FIX#4): same db_to_sidecar rejection as
                        # enrich_single_endpoint's readonly branch (see that branch's
                        # comment) — placed before resolve_owning_output_root so it
                        # short-circuits regardless of output_dir configuration.
                        # BatchEnrichRequest has no per-item mode override, so this
                        # is checked once against the whole-batch `request.mode`.
                        if request.mode == 'db_to_sidecar':
                            return ('db_to_sidecar', _READONLY_DB_TO_SIDECAR_ERROR_MSG)
                        # P1 revert + reject (round-3 review 2026-07-21): same
                        # write_nfo=false rejection as enrich_single_endpoint's
                        # readonly branch (see _READONLY_NO_NFO_ERROR_MSG) — readonly
                        # produce is holistic, no per-item override exists.
                        if not request.write_nfo:
                            return ('no_nfo', _READONLY_NO_NFO_ERROR_MSG)
                        owning = resolve_owning_output_root(uri, config)
                        if owning is None:
                            return ('skip', None)  # 理論不達（上面 is_path_readonly 已判真）
                        ro_source, out_root, out_uri = owning
                        if not out_root:
                            return ('error', "未設定媒體庫輸出路徑")
                        # TASK-109-T3: 產出核心（URI→FS 轉換到組 EnrichResult 為止）薄搬移進
                        # core.readonly_producer.enrich_one_readonly；closure 只保留三個刻意
                        # 缺口——reject guard + output_dir 解析（上方已做，C3）、javlib 預抓
                        # （batch 語意固定補缺，scraper_data=None，C1）、縮圖失效（async 段
                        # thumbnail_cache.invalidate，C4，留 caller）。除了 `enrich_one_readonly`
                        # 產出核心本身那一步（entry 內部 `_produce_one` 窄 try）之外的任何例外
                        # （resolve_ingest_plan／repo_factory()／_readonly_stub_not_found 等）
                        # 一律穿透，不在此捕捉（CD-109-8 C2 typed 邊界）。
                        # 刻意不傳 after_produce（Codex PR review P1）：batch 改前就是「先算完
                        # has_servable_cover 才 invalidate」，本來就沒有單片那個回歸；batch 的
                        # invalidate 留在下方 async 段、自帶 try/except（PR#114 P2 防
                        # success+failed 雙記），與 after_produce 的觸發時點無關，不要動它。
                        # focal_before_cover_recheck=True（pre-merge Phase 1 codex 5.6-terra
                        # P2）：batch 改前的既有順序是 focal 排程先於最終封面重讀
                        # （scraper.py:899-938，改前 main 67ebb620），與單片相反（單片
                        # compute 先，見 entry docstring 該參數段）。不傳＝預設 False 會悄悄
                        # 套用單片順序，翻轉這條既有行為——顯式傳 True 找回來。
                        try:
                            result = enrich_one_readonly(
                                repo_factory=VideoRepository, ro_source=ro_source, output_root=out_root,
                                output_uri=out_uri, canonical=uri, file_path=itm.file_path,
                                number=itm.number, scraper_cfg=config.get("scraper", {}),
                                path_mappings=_ro_mappings, action='ingest',
                                scraper_data=None, scrape_source=es, javbus_lang=el,
                                write_cover=request.write_cover, overwrite_existing=request.overwrite_existing,
                                focal_before_cover_recheck=True, first_ingest=_first_ingest_policy(config),
                            )
                        except ReadonlyProduceError:
                            logger.exception("batch_enrich readonly item %s 失敗", itm.number)
                            return ('error', "生成失敗")
                        if not result.success:
                            # 唯一可能回 success=False 的情況是 entry 內的 not-found 分支
                            # （resolve_ingest_plan 找不到可用番號資料）；result.error 即
                            # entry 回的 "找不到可用的番號資料"，與改前 :792 逐字相同。
                            return ('no_scrape', result.error)
                        return ('ok', result)

                    try:
                        loop = asyncio.get_running_loop()
                        _ro_ctx = _context_with_dmm(dmm.outcomes)
                        status, payload = await loop.run_in_executor(None, _ro_ctx.run, _do_readonly)
                        if status == 'ok':
                            # CD-147b-5／147b-T4：與可寫同形——fill_missing 才套四項判準；
                            # 其他 mode 維持 success（refresh_full 可能只更新 DB）。⚠️ 前端
                            # didEnrichSomething() 沒有這道 mode 閘，多出 refresh_full 呼叫端時兩邊一起補。
                            # 今天 fill_missing 零行為變化（readonly nfo_written=True 無條件）；縮圖失效仍掛 ok。
                            if request.mode != "fill_missing" or did_enrich_something(payload):
                                success_count += 1
                            else:
                                failed_count += 1
                            # PR#114 P2: 縮圖失效是 best-effort cleanup（檔案 unlink 可拋
                            # OSError）——失敗不可讓外層 except 捕獲，否則同一成功項會
                            # success+failed 雙記、done 匯總 success+failed > total（誤報
                            # 成失敗）。故各自 try/except 吞掉，不影響主結果。
                            try:
                                thumbnail_cache.invalidate(canonical)
                            except Exception:
                                logger.warning(
                                    "batch_enrich item %s 縮圖失效失敗（不影響結果）",
                                    item.number, exc_info=True,
                                )
                            # feature/109 T3: closure 呼叫的共用入口
                            # `enrich_one_readonly` 已回傳完整的 `EnrichResult`（payload
                            # 本身），不再需要在此手動重建 enrich_success(...)——直接
                            # asdict(payload) 即與改前逐欄位相同（nfo_written=True
                            # unconditionally、has_servable_cover 由入口內部最終 DB
                            # 重讀+磁碟複驗算出、reason 沿用 core/enricher.py 的
                            # 'hit'/'no_cover' 語意，state-batch.js _resolveCardStatus
                            # 讀到的形狀不變）。
                            result_item = {
                                'type': 'result-item', 'number': item.number, 'file_path': item.file_path,
                                **asdict(payload),
                            }
                            yield f"data: {json.dumps(result_item)}\n\n"
                        else:
                            failed_count += 1
                            # P2 review round 3 (FIX#5): canonicalize `reason` — only
                            # 'hit'/'no_cover'/'not_found'/'error' are ever emitted, never
                            # a raw internal status string. 'no_scrape' → 'not_found'
                            # (mirrors core.enricher's own not_found reason value for the
                            # same "couldn't find any data" condition — Codex PR#113
                            # one-pass alignment); every other non-'ok' status ('error',
                            # 'db_to_sidecar' [FIX#4], and the theoretically-unreachable
                            # 'skip') collapses to 'error' — previously `reason = status`
                            # would have leaked 'skip' verbatim if that dead path were
                            # ever somehow hit.
                            reason = 'not_found' if status == 'no_scrape' else 'error'
                            result_item = {
                                'type': 'result-item', 'number': item.number, 'file_path': item.file_path,
                                **asdict(_readonly_enrich_failure(payload or '生成失敗', reason)),
                            }
                            yield f"data: {json.dumps(result_item)}\n\n"
                    except Exception:
                        # TASK-105-T9（BUG，PR#113 round 8 Codex thread `Sn2qv`）：唯讀分支
                        # 補齊與可寫路徑同層的 per-item 隔離——這層 except 不是多餘的第二層
                        # try，是專門補這個洞的。feature/109 T3：closure 內的邊界現在是
                        # `except ReadonlyProduceError`（只認 enrich_one_readonly 產出步驟
                        # 失敗 → 回「生成失敗」）；除此之外的任何 in-executor 例外（含入口
                        # 內前段的 resolve_ingest_plan 等）一律穿透 closure、經 await 重拋，
                        # 落到這層——把該唯讀項隔離成一筆失敗結果項，同批其他項照常完成。
                        # except Exception（非 BaseException）：asyncio.CancelledError
                        # 需正確上傳，不得被吞成假失敗項。
                        logger.exception("batch_enrich readonly item %s 失敗", item.number)
                        failed_count += 1
                        result_item = {
                            'type': 'result-item', 'number': item.number, 'file_path': item.file_path,
                            **asdict(_readonly_enrich_failure("enrich 處理失敗，請查閱日誌", 'error')),
                        }
                        yield f"data: {json.dumps(result_item)}\n\n"
                    continue

                try:
                    loop = asyncio.get_running_loop()
                    _mode = _enrich_dispatch(request.mode, item.category)

                    # scraper cache（只對 refresh_full pre-fetch）
                    cached_data = None
                    if request.mode == "refresh_full":
                        cache_key = (item.number.upper(), effective_source, effective_lang)
                        if cache_key not in scraper_cache:
                            _pf_ctx = _context_with_dmm(dmm.outcomes)
                            _prefetch = functools.partial(
                                search_jav, item.number, source=effective_source, javbus_lang=effective_lang, first_hit=True,
                            )
                            fetched = await loop.run_in_executor(None, _pf_ctx.run, _prefetch)
                            # 負向 cache：search_jav 回 None → 存 {}（空 dict falsy）
                            # enrich_single 收到 {} 時 `is None` 為 False（不再搜），
                            # `not scraper_data` 為 True（回錯誤）
                            scraper_cache[cache_key] = fetched if fetched else {}
                        cached_data = scraper_cache[cache_key]

                    _en_ctx = _context_with_dmm(dmm.outcomes)
                    _enrich = functools.partial(
                        busy_gate.registered("enrich", _readonly_enrich_failure("App 正在關閉", "error"))(enrich_single),
                        file_path=item.file_path,
                        number=item.number,
                        mode=_mode,
                        write_nfo=request.write_nfo,
                        write_cover=request.write_cover,
                        write_extrafanart=request.write_extrafanart,
                        overwrite_existing=request.overwrite_existing,
                        external_manager=config.get("scraper", {}).get("external_manager", "off"), nfo_title_format=config.get("scraper", {}).get("nfo_title_format", '[{num}]{title}'),
                        source=effective_source if effective_source != "auto" else None,
                        javbus_lang=effective_lang,
                        scraper_data=cached_data,
                        path_mappings=_ro_mappings, first_ingest=_first_ingest_policy(config),
                    )
                    result = await loop.run_in_executor(None, _en_ctx.run, _enrich)
                    result_dict = asdict(result)
                    if result.success:
                        # CD-147b-5／147b-T4：fill_missing 才套四項判準（與前端 didEnrichSomething
                        # 同步；⚠️ 前端沒有這道 mode 閘，多出 refresh_full 呼叫端時兩邊一起補）；
                        # 其他 mode 維持 result.success（refresh_full 可能只更新 DB）。縮圖失效仍掛之。
                        if request.mode != "fill_missing" or did_enrich_something(result):
                            success_count += 1
                        else:
                            failed_count += 1
                        # feature/71 T8: 換封面成功 → 失效舊縮圖（廉價同步 unlink，不需 offload）。
                        # item.file_path 已是 DB file:/// URI → 冪等 coerce，不可 double-encode
                        # （同 enrich-single，PR #60 Codex P2）。
                        # PR#114 P2: unlink 可拋 OSError → best-effort try/except 吞掉，避免被
                        # 外層 except 捕獲導致同一成功項 success+failed 雙記 + 誤報失敗。
                        try:
                            thumbnail_cache.invalidate(coerce_to_file_uri(item.file_path))  # uri-no-reverse: coerce_to_file_uri forward URI build, D2 complement
                        except Exception:
                            logger.warning(
                                "batch_enrich item %s 縮圖失效失敗（不影響結果）",
                                item.number, exc_info=True,
                            )
                    else:
                        failed_count += 1
                        write_errors.append(result.error)
                    yield f"data: {json.dumps({'type': 'result-item', 'number': item.number, 'file_path': item.file_path, **result_dict})}\n\n"
                except Exception:
                    logger.exception("batch_enrich item %s 失敗", item.number)
                    failed_count += 1
                    yield f"data: {json.dumps({'type': 'result-item', 'number': item.number, 'file_path': item.file_path, 'success': False, 'error': 'enrich 處理失敗，請查閱日誌', 'reason': 'error'})}\n\n"

            yield f"data: {json.dumps({'type': 'done', 'summary': {'total': total, 'success': success_count, 'failed': failed_count}})}\n\n"
            # 53b-T3: 補完完成通知
            _emit_batch_enrich_done(success_count, failed_count, write_errors)
        except Exception:
            logger.exception("[notif] batch_enrich 失敗")
            _emit_notif(
                "error", "notif.batch_enrich_failed",
                message="批次補完中斷，請查閱日誌",
                task_type="batch_enrich",
            )
            raise

    return StreamingResponse(_hold_batch_stream(event_generator(), request.batch_remaining), media_type="text/event-stream")
