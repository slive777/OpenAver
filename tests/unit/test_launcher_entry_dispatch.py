import sys

import pytest


@pytest.mark.parametrize("action", ["state", "add", "remove"])
def test_backend_exception_becomes_error_not_raised(monkeypatch, tmp_path, action):
    from windows import launcher_entry, launcher_entry_win

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(launcher_entry, "supported", lambda root: True)

    def fail(root):
        raise RuntimeError("secret-path-xyz")

    monkeypatch.setattr(launcher_entry_win, action, fail)
    result = getattr(launcher_entry, action)(tmp_path)
    assert result == {"ok": False, "reason": "error"}
    assert "secret-path-xyz" not in repr(result)
