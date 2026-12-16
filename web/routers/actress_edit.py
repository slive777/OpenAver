"""
女優手改欄位／別名 API Router — /api/actresses/{name}/fields|aliases
"""

import asyncio
import functools

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from core import actress_edit as actress_edit_core
from core.database import ActressRepository, init_db
from core.logger import get_logger
from web.routers.actress import (
    _actress_to_response,  # noqa: PLC2701 — 單卡回應形狀必須與 GET/AI 提交同一份（含 V(N) 別名）；公開再包一層會多一份組裝邏輯
    check_actress_fields,
    normalize_actress_fields,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/actresses", tags=["actresses"])

_EDITABLE_FIELDS = frozenset({
    "name_en", "birth", "height", "cup", "bust", "waist", "hip",
    "hometown", "hobby", "nickname", "blog_url", "official_url",
})


def _write_actress_fields(name: str, fields: dict):
    """同步：驗證存在 → update_fields → 重讀。回 (actress|None, error_code|None)。"""
    init_db()
    repo = ActressRepository()
    if repo.get_by_name(name) is None:
        return None, "not_found"
    ok = repo.update_fields(name, fields)
    if not ok:
        return None, "not_found"
    return repo.get_by_name(name), None


@router.post("/{name}/fields")
async def edit_actress_fields(name: str, payload: dict):
    """手改純量欄位；驗證全過才寫；不改 primary_text_source。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=400, content={"error": "empty"})
        if not payload:
            return JSONResponse(status_code=400, content={"error": "empty"})

        for k in payload:
            if k not in _EDITABLE_FIELDS:
                return JSONResponse(
                    status_code=400,
                    content={"error": "invalid_field", "field": k, "reason": "unknown_field"},
                )

        fields = dict(payload)
        err = check_actress_fields(fields, strict_urls=True)
        if err is not None:
            field, reason = err
            return JSONResponse(
                status_code=400,
                content={"error": "invalid_field", "field": field, "reason": reason},
            )

        fields = normalize_actress_fields(fields)

        try:
            actress, code = await asyncio.to_thread(_write_actress_fields, name, fields)
        except Exception:
            logger.exception("[actress_edit] 寫入失敗 name=%s", name)
            return JSONResponse(status_code=500, content={"error": "internal"})

        if code == "not_found" or actress is None:
            return JSONResponse(status_code=404, content={"error": "not_found"})

        return {
            "success": True,
            "actress": await asyncio.to_thread(_actress_to_response, actress),
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


def _run_list_aliases(name: str):
    init_db()
    return actress_edit_core.list_card_aliases(name)


def _run_add_alias(name: str, alias):
    init_db()
    return actress_edit_core.add_card_alias(name, alias)


def _run_remove_alias(name: str, alias: str):
    init_db()
    return actress_edit_core.remove_card_alias(name, alias)


def _run_set_primary(name: str, new_primary):
    init_db()
    status, body = actress_edit_core.set_primary(name, new_primary)
    if status == 200:
        actress_name = body.pop("actress_name")
        actress = ActressRepository().get_by_name(actress_name)
        if actress is None:
            return 500, {"error": "internal"}
        body["actress"] = _actress_to_response(actress)
    return status, body


def _run_merge(name: str, other, keep):
    init_db()
    status, body = actress_edit_core.merge_cards(name, other, keep)
    if status == 200:
        actress_name = body.pop("actress_name")
        actress = ActressRepository().get_by_name(actress_name)
        if actress is None:
            return 500, {"error": "internal"}
        body["actress"] = _actress_to_response(actress)
    return status, body


async def _alias_response(coro_factory, *, ctx: str, name: str):
    try:
        status, body = await asyncio.to_thread(coro_factory)
    except Exception:
        logger.exception("[actress_edit] %s 失敗 name=%s", ctx, name)
        return JSONResponse(status_code=500, content={"error": "internal"})
    if status != 200:
        return JSONResponse(status_code=status, content=body)
    return body


@router.get("/{name}/aliases")
async def get_actress_aliases(name: str):
    """卡片視角：列出 V(N) 別名（含 video_count／has_card）。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return await _alias_response(
            functools.partial(_run_list_aliases, name), ctx="list_aliases", name=name
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] list_aliases 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


@router.post("/{name}/aliases")
async def post_actress_alias(name: str, payload: dict):
    """卡片視角：新增別名；衝突回 409／422。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        alias = payload.get("alias") if isinstance(payload, dict) else None
        return await _alias_response(
            functools.partial(_run_add_alias, name, alias), ctx="add_alias", name=name
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] add_alias 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


@router.delete("/{name}/aliases/{alias:path}")
async def delete_actress_alias(name: str, alias: str):
    """卡片視角：刪除別名（BE-API-08：alias 可含 /）；不在組內＝冪等 200。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return await _alias_response(
            functools.partial(_run_remove_alias, name, alias), ctx="remove_alias", name=name
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] remove_alias 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


@router.post("/{name}/primary")
async def post_actress_primary(name: str, payload: dict):
    """卡片視角：把別名換成主名；衝突回 409／422。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        new_primary = payload.get("new_primary") if isinstance(payload, dict) else None
        return await _alias_response(
            functools.partial(_run_set_primary, name, new_primary),
            ctx="set_primary",
            name=name,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] set_primary 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


@router.post("/{name}/merge")
async def post_actress_merge(name: str, payload: dict):
    """卡片視角：合併兩張卡；衝突回 409／422。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        other = payload.get("other") if isinstance(payload, dict) else None
        keep = payload.get("keep") if isinstance(payload, dict) else None
        return await _alias_response(
            functools.partial(_run_merge, name, other, keep),
            ctx="merge",
            name=name,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] merge 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})


def _run_fill_from_web(name: str):
    init_db()
    return actress_edit_core.fill_from_web(name)


@router.post("/{name}/fill-from-web")
async def post_actress_fill_from_web(name: str):
    """換主名後補空欄；網路查詢失敗仍 200 並帶 fetch_notice。"""
    try:
        name = name.strip()
        if not name:
            return JSONResponse(status_code=404, content={"error": "not_found"})
        return await _alias_response(
            functools.partial(_run_fill_from_web, name),
            ctx="fill_from_web",
            name=name,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("[actress_edit] fill_from_web 處理失敗 name=%s", name)
        return JSONResponse(status_code=500, content={"error": "internal"})
