"""Confirmed gallery source removal."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from core.folder_forget import forget_source
from core.generate_state import end_switch, try_begin_switch

router = APIRouter(prefix="/api/gallery", tags=["gallery"])


class ForgetExpect(BaseModel):
    sources_hash: str
    external_manager: str


class ForgetRequest(BaseModel):
    path: str
    action: Literal["remove", "readonly_on", "readonly_off"]
    expect: ForgetExpect


@router.post("/forget-source")
def forget_gallery_source(request: ForgetRequest) -> dict:
    reason = try_begin_switch()
    if reason is not None:
        return {"success": False, "reason": reason, "error": "這個資料夾正在處理中，請等完成後再試"}
    try:
        return forget_source(request.path, request.action, request.expect.model_dump())
    finally:
        end_switch()
