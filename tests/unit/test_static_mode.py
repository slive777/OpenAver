"""純函式：指紋隨內容變、dev 判斷不呼叫指紋。"""
import os
import re


def test_fingerprint_skips_broken_symlink(tmp_path):
    from web.static_cache import static_fingerprint

    (tmp_path / "ok.js").write_text("ok", encoding="utf-8")
    os.symlink(tmp_path / "missing.js", tmp_path / "broken.js")
    fp = static_fingerprint(tmp_path)
    assert re.fullmatch(r"[0-9a-f]{8}", fp)


def test_fingerprint_changes_when_file_changes(tmp_path):
    from web.static_cache import static_fingerprint

    (tmp_path / "a.js").write_text("one", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.css").write_text("two", encoding="utf-8")
    first = static_fingerprint(tmp_path)
    assert first == static_fingerprint(tmp_path)
    assert len(first) == 8
    (tmp_path / "a.js").write_text("one!", encoding="utf-8")
    assert static_fingerprint(tmp_path) != first


def test_static_mode_dev_skips_fingerprint():
    from web.static_cache import static_mode

    calls = []

    def boom():
        calls.append(1)
        raise AssertionError("fingerprint_fn must not run under --reload")

    version = "0.19.12"
    prefix, cc = static_mode(["uvicorn", "web.app:app", "--reload"], version, boom)
    assert prefix == f"/static/v{version}-dev"
    assert cc == "no-cache"
    assert calls == []
    fp = "deadbeef"
    prefix2, cc2 = static_mode(["uvicorn", "web.app:app"], version, lambda: fp)
    assert prefix2 == f"/static/v{version}-{fp}"
    assert "immutable" in cc2
