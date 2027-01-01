from web.routers.scanner import _compute_parent


def test_compute_parent_windows(monkeypatch):
    monkeypatch.setattr("web.routers.scanner._is_windows", lambda: True)
    assert _compute_parent("") is None
    assert _compute_parent("C:\\") == ""
    assert _compute_parent("C:\\Users") == "C:\\"
    assert _compute_parent("C:\\Users\\videos") == "C:\\Users"
    assert _compute_parent("D:\\") == ""
