"""DMM 預查結果的 context-local 綁定。

只活在目前 context（仿 core/search_cancel.py 的 contextvar 寫法）；
巢狀 bound() 時內層整個取代外層，不合併。
"""
from __future__ import annotations

import contextlib
import contextvars
from typing import Mapping


_current: contextvars.ContextVar[dict[str, object] | None] = contextvars.ContextVar(
    "dmm_prefetched",
    default=None,
)


@contextlib.contextmanager
def bound(outcomes: Mapping[str, object]):
    token = _current.set(dict(outcomes))
    try:
        yield
    finally:
        _current.reset(token)


def lookup(key: str) -> tuple[bool, object]:
    outcomes = _current.get()
    if outcomes is None or key not in outcomes:
        return (False, None)
    return (True, outcomes[key])
