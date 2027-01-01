"""POST /api/enrich-single：唯讀來源 ＋ 重刮 ＋ metadata。打端點，看輸出夾的 NFO、來源夾與資料列。

成功後移除書籤在 test_enrich_single_metadata.py（一般／唯讀各一）。
"""
import hashlib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from _app_sandbox import jpeg

from core.database import Video
from core.path_utils import to_file_uri, uri_to_local_fs_path


@pytest.fixture
def app(app_sandbox):
    app_sandbox.sources(javbus=None)
    app_sandbox.images(lambda _url: jpeg("blue"))
    return app_sandbox


def source_snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_ino)
            for p in root.rglob("*") if p.is_file()}


def rescrape(client, video, metadata):
    return client.post("/api/enrich-single", json={
        "file_path": to_file_uri(str(video)), "number": "SONE-205", "readonly_action": "rescrape",
        "mode": "refresh_full", "overwrite_existing": True, "metadata": metadata})


def output_nfo(app, video):
    row = app.repo().get_by_path(to_file_uri(str(video)))
    path, = Path(uri_to_local_fs_path(row.output_dir, {})).glob("*.nfo")
    return ET.parse(path).getroot()


def test_rescrape_metadata_writes_output_nfo_zero_source_write(client, app):
    """輸出夾 NFO 是 AI 給的值、不查任何來源、來源夾一個位元組都不寫。"""
    src = app.folder("src", readonly=True)
    video = app.film(src / "SONE-205.mp4")
    before = source_snapshot(src)

    response = rescrape(client, video, {
        "number": "SONE-205", "title": "AI Title", "actors": ["A"], "maker": "M",
        "date": "2024-01-01", "cover": "http://x/c.jpg"})

    assert response.json()["success"] is True, response.text
    assert app.asked == []
    assert source_snapshot(src) == before
    assert "AI Title" in output_nfo(app, video).findtext("title")


def test_same_rating_submitted_twice_does_not_double(client, app):
    """同一個 _rating 連送兩次 → NFO 兩次都是 8.0（寫入 ×2、讀回 ÷2 對齊）。"""
    video = app.film(app.folder("src", readonly=True) / "SONE-205.mp4")
    metadata = {"number": "SONE-205", "title": "Stable Rating", "_summary": "plot",
                "url": "http://example/", "_rating": 4.0}
    for _ in range(2):
        assert rescrape(client, video, metadata).json()["success"] is True
        assert output_nfo(app, video).findtext("rating") == "8.0"


def test_number_mismatch_rejected_400(client, app, monkeypatch):
    """metadata 的番號和庫裡這部不同 → 400、不產出。路徑有對映時，唯讀列的鍵是對映後的那個。"""
    src = app.folder("src", readonly=True)
    monkeypatch.setattr("core.path_utils.CURRENT_ENV", "wsl")  # 路徑對映只在 WSL 生效
    mappings = {str(app.media): "//nas/guard-probe"}
    app.write_config(gallery={"path_mappings": mappings})
    video = app.film(src / "SONE-205.mp4")
    app.repo().upsert(Video(path=to_file_uri(str(video), mappings), number="SONE-205"))

    response = client.post("/api/enrich-single", json={
        "file_path": str(video), "number": "SONE-205", "mode": "refresh_full", "readonly_action": "rescrape",
        "metadata": {"number": "SONE-206", "title": "T"}})

    assert response.status_code == 400, response.text
    assert all(n in response.json()["detail"] for n in ("SONE-206", "SONE-205"))
    assert app.repo().get_by_path(to_file_uri(str(video), mappings)).output_dir == ""
