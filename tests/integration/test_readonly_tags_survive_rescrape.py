"""唯讀片重刮時使用者的東西留著。手打標籤那半在 test_library_user_data.py 的 readonly 參數。"""
import pytest
from test_library_user_data import Library


@pytest.fixture
def lib(client, app_sandbox):
    return Library(client, app_sandbox)


def test_readonly_rescrape_preserve_title_keeps_title_single_prefix(lib):
    """TASK-154a-T1：勾「保留目前標題」重刮 → 片名只有一層番號前綴，日文原名換成新的。"""
    lib.config(readonly=True)
    uri = lib.add("SONE-205.mp4", nfo="<title>舊片名</title><num>SONE-205</num>")
    assert lib.enrich(uri)["success"]
    row = lib.row(uri)
    row.title, row.original_title = "[SONE-205]中文片名", "旧原題"
    lib.repo.upsert(row)

    assert lib.post("/api/enrich-single", file_path=uri, number="SONE-205", readonly_action="rescrape",
                    mode="refresh_full", overwrite_existing=True, preserve_title=True,
                    metadata={"number": "SONE-205", "title": "日文片名", "original_title": "新日文原題"})["success"]

    row, nfo = lib.row(uri), lib.nfo(uri)
    assert row.title == nfo.findtext("title") == "[SONE-205]中文片名"
    assert row.original_title == nfo.findtext("originaltitle") == "新日文原題"
