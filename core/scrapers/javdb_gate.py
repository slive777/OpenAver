# 上游 core/scraper.py 在頂層匯入本模組，這裡不可匯入 core.database 或 core.config，以免循環匯入。
from contextlib import contextmanager
import time
import threading

MIN_INTERVAL_S = 2.0
_now = time.monotonic
_sleep = time.sleep
_interval = MIN_INTERVAL_S
_lock = threading.Lock()
_last_end = None


def configure(min_interval_s):
    global _interval
    _interval = min_interval_s


def current_interval():
    return _interval


@contextmanager
def slot():
    # 此鎖不可重入，在 slot 內再取 slot 會使自己鎖死。
    # 只包單次 requests.get／curl_requests.get，不包重試迴圈或整個 search。
    global _last_end
    with _lock:
        if _last_end is not None:
            wait = _interval - (_now() - _last_end)
            if wait > 0:
                _sleep(wait)
        try:
            yield
        finally:
            _last_end = _now()
