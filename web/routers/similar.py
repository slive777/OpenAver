"""
web/routers/similar.py
GET /api/similar-covers 端點（57b-T2）。

兩個端點：
- GET /api/similar-covers/by-number/{number}  ← 必須在前（防路由衝突）
- GET /api/similar-covers/{video_id}

v0.8.7 rule-based ranker 取代 v0.8.6 CLIP embedding。
API response shape 完全不變（CD-57b-5）。
"""
from __future__ import annotations

import os
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query

from core.ai_services.embedding_cache import EmbeddingMatrixCache
from core.ai_services.similar_state import format_similar_model_id, fusion_vectors
from core.config import load_config
from core.cover_attributes import is_vr_row
from core.cover_signature import cover_version_suffix
from core.database import VideoRepository
from core.logger import get_logger
from core.path_utils import uri_to_local_fs_path
from core.similar.ranker_cache import SimilarRankerCache
from core.version_group import (
    group_number,
    member_paths,
    resolve_works_bulk,
    work_best_rating,
    work_key_of_row,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["similar"])


def _dedupe_by_work(videos: list, target, path_mappings: dict) -> list:
    target_num = (target.number or "").strip().upper()
    seen: set = set()
    kept: list = []
    for v in videos:
        if target_num and (v.number or "").strip().upper() == target_num:
            continue
        key = work_key_of_row(v, uri_to_local_fs_path(v.path, path_mappings))
        if key in seen:
            continue
        seen.add(key)
        kept.append(v)
    return kept


def _dedupe_resolved(repo, videos: list, target, path_mappings: dict, limit: int) -> tuple[list, dict]:
    """依分批解析後的作品成員路徑二次去重，並排除與目標同作品的候選（CD-9）。"""
    first_batch = videos[:limit]
    works = resolve_works_bulk(repo, [target.path] + [v.path for v in first_batch], path_mappings)
    target_work = works.get(target.path)
    seen_paths = set(member_paths(target_work)) if target_work is not None else {target.path}
    kept: list = []
    for start in range(0, len(videos), limit):
        batch = first_batch if start == 0 else videos[start:start + limit]
        if start > 0:
            works.update(resolve_works_bulk(repo, [v.path for v in batch], path_mappings))
        for v in batch:
            work = works.get(v.path)
            if v.path in seen_paths:
                continue
            kept.append(v)
            seen_paths.update(member_paths(work) if work is not None else {v.path})
            if len(kept) >= limit:
                return kept, works
    return kept, works


def _build_cover_url(video, enabled: bool = False, path_mappings: dict = None, cover_sig=None) -> str:
    """組封面 url（feature/71 T4）。

    - enabled  → /api/gallery/thumb?path=<quote(video.path)>（thumb key = video path，非 cover）。
    - disabled → 維持現狀 /api/gallery/image?path=<quote(uri_to_local_fs_path(video.cover_path, path_mappings))>（字節不變）。
    邊界：video.cover_path 為空字串 / None → 回傳空字串（enabled/disabled 皆然，無 cover 不發 thumb url）。
    """
    if not video.cover_path:
        return ""
    if enabled:
        return f"/api/gallery/thumb?path={quote(video.path, safe='')}"
    local_path = uri_to_local_fs_path(video.cover_path, path_mappings)
    return f"/api/gallery/image?path={quote(local_path, safe='')}" + cover_version_suffix(cover_sig)


def _build_cover_full_url(video, path_mappings: dict = None, cover_sig=None) -> str:
    """組封面原圖 url（71c）。

    恆原圖（不受 thumbnail_cache_enabled 影響），鏡像 showcase._serialize_video 中 cover_full_url 的邏輯。
    供 燈箱 blur-up .lb-full overlay 使用；similar slip-through 路徑不帶此欄會讓 .lb-full 卡 opacity:0。
    """
    if not video.cover_path:
        return ""
    local_path = uri_to_local_fs_path(video.cover_path, path_mappings)
    return f"/api/gallery/image?path={quote(local_path, safe='')}" + cover_version_suffix(cover_sig)


