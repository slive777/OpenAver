"""TASK-233a-T3: 新安裝預設「女優／番號」兩層 — 整理不同作品不混夾、分段仍同卡。"""

import json
from pathlib import Path

import pytest

from core.config import load_config
from core.database import VideoRepository
from core.database.connection import init_db
from core.db_inflow import try_inflow_upsert
from core.organizer import organize_file
from core.path_utils import to_file_uri, uri_to_fs_path
from core.version_group import group_works


def _make_metadata(number: str, title: str, sample_count: int) -> dict:
    return {
        "number": number,
        "title": title,
        "actors": ["ActorA"],
        "tags": [],
        "maker": "S1",
        "date": "2024-01-15",
        "cover": f"http://fake/{number}/cover.jpg",
        "url": "",
        "sample_images": [f"http://fake/{number}/s{i}.jpg" for i in range(1, sample_count + 1)],
    }


def _setup_fresh_install_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lib = tmp_path / "lib"
    lib.mkdir()

    cfg_path = tmp_path / "config.json"
    assert not cfg_path.exists()
    monkeypatch.setattr("core.config.CONFIG_PATH", cfg_path)

    seeded = load_config()
    seeded["gallery"]["directories"] = [{"path": str(lib)}]
    seeded["scraper"]["download_sample_images"] = True
    cfg_path.write_text(json.dumps(seeded), encoding="utf-8")

    org_cfg = load_config()["scraper"]

    db_path = tmp_path / "test.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)

    def fake_download(url: str, dest: str, fallback_url: str = "") -> bool:
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(url.encode("utf-8"))
        return True

    monkeypatch.setattr("core.organizer.download_image", fake_download)

    return lib, org_cfg


@pytest.mark.parametrize("case", ["two_works", "cd1_then_cd2"])
def test_fresh_install_organize_puts_each_work_in_own_folder(tmp_path, monkeypatch, case):
    lib, org_cfg = _setup_fresh_install_env(tmp_path, monkeypatch)
    repo = VideoRepository()

    if case == "two_works":
        for number, title in (("SONE-205", "WorkA"), ("SSIS-001", "WorkB")):
            src = lib / f"{number}.mp4"
            src.write_bytes(b"video-data")
            res = organize_file(str(src), _make_metadata(number, title, 2), org_cfg)
            assert res["success"] is True, f"整理 {number} 失敗: {res.get('error')}"
            assert try_inflow_upsert(res["new_filename"], old_file_path=str(src)) == "synced"

            expected_dir = lib / "ActorA" / number
            assert Path(res["new_filename"]).parent == expected_dir
            fanart1 = expected_dir / "extrafanart" / "fanart1.jpg"
            assert fanart1.exists()
            assert fanart1.read_bytes() == f"http://fake/{number}/s1.jpg".encode("utf-8")
    else:
        expected_dir = lib / "ActorA" / "IPX-123"
        src1 = lib / "IPX-123-cd1.mp4"
        src1.write_bytes(b"video-part-1")
        res1 = organize_file(str(src1), _make_metadata("IPX-123", "SameWork", 2), org_cfg)
        assert res1["success"] is True, f"整理 cd1 失敗: {res1.get('error')}"
        assert try_inflow_upsert(res1["new_filename"], old_file_path=str(src1)) == "synced"
        assert Path(res1["new_filename"]).parent == expected_dir

        src2 = lib / "IPX-123-cd2.mp4"
        src2.write_bytes(b"video-part-2")
        res2 = organize_file(str(src2), _make_metadata("IPX-123", "SameWork", 2), org_cfg)
        assert res2["success"] is True, f"整理 cd2 失敗: {res2.get('error')}"
        assert try_inflow_upsert(res2["new_filename"], old_file_path=str(src2)) == "synced"
        assert Path(res2["new_filename"]).parent == expected_dir

        prefix = to_file_uri(str(expected_dir)) + "/"
        rows = repo.get_by_folder_uri_prefix(prefix)
        assert len(rows) == 2
        works = group_works(rows, fs_path_of=lambda r: uri_to_fs_path(r.path))
        assert len(works) == 1
