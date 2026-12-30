"""TASK-233a-T2: 整理時下載劇照 — 不混、不蓋、分次補缺並同步各版本。"""

import json
import os
from pathlib import Path

import pytest

from core.config import AppConfig
from core.database import VideoRepository
from core.database.connection import init_db
from core.db_inflow import try_inflow_upsert
from core.organizer import organize_file
from core.path_utils import to_file_uri
from core.video_extensions import DEFAULT_VIDEO_EXTENSIONS


def _base_organize_config() -> dict:
    return {
        "create_folder": True,
        "folder_layers": ["{actor}"],
        "filename_format": "[{num}] {title}{suffix}",
        "download_cover": True,
        "create_nfo": True,
        "download_sample_images": True,
        "suffix_keywords": ["-4k"],
        "max_title_length": 50,
        "max_filename_length": 60,
        "external_manager": "off",
    }


def _make_metadata(number: str, title: str, sample_count: int) -> dict:
    return {
        "number": number,
        "title": title,
        "actors": ["ActorA"],
        "tags": [],
        "maker": "S1",
        "date": "2024-01-15",
        "cover": "http://fake/cover.jpg",
        "url": "",
        "sample_images": [f"http://fake/{number}/s{i}.jpg" for i in range(1, sample_count + 1)],
    }


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    lib = tmp_path / "lib"
    lib.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    cfg_data = AppConfig().model_dump()
    cfg_data["gallery"]["directories"] = [{"path": str(lib)}]
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps(cfg_data), encoding="utf-8")
    monkeypatch.setattr("core.config.CONFIG_PATH", cfg_path)

    db_path = tmp_path / "test.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)

    counter = {"n": 0}
    sample_dests: list[Path] = []

    def fake_download(url: str, dest: str, fallback_url: str = "") -> bool:
        counter["n"] += 1
        p = Path(dest)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f"img-{counter['n']}-{url}".encode("utf-8"))
        if p.parent.name == "extrafanart":
            sample_dests.append(p)
        return True

    monkeypatch.setattr("core.organizer.download_image", fake_download)

    def write_cfg(data: dict) -> None:
        cfg_path.write_text(json.dumps(data), encoding="utf-8")

    return lib, outside, cfg_data, write_cfg, sample_dests


def _snapshot_dir(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir()) if p.is_file()}


@pytest.mark.parametrize(
    "case",
    [
        "normal_other",
        "unnumbered_untracked",
        "symlink",
        "raised_min_size",
        "removed_extension",
        "db_exception",
    ],
)
def test_other_work_in_same_folder_downloads_nothing(tmp_path, monkeypatch, case):
    lib, outside, cfg_data, write_cfg, sample_dests = _setup_env(tmp_path, monkeypatch)
    org_cfg = _base_organize_config()
    actor_dir = lib / "ActorA"
    extrafanart_dir = actor_dir / "extrafanart"
    repo = VideoRepository()

    has_a = case in {"normal_other", "raised_min_size", "removed_extension", "db_exception"}
    a_snapshot: dict[str, bytes] = {}
    a_uri = ""
    a_samples_before: list[str] = []

    if has_a:
        a_ext = ".mkv" if case == "removed_extension" else ".mp4"
        src_a = lib / f"SONE-205{a_ext}"
        src_a.write_bytes(b"small-a")
        res_a = organize_file(str(src_a), _make_metadata("SONE-205", "WorkA", 2), org_cfg)
        assert res_a["success"] is True, f"整理 A 失敗: {res_a.get('error')}"
        assert try_inflow_upsert(res_a["new_filename"], old_file_path=str(src_a)) == "synced"
        assert extrafanart_dir.is_dir()
        a_snapshot = _snapshot_dir(extrafanart_dir)
        a_uri = to_file_uri(res_a["new_filename"])
        row_a = repo.get_by_path(a_uri)
        assert row_a is not None
        a_samples_before = list(row_a.sample_images or [])

        if case == "raised_min_size":
            cfg_data["gallery"]["min_size_mb"] = 1
            write_cfg(cfg_data)
        elif case == "removed_extension":
            cfg_data["scraper"]["video_extensions"] = [
                ext for ext in DEFAULT_VIDEO_EXTENSIONS if ext != ".mkv"
            ]
            write_cfg(cfg_data)
    elif case == "unnumbered_untracked":
        actor_dir.mkdir(parents=True, exist_ok=True)
        (actor_dir / "家庭錄影.mp4").write_bytes(b"home-video")
    elif case == "symlink":
        actor_dir.mkdir(parents=True, exist_ok=True)
        target = outside / "SONE-205.mp4"
        target.write_bytes(b"outside-video")
        try:
            os.symlink(target, actor_dir / "SONE-205.mp4")
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"symlink 無法建立: {exc}")

    src_b = lib / "SSIS-001.mp4"
    if case == "raised_min_size":
        src_b.write_bytes(b"b" * (2 * 1024 * 1024))
    else:
        src_b.write_bytes(b"video-b")

    sample_dests.clear()
    if case == "db_exception":
        with monkeypatch.context() as mp:
            mp.setattr(
                VideoRepository,
                "get_by_folder_uri_prefix",
                lambda self, prefix: (_ for _ in ()).throw(RuntimeError("db boom")),
            )
            res_b = organize_file(str(src_b), _make_metadata("SSIS-001", "WorkB", 2), org_cfg)
    else:
        res_b = organize_file(str(src_b), _make_metadata("SSIS-001", "WorkB", 2), org_cfg)

    assert res_b["success"] is True, f"整理 B 失敗: {res_b.get('error')}"
    assert len(sample_dests) == 0, f"B 不應下載劇照，實際下載: {sample_dests}"
    assert res_b["cover_path"] and Path(res_b["cover_path"]).exists()
    assert res_b["nfo_path"] and Path(res_b["nfo_path"]).exists()

    if has_a:
        assert _snapshot_dir(extrafanart_dir) == a_snapshot
        row_a_after = repo.get_by_path(a_uri)
        assert row_a_after is not None
        assert list(row_a_after.sample_images or []) == a_samples_before
    else:
        assert not extrafanart_dir.exists()


