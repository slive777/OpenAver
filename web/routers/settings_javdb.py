"""JavDB login state and credential management endpoints."""

import asyncio

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from core.logger import get_logger
from core.scrapers import JavDBScraper, javdb_api, javdb_auth
from core.scrapers.errors import JavdbAccountBanned, SourceUnreachable  # noqa: F401 — mutation anchor

logger = get_logger(__name__)
router = APIRouter(prefix="/api/settings/javdb", tags=["settings-javdb"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=256, repr=False)


@router.get("/status")
async def status():
    return javdb_auth.status()


@router.post("/login")
async def login(request: Request):
    try:
        body = LoginRequest.model_validate(await request.json())
        username = body.username.strip()
        if not username:
            raise ValueError("empty username")
        proxies = JavDBScraper()._proxy_kwargs().get("proxies")
        result = await asyncio.to_thread(javdb_api.api_login, username, body.password, proxies)
        saved = await asyncio.to_thread(javdb_auth.save_login, username, result.token)
        del saved
        return {"success": True, "logged_in": True, "username": username, "state": "ok"}
    except JavdbAccountBanned:
        logger.error("javdb login banned")
        return {"success": False, "error": "login_banned"}
    except Exception:  # login_failed 歸一
        logger.error("javdb login failed")
        return {"success": False, "error": "login_failed"}


@router.post("/logout")
async def logout():
    try:
        await asyncio.to_thread(javdb_auth.clear_login)
    except Exception:
        logger.error("javdb logout failed")
        return {"success": False, "error": "logout_failed"}
    return {"success": True, "logged_in": False}
