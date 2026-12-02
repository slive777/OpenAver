"""In-memory background collection and per-video avatar delivery."""
import os
import threading
import time

from core import actor_avatars as _aa
from core.logger import get_logger

logger = get_logger(__name__)


class ActorAvatarQueue:
    """Serialize collection while merging destinations for each active name.

    The pending entry stays present through delivery so submissions arriving
    during a fetch or a write can join it. Removal and the final destination
    check share the same lock as submit. A later submission creates a fresh job.

    The worker remains active through the drain callback, so wait_idle also
    covers that callback and submissions made while it is running.
    """
    def __init__(self, *, collect=None, fetch=None, sleep=None, clock=None,
                 load_cfg=None, interval=None, on_drain=None):
        if collect is None:
            from core.actress_collect import auto_collect_actress
            collect = auto_collect_actress
        if fetch is None:
            from core.actress_collect import _fetch_profile
            fetch = _fetch_profile
        if load_cfg is None:
            def load_cfg():
                from core.config import load_config
                return load_config()['scraper']
        if on_drain is None:
            def on_drain():
                from core.ai_services import actress_faces
                actress_faces.kick()
        self._collect = collect
        self._fetch = fetch
        self._sleep = sleep if sleep is not None else time.sleep
        self._clock = clock if clock is not None else time.monotonic
        self._load_cfg = load_cfg
        self._interval = interval if interval is not None else 2.0
        self._on_drain = on_drain
        self._condition = threading.Condition()
        self._pending = {}
        self._worker = None
        self._last_fetch = None

    def _enabled(self):
        try:
            return _aa.avatars_enabled(self._load_cfg())
        except Exception:
            logger.warning('Avatar configuration unavailable', exc_info=True)
            return False

    def _gated_fetch(self, name):
        if not self._enabled():
            return None
        if self._last_fetch is not None:
            remaining = self._interval - (self._clock() - self._last_fetch)
            if remaining > 0:
                self._sleep(remaining)
        if not self._enabled():
            return None
        self._last_fetch = self._clock()
        result = self._fetch(name)
        if not self._enabled():  # gate:fetch
            return None
        return result

    def submit(self, jobs):
        for job in jobs:
            key = job.name.casefold()
            with self._condition:
                if key not in self._pending:
                    self._pending[key] = (job.name, set())
                self._pending[key][1].add((job.dest_dir, job.filename))
        with self._condition:
            if self._pending and self._worker is None:
                self._worker = threading.Thread(target=self._loop, daemon=True)
                self._worker.start()

    def _write_destinations(self, key, photo_path):
        done = set()
        while True:
            with self._condition:
                destinations = self._pending[key][1] - done
                if not destinations:
                    del self._pending[key]
                    return
                done.update(destinations)
            for dest_dir, filename in destinations:
                self._write_one(photo_path, dest_dir, filename)

    def _write_one(self, photo_path, dest_dir, filename):
        movie_dir = os.path.dirname(dest_dir)
        try:
            if not os.path.isdir(movie_dir):
                return
            if not self._enabled():  # gate:write
                return
            _aa.write_avatar_jpg(photo_path, dest_dir, filename)
        except Exception:
            logger.warning('Avatar delivery failed', exc_info=True)

    def _loop(self):
        changed = False
        while True:
            with self._condition:
                if not self._pending:
                    if not changed:
                        self._worker = None
                        self._condition.notify_all()
                        return
                    changed = False
                    drain = True
                else:
                    key = next(iter(self._pending))
                    entry = self._pending[key]
                    name = entry[0]
                    drain = False
            if drain:
                try:
                    self._on_drain()
                except Exception:
                    logger.warning('Avatar drain callback failed', exc_info=True)
                continue
            try:
                if self._enabled():
                    outcome = self._collect(name, fetch=self._gated_fetch)
                    if outcome.status in ('collected', 'photo_added'):
                        changed = True
                    if outcome.status in ('existing_with_photo', 'collected', 'photo_added') and outcome.photo_path is not None:
                        self._write_destinations(key, outcome.photo_path)
            except Exception:
                logger.warning('Avatar job failed', exc_info=True)
            finally:
                with self._condition:
                    if self._pending.get(key) is entry:
                        del self._pending[key]

    def wait_idle(self, timeout):
        with self._condition:
            return self._condition.wait_for(lambda: not self._pending and self._worker is None, timeout)


_singleton = None
_singleton_lock = threading.Lock()


def submit(jobs):
    global _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = ActorAvatarQueue()
        instance = _singleton
    instance.submit(jobs)