def _filename_of(video, path_mappings: dict) -> str:
    return os.path.basename(uri_to_local_fs_path(video.path, path_mappings))


def _kind_accept(kind: str | None, path_mappings: dict):
    """帶 kind 時回傳 accept；缺省 None＝今天行為一字不變。"""
    if kind is None:
        return None

    def accept(v) -> bool:
        is_vr = is_vr_row(v, _filename_of(v, path_mappings))
        return is_vr if kind == "vr" else (not is_vr)

    return accept


def _work_path_and_rating(work, fallback_video) -> tuple[str, int]:
    """候選列所屬版本的第一段路徑＋作品層 best 評分；找不到版本才退列值。

    為何不用 versions[0]：同夾同番號一般版／VR 會排進同一 Work，versions[0]
    只反映排序（字幕／解析度／mtime），點 VR 封面卻可能播到一般版。
    """
    if work is None:
        return fallback_video.path, fallback_video.user_rating or 0
    path = fallback_video.path
    for version in work.versions:
        if any(getattr(m, "path", None) == fallback_video.path for m in version.members):
            path = version.members[0].path
            break
    work_rating = work_best_rating(work)
    return path, work_rating


def _compute_similar_covers(
    video_id: int,
    limit: int,
    kind: Literal["vr", "flat"] | None = None,
) -> dict:
    """核心業務邏輯：根據 video_id 取 target，呼叫 ranker 取得相似影片，組裝 response。

    Args:
        video_id: 目標影片 id
        limit: 回傳結果數量上限
        kind: 片種限縮；缺省＝今天行為（fetch_k=min(limit*3,150)、無 accept）

    Returns:
        符合 v0.8.6 response shape 的 dict

    Raises:
        HTTPException 404: target 不存在
    """
    repo = VideoRepository()
    target = repo.get_by_id(video_id)
    if target is None:
        raise HTTPException(status_code=404, detail="找不到影片")

    # CD-186-14：融合向量要在 rank 前取；設定提前載入（同一物件沿用）
    config = load_config()
    vectors = fusion_vectors(config)
    fused = vectors is not None and target.id in vectors

    gallery_config = config.get('gallery', {})
    path_mappings = gallery_config.get('path_mappings', {})

    ranker = SimilarRankerCache.get()
    # 帶 kind：VR 多段片需更大候選池才能補滿 12 部作品
    fetch_k = 150 if kind is not None else min(limit * 3, 150)
    accept = _kind_accept(kind, path_mappings)
    results_videos = ranker.rank(target, top_k=fetch_k, vectors=vectors, accept=accept)

    # feature/71 T4：讀一次 thumbnail_cache flag，套用於 query_video + 每個 result
    enabled = config.get('thumbnail_cache_enabled', False)

    results_videos = _dedupe_by_work(results_videos, target, path_mappings)
    # 作品層代表路徑／評分與二次去重：分批 resolve（一般情況只查第一批，留滿即停）
    results_videos, works = _dedupe_resolved(repo, results_videos, target, path_mappings, limit)

    sig_of = repo.get_cover_sig_map().get

    # Codex PR#105 P2 修復：ranker.rank() 可能回 SimilarRankerCache 快取的 Video 物件（非
    # fresh DB row）。update_auto_focal()/update_manual_focal() 刻意不 invalidate 整個 ranker
    # cache（焦點/裁切模式是純顯示欄位、不影響排序特徵，比照 upsert/delete invalidate 代價
    # 不對稱），改為此處批次 fresh 覆蓋，避免卡片顯示 stale 焦點/裁切模式。
    focal_crop_map = repo.get_focal_crop_map([v.path for v in results_videos])

    index_model = None
    if fused:
        from core.database import EmbeddingRepository
        index_model = EmbeddingRepository().get_index_state().get("model")

    results = []
    for v in results_videos:
        fresh_auto_focal, fresh_crop_mode = focal_crop_map.get(v.path, (v.auto_focal, v.crop_mode))
        work = works.get(v.path)
        work_path, work_rating = _work_path_and_rating(work, v)
        number = v.number
        if work is not None:
            version = next(
                (ver for ver in work.versions if any(getattr(m, "path", None) == v.path for m in ver.members)),
                None,
            )
            if version is not None:
                number = group_number(version) or v.number
        results.append({
            "video_id": v.id,
            "number": number,
            "title": v.title,
            "cover_path": v.cover_path,
            "cover_url": _build_cover_url(v, enabled, path_mappings, sig_of(v.path)),
            "cover_full_url": _build_cover_full_url(v, path_mappings, sig_of(v.path)),  # 71c：恆原圖，供燈箱 blur-up .lb-full overlay
            "cosine_score": ranker._score(target, v),
            "penalty_applied": False,  # rule-based 無 penalty 概念，保留 key 為 fixture 相容
            "actresses": v.actresses if isinstance(v.actresses, list) else [],
            "auto_focal": fresh_auto_focal,  # 98b：canonical "x,y" 4dp 或 ''（query_video 卡刻意不加）；P2 修復：fresh 覆蓋
            "crop_mode": fresh_crop_mode,    # 98b：'auto' | 'default'；P2 修復：fresh 覆蓋
            "path": work_path,
            "user_rating": work_rating,
            "is_vr": is_vr_row(v, _filename_of(v, path_mappings)),
        })

    return {
        "video_id": video_id,
        "model_id": format_similar_model_id(index_model, fused=fused),
        "query_video": {
            "video_id": target.id,
            "number": target.number,
            "title": target.title,
            "cover_url": _build_cover_url(target, enabled, path_mappings, sig_of(target.path)),
        },
        "results": results,
    }


