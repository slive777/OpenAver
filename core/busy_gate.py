"""忙碌閘：追蹤正在進行的整理／補完／掃描工作，確認閒置後關閉入口。"""

from __future__ import annotations

from contextlib import contextmanager
import functools
import inspect
import threading
import time

KINDS: tuple[str, ...] = ("organize", "enrich", "scan", "images", "switch", "translate")
HOLD_SECONDS = 180
_now = time.monotonic  # 可注入

_lock = threading.Lock()
_active: dict[str, int] = {}
_hold_until: dict[str, float] = {}
_closed = False


def _current_locked() -> str | None:
    """呼叫端必須已持有 ``_lock``。"""
    now = _now()
    for kind in KINDS:
        until = _hold_until.get(kind)
        if _active.get(kind, 0) > 0 or (until is not None and now < until):
            return kind
    return None


def try_enter(kind: str) -> bool:
    """登記一次工作；已關閘則回 ``False`` 不登記。"""
    if kind not in KINDS:
        raise ValueError(f"unknown busy kind: {kind!r}")
    with _lock:
        if _closed:
            return False
        _active[kind] = _active.get(kind, 0) + 1
        return True


def leave(kind: str) -> None:
    """釋放一次工作登記；歸零移除；未登記者無事。"""
    with _lock:
        count = _active.get(kind, 0)
        if count <= 1:
            _active.pop(kind, None)
        else:
            _active[kind] = count - 1


def current() -> str | None:
    """依 ``KINDS`` 順序回傳第一個進行中的 kind；閒置回 ``None``。"""
    with _lock:
        return _current_locked()


def try_close() -> str | None:
    """忙則回傳該 kind 且不關閘；閒置則關閘並回 ``None``。"""
    global _closed
    with _lock:
        kind = _current_locked()
        if kind is not None:
            return kind
        _closed = True
        return None


def reset() -> None:
    """僅供測試使用：清空登記並重開閘。"""
    global _closed
    with _lock:
        _active.clear()
        _hold_until.clear()
        _closed = False


def note_batch(kind: str, remaining: int | None) -> None:
    """remaining>0 從現在起算保留期；0 解除該 kind；None 不動；關閘後一律不動。"""
    if kind not in KINDS:
        raise ValueError(f"unknown busy kind: {kind!r}")
    if remaining is None:
        return
    with _lock:
        if _closed:
            return
        if remaining > 0:
            _hold_until[kind] = _now() + HOLD_SECONDS
        else:
            _hold_until.pop(kind, None)


@contextmanager
def batch_hold(kind: str, remaining: int | None):
    """抵達時與結束時各套一次（例外、取消也走結束）。"""
    note_batch(kind, remaining)
    try:
        yield
    finally:
        note_batch(kind, remaining)


def holds_batch(kind: str):
    """router 端點裝飾器：端點唯一參數名為 request，且有 batch_remaining。"""
    def decorate(fn):
        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(request):
                with batch_hold(kind, request.batch_remaining):
                    return await fn(request)
            return async_wrapper

        @functools.wraps(fn)
        def wrapper(request):
            with batch_hold(kind, request.batch_remaining):
                return fn(request)
        return wrapper
    return decorate


def registered(kind: str, refused):
    """工作緒裡跑的函式：進場登記、做完才釋放；閘已關 → 不執行、回 refused。"""
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not try_enter(kind):
                return refused
            try:
                return fn(*args, **kwargs)
            finally:
                leave(kind)
        return wrapper
    return decorate
