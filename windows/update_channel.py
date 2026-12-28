"""App 端更新關閉通道：輪詢安裝根 `.up/`，閒置退出、忙碌回報。"""

import contextlib
import os
import threading
import time
from pathlib import Path

from core import busy_gate
from core.atomic_write import atomic_write
from core.logger import get_logger
from core.self_update import install_dir

POLL_SECONDS = 0.5


def packaged_root(app_dir: str) -> Path | None:
    """若 app_dir 就是安裝根底下的 app 子目錄，回傳安裝根，否則 None。"""
    try:
        root = install_dir()
        if os.path.samefile(app_dir, root / "app"):
            return root
    except OSError:
        return None
    return None


def clear_stale(up: Path, pid: int) -> None:
    """清除本行程 pid 的舊請求與回應檔，不影響其他 pid 或收回檔。"""
    for name in (f"ask-{pid}", f"took-{pid}", f"ans-{pid}"):
        with contextlib.suppress(OSError):
            (up / name).unlink()


def poll_once(up: Path, pid: int, quit_app) -> bool:
    """執行一輪輪詢；已閒置認領並觸發退出時回傳 True。"""
    ask = up / f"ask-{pid}"
    took = up / f"took-{pid}"
    if not ask.exists():
        return False
    try:
        took.unlink(missing_ok=True)
        os.rename(ask, took)
    except OSError:
        return False
    kind = busy_gate.try_close()
    if kind is None:
        quit_app()
        return True
    try:
        with atomic_write(up / f"ans-{pid}", mode="wb") as f:
            f.write(f"busy {kind}\n".encode("ascii"))
    except OSError as exc:
        get_logger("update_channel").warning("寫入忙碌回應失敗 (%s)", type(exc).__name__)
        with contextlib.suppress(OSError):
            took.unlink(missing_ok=True)
    return False


def _run(up, pid, quit_app) -> None:
    logger = get_logger("update_channel")
    while True:
        try:
            if poll_once(up, pid, quit_app):
                return
        except Exception as exc:
            logger.warning("更新關閉通道輪詢異常 (%s)", type(exc).__name__)
        time.sleep(POLL_SECONDS)


def start(app_dir: str, quit_app) -> threading.Thread | None:
    """在打包安裝環境下啟動背景輪詢執行緒；非打包環境直接回傳 None。"""
    root = packaged_root(app_dir)
    if root is None:
        return None
    up = root / ".up"
    pid = os.getpid()
    clear_stale(up, pid)
    thread = threading.Thread(
        target=_run,
        args=(up, pid, quit_app),
        name="oa-update-channel",
        daemon=True,
    )
    thread.start()
    return thread