# by-number 端點必須在 {video_id} 之前定義（防 FastAPI 路由衝突）
@router.get("/similar-covers/by-number/{number}")
def get_similar_covers_by_number(
    number: str,
    limit: int = Query(default=12, ge=1, le=50),
    kind: Literal["vr", "flat"] | None = Query(default=None),
) -> dict:
    """GET /api/similar-covers/by-number/{number}

    根據番號查詢相似影片。番號大小寫不敏感。

    Returns:
        200: v0.8.6 response shape
        404: 查無番號
    """
    repo = VideoRepository()
    video = repo.get_by_number(number)
    if video is None:
        raise HTTPException(status_code=404, detail="找不到影片")
    return _compute_similar_covers(video.id, limit, kind=kind)


@router.get("/similar-covers/{video_id}")
def get_similar_covers_by_id(
    video_id: int,
    limit: int = Query(default=12, ge=1, le=50),
    kind: Literal["vr", "flat"] | None = Query(default=None),
) -> dict:
    """GET /api/similar-covers/{video_id}

    根據影片 id 查詢相似影片。

    Returns:
        200: v0.8.6 response shape
        404: 查無 video_id
    """
    return _compute_similar_covers(video_id, limit, kind=kind)


@router.get("/similar/warmup")
def warmup_similar_ranker() -> dict:
    """GET /api/similar/warmup — 57e hotfix。

    Showcase 頁 mount 時 fire-and-forget 呼叫；觸發 SimilarRankerCache 首次 lazy build，
    讓用戶之後點 magic icon 時不再吃 cold-start 延遲（6000-video DB 上 50-150ms）。
    與 magic icon 首次點擊 race 配合（client 端 openSimilarMode 序列化修法）：
    warm-up 命中 → A 的 await 變 ~10ms invisible；warm-up 來不及 → A 仍正確（只是慢）。
    """
    SimilarRankerCache.get()
    config = load_config()
    vectors = fusion_vectors(config)
    if vectors is None:
        boosted_numbers: list[str] = []
    else:
        from core.database import EmbeddingRepository
        state = EmbeddingRepository().get_index_state()
        boosted_numbers = EmbeddingMatrixCache.boosted_numbers(
            state["model"], state["dim"],
        )
    return {"ok": True, "boosted_numbers": boosted_numbers}
