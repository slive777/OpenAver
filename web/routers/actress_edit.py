"""
女優手改欄位 API Router — POST /api/actresses/{name}/fields
"""

import asyncio

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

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
