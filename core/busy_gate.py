"""忙碌閘：追蹤正在進行的整理／補完／掃描工作，確認閒置後關閉入口。"""

from __future__ import annotations

import threading
import time

KINDS: tuple[str, ...] = ("organize", "enrich", "scan", "images", "switch", "translate")
_now = time.monotonic  # 可注入；T3b 保留期用，本卡沒有函式呼叫它

_lock = threading.Lock()
_active: dict[str, int] = {}
_closed = False


def _current_locked() -> str | None:
    """呼叫端必須已持有 ``_lock``。"""
    for kind in KINDS:
        if _active.get(kind, 0) > 0:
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
        _closed = False
