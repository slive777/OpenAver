"""javdb 登入狀態存取層（TASK-210b-T2）。

使用者的 javdb 登入權杖與「停用」狀態只存放在加密保險庫
（core.secret_store）的三個名字下，讀寫走同一交易；晚到的舊
請求不會蓋掉剛重登的好狀態。本模組只做本地存取，不發任何網路請求。
"""

import contextvars
from contextlib import contextmanager
import re
import threading
from core import secret_store
from core.logger import get_logger

_TOKEN_KEY = "javdb.token"
_USERNAME_KEY = "javdb.username"
_STATE_KEY = "javdb.state"
_NAMES = (_TOKEN_KEY, _USERNAME_KEY, _STATE_KEY)
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_MAX_TOKEN_LEN = 4096
_allow_login = contextvars.ContextVar("javdb_allow_login", default=False)
_lock = threading.Lock()
logger = get_logger(__name__)


def is_valid_token(token) -> bool:
    return (
        isinstance(token, str)
        and len(token) <= _MAX_TOKEN_LEN
        and _TOKEN_RE.fullmatch(token) is not None
    )


@contextmanager
def login_scope(allow: bool):
    marker = _allow_login.set(allow)
    try:
        yield
    finally:
        _allow_login.reset(marker)


def probe_credential() -> tuple[str, str] | None:
    snap = secret_store.snapshot()
    token = snap.get(_TOKEN_KEY)
    if not token or snap.get(_STATE_KEY) != "ok":
        return None
    return token, snap.get(_USERNAME_KEY, "")


def get_credential() -> tuple[str, str] | None:
    return probe_credential() if _allow_login.get() else None


def is_usable(token: str) -> bool:
    credential = probe_credential()
    return bool(credential and credential[0] == token)


def status() -> dict:
    snap = secret_store.snapshot()
    if not snap.get(_TOKEN_KEY):
        return {"logged_in": False, "username": "", "state": "ok"}
    state = snap.get(_STATE_KEY)
    return {
        "logged_in": True,
        "username": snap.get(_USERNAME_KEY, ""),
        "state": "ok" if state == "ok" else "disabled",
    }


def save_login(username: str, token: str) -> None:
    if not is_valid_token(token):
        raise ValueError("invalid token shape")
    name = username.strip() if isinstance(username, str) else ""
    with _lock:
        secret_store.apply_changes(
            {_TOKEN_KEY: token, _USERNAME_KEY: name, _STATE_KEY: "ok"}, []
        )


def clear_login() -> None:
    with _lock:
        secret_store.apply_changes({}, list(_NAMES))


def mark_disabled(sent_token: str) -> None:
    with _lock:
        _mark_locked("disabled", sent_token)


def _mark_locked(state: str, sent_token: str) -> None:
    snap = secret_store.snapshot()
    token = snap.get(_TOKEN_KEY) or None
    if token is None or token != sent_token:
        return
    if snap.get(_STATE_KEY) == state:
        return
    try:
        secret_store.apply_changes({_STATE_KEY: state}, [])
    # 狀態寫入只是附帶記錄，資料庫例外不應讓查片丟掉結果。
    except Exception as exc:
        logger.warning("javdb_auth state write failed type=%s", type(exc).__name__)
