"""Dispatch launcher entry operations to the current desktop platform."""

import sys
import threading
from pathlib import Path

from core.logger import get_logger
from core.self_update import install_dir

logger = get_logger(__name__)
_lock = threading.Lock()


def supported(root):
    root = Path(root)
    if sys.platform == "win32":
        return (root / "OpenAver.bat").is_file()
    if sys.platform == "darwin":
        from windows import launcher_entry_mac

        return ((root / "OpenAver.app/Contents/MacOS/applet").is_file()
                and (root / ".openaver-launch.sh").is_file()
                and not launcher_entry_mac.same_site(root, Path.home() / "Applications"))
    return False


def _guarded(action, root):
    try:
        with _lock:
            root = Path(install_dir() if root is None else root)
            if not supported(root):
                if action == "state":
                    return {"ok": True, "supported": False, "added": False}
                return {"ok": False, "reason": "unsupported"}
            if sys.platform == "win32":
                from windows import launcher_entry_win as backend
            else:
                from windows import launcher_entry_mac as backend
            result = getattr(backend, action)(root)
            if action == "state" and result.get("ok"):
                result.setdefault("supported", True)
            return result
    except Exception:
        logger.error("Launcher entry operation failed")
        return {"ok": False, "reason": "error"}


def state(root=None):
    return _guarded("state", root)


def add(root=None):
    return _guarded("add", root)


def remove(root=None):
    return _guarded("remove", root)
