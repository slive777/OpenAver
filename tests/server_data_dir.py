"""Resolve test-server data directories without touching the real library."""
from pathlib import Path


def isolated_data_dir(raw, repo):
    raw = (raw or "").strip()
    if not raw:
        return None
    root = Path(raw).expanduser()
    if not root.is_absolute():
        root = repo / root
    root = root.resolve()
    if root.is_relative_to((repo / "output").resolve()):
        return None
    return root
