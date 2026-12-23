"""Background cover prefetch store for sequential batch organize."""

import threading
import time
from typing import Callable, Dict, Optional, Set

from core.logger import get_logger

logger = get_logger(__name__)

MAX_WORKERS = 4
MAX_PER_REQUEST = 4
MAX_ENTRIES = 16
TTL_SECONDS = 600
_now = time.monotonic


class _Entry:
    def __init__(self, started_at: float) -> None:
        self.started_at = started_at
        self.done = threading.Event()
        self.finished_at: Optional[float] = None
        self.data: Optional[bytes] = None
        self.taken = False


_lock = threading.Lock()
_entries: Dict[str, _Entry] = {}
_active_threads: Set[threading.Thread] = set()


def _prune_expired_locked(now: float) -> None:
    ttl = TTL_SECONDS
    expired = [
        k for k, e in _entries.items()
        if e.finished_at is not None and now >= e.finished_at + ttl
    ]
    for k in expired:
        _entries.pop(k, None)


def _evict_oldest_finished_locked() -> bool:
    oldest_url: Optional[str] = None
    oldest_time: Optional[float] = None
    for k, e in _entries.items():
        if e.finished_at is not None and (oldest_time is None or e.finished_at < oldest_time):
            oldest_url = k
            oldest_time = e.finished_at
    if oldest_url is None:
        return False
    _entries.pop(oldest_url, None)
    return True


def _run_fetch(
    url: str,
    fallback: str,
    entry: _Entry,
    fetch: Callable[[str, str], Optional[bytes]],
) -> None:
    data: Optional[bytes] = None
    try:
        result = fetch(url, fallback)
        if result is not None:
            data = result
    except Exception:
        logger.warning("[cover-prefetch] fetch failed", exc_info=True)
    finally:
        thread = threading.current_thread()
        with _lock:
            _active_threads.discard(thread)
            if not entry.taken:
                if _entries.get(url) is entry:
                    if data is None:
                        _entries.pop(url, None)
                    else:
                        entry.data = data
                        entry.finished_at = _now()
            elif not entry.done.is_set():
                entry.data = data
            entry.done.set()


def submit(
    items: Optional[list],
    fetch: Callable[[str, str], Optional[bytes]],
) -> None:
    """Queue up to MAX_PER_REQUEST background cover prefetches without blocking."""
    try:
        if not isinstance(items, list) or not items:
            return
        max_per_request = MAX_PER_REQUEST
        max_workers = MAX_WORKERS
        max_entries = MAX_ENTRIES
        to_start = []
        with _lock:
            _prune_expired_locked(_now())
            for item in items[:max_per_request]:
                if not isinstance(item, dict):
                    continue
                url = item.get("cover")
                if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
                    continue
                if url in _entries:
                    continue
                if len(_active_threads) >= max_workers:
                    continue
                if len(_entries) >= max_entries and not _evict_oldest_finished_locked():
                    continue
                raw_fallback = item.get("preview_cover_url")
                fallback = raw_fallback if isinstance(raw_fallback, str) else ""
                entry = _Entry(started_at=_now())
                thread = threading.Thread(
                    target=_run_fetch,
                    args=(url, fallback, entry, fetch),
                    daemon=True,
                    name="cover-prefetch",
                )
                _entries[url] = entry
                _active_threads.add(thread)
                to_start.append((url, entry, thread))
        for url, entry, thread in to_start:
            try:
                thread.start()
            except Exception:
                logger.warning("[cover-prefetch] thread start failed", exc_info=True)
                with _lock:
                    _active_threads.discard(thread)
                    if _entries.get(url) is entry:
                        _entries.pop(url, None)
                    entry.done.set()
    except Exception:
        logger.warning("[cover-prefetch] submit failed", exc_info=True)


def take(url: object, wait_seconds: float) -> Optional[bytes]:
    """Claim prefetched cover bytes for url, waiting up to wait_seconds from start."""
    try:
        if not isinstance(url, str):
            return None
        with _lock:
            _prune_expired_locked(_now())
            entry = _entries.pop(url, None)
            if entry is None:
                return None
            entry.taken = True
            if entry.done.is_set():
                return entry.data
    except Exception:
        logger.warning("[cover-prefetch] take failed", exc_info=True)
        return None
    entry.done.wait(max(0.0, entry.started_at + wait_seconds - _now()))
    return entry.data if entry.done.is_set() else None


def reset() -> None:
    """Clear all prefetch state (for tests)."""
    with _lock:
        _entries.clear()
        _active_threads.clear()
