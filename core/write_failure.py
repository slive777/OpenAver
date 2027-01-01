"""User-visible meaning：使用者看到的「無法寫入：原因」，不含路徑、不推測。"""
import contextvars
import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from core.atomic_write import atomic_write

_STRICT = contextvars.ContextVar("artifact_strict_landing", default=False)


class ArtifactWriteError(Exception):
    def __init__(self, kind: str, reason: str):
        self.kind = kind
        self.reason = reason
        super().__init__(reason)


def reason_for(exc: OSError) -> str:
    if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM):
        return "權限不足"
    if exc.errno == errno.EROFS:
        return "唯讀檔案系統"
    if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", None)):
        return "磁碟已滿"
    if exc.errno == errno.ENAMETOOLONG:
        return "檔名太長"
    return f"無法寫入（{errno.errorcode.get(exc.errno, 'UNKNOWN')}）"


def failure_message(errors) -> str:
    reasons = dict.fromkeys(error.reason for error in errors)
    return "；".join(reason if reason.startswith("無法寫入") else f"無法寫入：{reason}" for reason in reasons)


@contextmanager
def strict_landing():
    token = _STRICT.set(True)
    try:
        yield
    finally:
        _STRICT.reset(token)


def landing_is_strict() -> bool:
    return _STRICT.get()


def _landing_perm(dest: Path):
    if os.name == "nt":
        return None
    try:
        return stat.S_IMODE(dest.stat().st_mode)
    except FileNotFoundError:
        try:
            with open("/proc/self/status", encoding="utf-8") as status:
                mask = int(next(line for line in status if line.startswith("Umask:")).split()[1], 8)
        except (OSError, ValueError, IndexError, StopIteration):
            mask = os.umask(0)
            os.umask(mask)
        return 0o666 & ~mask


@contextmanager
def artifact_write(dest, kind: str, *, mode: str, encoding=None):
    dest = Path(dest)
    try:
        if os.name != "nt" and dest.exists() and not os.access(dest, os.W_OK):
            raise PermissionError()
        perm = _landing_perm(dest)
        with atomic_write(dest, mode=mode, encoding=encoding) as fh:
            if perm is not None:
                os.fchmod(fh.fileno(), perm)
            yield fh
    except OSError as exc:
        raise ArtifactWriteError(kind, reason_for(exc)) from exc
