"""每個網站「上一次請求結束 → 下一次開始」的間隔（不含 javdb；javdb 仍走 javdb_gate／rate_limit）。"""
import threading
import time

_now = time.monotonic
_sleep = time.sleep
_lock = threading.Lock()
_last_end: dict = {}


def remaining_wait(last_end, now, delay):
    """純函式：距離上次結束還要再等多久（秒）；沒有上一次 → 0。"""
    if last_end is None:
        return 0.0
    return max(0.0, delay - (now - last_end))


def wait_turn(site, delay):
    """發出這個網站的第一個請求前呼叫；不足間隔才補睡。不持鎖睡（與現況一樣不串行化不同執行緒）。"""
    with _lock:
        last = _last_end.get(site)
    wait = remaining_wait(last, _now(), delay)
    if wait > 0:
        _sleep(wait)


def mark_done(site):
    """原本 rate_limit(delay) 所在的那一行改呼叫這個：只記結束時間，不睡。"""
    with _lock:
        _last_end[site] = _now()