@pytest.mark.parametrize(
    "case,first_name,second_name,expected_first_downloads",
    [
        ("cd1_to_cd2", "IPX-123-cd1.mp4", "IPX-123-cd2.mp4", 1),
        ("hd_to_4k", "IPX-123.mp4", "IPX-123-4k.mp4", 2),
    ],
)
def test_same_work_organized_in_two_runs_fills_gaps_and_syncs(
    tmp_path, monkeypatch, case, first_name, second_name, expected_first_downloads
):
    lib, _outside, _cfg_data, _write_cfg, sample_dests = _setup_env(tmp_path, monkeypatch)
    org_cfg = _base_organize_config()
    actor_dir = lib / "ActorA"
    extrafanart_dir = actor_dir / "extrafanart"
    repo = VideoRepository()

    if case == "cd1_to_cd2":
        extrafanart_dir.mkdir(parents=True, exist_ok=True)
        (extrafanart_dir / "fanart1.jpg").write_bytes(b"user-custom-fanart1")

    src1 = lib / first_name
    src1.write_bytes(b"video-part-1")
    sample_dests.clear()
    res1 = organize_file(str(src1), _make_metadata("IPX-123", "SameWork", 2), org_cfg)
    assert res1["success"] is True, f"第一次整理失敗: {res1.get('error')}"
    assert try_inflow_upsert(res1["new_filename"], old_file_path=str(src1)) == "synced"
    assert len(sample_dests) == expected_first_downloads
    after_first_snapshot = _snapshot_dir(extrafanart_dir)
    first_uri = to_file_uri(res1["new_filename"])

    src2 = lib / second_name
    src2.write_bytes(b"video-part-2")
    sample_dests.clear()
    res2 = organize_file(str(src2), _make_metadata("IPX-123", "SameWork", 3), org_cfg)
    assert res2["success"] is True, f"第二次整理失敗: {res2.get('error')}"
    assert [p.name for p in sample_dests] == ["fanart3.jpg"]

    for name, content in after_first_snapshot.items():
        assert (extrafanart_dir / name).read_bytes() == content

    expected_uris = [to_file_uri(str(extrafanart_dir / f"fanart{i}.jpg")) for i in (1, 2, 3)]
    row1 = repo.get_by_path(first_uri)
    assert row1 is not None
    assert list(row1.sample_images or []) == expected_uris
