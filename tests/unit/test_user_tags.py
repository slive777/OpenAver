"""
test_user_tags.py - Phase 41b-T1: DB user_tags 欄位 + NFO 讀寫 TDD-lite 測試

涵蓋 TASK-41b-T1.md 的 user_tags 測試案例
"""

import os
import tempfile
from pathlib import Path

import pytest

from core.database import VideoRepository
from core.path_utils import to_file_uri, uri_to_fs_path


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_db() -> Path:
    """建立 in-memory-style 暫存資料庫，回傳 Path"""
    tmp = tempfile.mktemp(suffix=".db")
    return Path(tmp)


def _make_video(path=None, number="ABC-001", user_tags=None, **kwargs):
    if path is None:
        path = to_file_uri("/test/abc.mp4")
    from core.database import Video
    return Video(
        path=path,
        number=number,
        title="テストタイトル",
        user_tags=user_tags if user_tags is not None else [],
        **kwargs,
    )


# ── 2. Video model user_tags ──────────────────────────────────────────────────


# ── 3. upsert 保護 ────────────────────────────────────────────────────────────

def test_upsert_preserves_user_tags_on_rescan():
    """upsert 帶空 user_tags 不覆蓋 DB 中已有值"""
    from core.database import init_db, VideoRepository
    db_path = _make_db()
    try:
        init_db(db_path)
        repo = VideoRepository(db_path)

        # 第一次 upsert：設定 user_tags
        v1 = _make_video(user_tags=["★5", "足"])
        repo.upsert(v1)

        # 第二次 upsert：模擬 rescan，user_tags = []
        v2 = _make_video(user_tags=[])
        repo.upsert(v2)

        fetched = repo.get_by_path(v1.path)
        assert fetched is not None
        # user_tags 應保留 ["★5", "足"]，不被空 list 覆蓋
        assert fetched.user_tags == ["★5", "足"]
    finally:
        if db_path.exists():
            db_path.unlink()


# ── 4. update_user_tags() ──────────────────────────────────────────────────────


# ── 5. NFO 寫出：generate_nfo() ───────────────────────────────────────────────


# ── 6. NFO 讀入：parse_nfo() ──────────────────────────────────────────────────

def test_parse_nfo_reads_user_tag_elements():
    """NFO 含 <user_tag> 時 VideoInfo.user_tags 正確"""
    from core.gallery_scanner import VideoScanner
    nfo_content = """<?xml version="1.0" encoding="utf-8"?>
<movie>
  <title>テスト</title>
  <num>ABC-001</num>
  <tag>HD</tag>
  <user_tag>★5</user_tag>
  <user_tag>足</user_tag>
</movie>"""
    with tempfile.NamedTemporaryFile(suffix=".nfo", delete=False, mode="w", encoding="utf-8") as f:
        f.write(nfo_content)
        nfo_path = f.name
    try:
        scanner = VideoScanner()
        info = scanner.parse_nfo(nfo_path)
        assert info is not None
        assert info.user_tags == ["★5", "足"]
    finally:
        os.unlink(nfo_path)


# ── T5: organize_file 分離 + scrape_single DB upsert ─────────────────────────

def test_scrape_single_wsl_mapped_dir_user_tags_uses_mapped_namespace(client, app_sandbox, monkeypatch):
    """TASK-91b-T1：WSL ＋ path_mappings 下整理，片庫舊列的標籤要用對映後的路徑找得到，跟新值聯集。

    注意：對映前綴不可用 /mnt/X（to_file_uri 會先吃 WSL-mount 規則，不進 path_mappings 分支）。
    """
    import core.path_utils as path_utils_module
    monkeypatch.setattr(path_utils_module, 'CURRENT_ENV', 'wsl')
    video, mappings = _setup_scrape_env(app_sandbox, "same", mapped=True)
    mapped_uri = to_file_uri(str(video), mappings)
    assert mapped_uri != to_file_uri(str(video))   # 映射確實改變命名空間，否則本測試無意義
    app_sandbox.repo().upsert(_make_video(path=mapped_uri, user_tags=["★5"]))

    body = _post_scrape(client, video, user_tags=["時間印"])

    assert body["success"] is True, body
    row = app_sandbox.repo().get_by_path(to_file_uri(body["new_filename"], mappings))
    assert set(row.user_tags) == {"★5", "時間印"}
    assert set(_read_nfo_tags(body["nfo_path"])) == {"★5", "時間印"}


# ── 229b-T1: CD-9 整理時標籤跟著走 ─────────────────────────────────────────────

def _read_nfo_tags(nfo_path) -> list[str]:
    import xml.etree.ElementTree as ET
    root = ET.parse(str(nfo_path)).getroot()
    return [el.text.strip() for el in root.findall("user_tag") if el.text and el.text.strip()]


def _write_seed_nfo(video_path: Path, tags: list[str]) -> Path:
    nfo = video_path.with_suffix(".nfo")
    tag_xml = "".join(f"<user_tag>{t}</user_tag>" for t in tags)
    nfo.write_text(f"<movie><title>t</title>{tag_xml}</movie>", encoding="utf-8")
    return nfo


def _setup_scrape_env(app_sandbox, kind: str, mapped: bool = False):
    """片庫資料夾 lib ＋片庫外的 out；kind＝same（原地）／inlib／outlib（後兩種會建資料夾搬進去）。"""
    lib = app_sandbox.folder("lib")
    video = app_sandbox.film((app_sandbox.media / "out" if kind == "outlib" else lib) / "ABC-001.mp4")
    mappings = {str(app_sandbox.media): "//NAS/share"} if mapped else {}
    app_sandbox.write_config(
        scraper={"folder_layers": ["{num}"], "filename_format": "{num}", "create_folder": kind != "same"},
        gallery={"path_mappings": mappings})
    app_sandbox.images(lambda url: 404)
    return video, mappings


def _post_scrape(client, video: Path, **meta):
    resp = client.post("/api/scrape-single", json={
        "file_path": str(video),
        "number": "ABC-001",
        "metadata": {"number": "ABC-001", "title": "T", "cover": "http://example.invalid/c.jpg", **meta},
    })
    assert resp.status_code == 200
    return resp.json()


@pytest.mark.parametrize("case", ["db_only", "nfo_only", "db_read_raises"])
def test_scrape_single_keeps_preexisting_user_tags(client, app_sandbox, monkeypatch, case):
    """整理／重做時，只在 DB、只在舊 NFO、或 DB 讀丟例外時既有標籤都跟著走。"""
    import core.path_utils as path_utils_module

    repo = app_sandbox.repo()
    if case == "db_only":
        monkeypatch.setattr(path_utils_module, "CURRENT_ENV", "wsl")
        video, mappings = _setup_scrape_env(app_sandbox, "outlib", mapped=True)
        mapped_uri = to_file_uri(str(video), mappings)
        assert mapped_uri != to_file_uri(str(video))
        repo.upsert(_make_video(path=mapped_uri, user_tags=["A"]))
    else:
        video, mappings = _setup_scrape_env(app_sandbox, "inlib")
        _write_seed_nfo(video, ["A"])
    if case == "db_read_raises":
        def boom(*_a, **_kw):
            raise RuntimeError("boom")

        monkeypatch.setattr(VideoRepository, "get_by_path", boom)

    body = _post_scrape(client, video)

    assert body["success"] is True, body
    assert "A" in _read_nfo_tags(body["nfo_path"])
    if case == "nfo_only":
        new_row = repo.get_by_path(to_file_uri(body["new_filename"], mappings))
        assert new_row is not None
        assert "A" in new_row.user_tags


@pytest.mark.parametrize(
    "case",
    [
        "same",
        "same_mapped",
        "inlib",
        "outlib",
        "outlib_new_path",
        "inlib_step2_union",
        "same_no_row",
        "inlib_inflow_failed",
    ],
)
def test_scrape_single_respects_tag_edits_made_mid_organize(client, app_sandbox, monkeypatch, case):
    """整理途中回報成功的加／刪標籤不會被收尾或入庫蓋掉。"""
    from web.routers.collection import UserTagsRequest, post_user_tags

    repo = app_sandbox.repo()

    kind_map = {
        "same": "same",
        "same_mapped": "same",
        "inlib": "inlib",
        "outlib": "outlib",
        "outlib_new_path": "outlib",
        "inlib_step2_union": "inlib",
        "same_no_row": "same",
        "inlib_inflow_failed": "inlib",
    }
    if case == "same_mapped":
        import core.path_utils as path_utils_module
        monkeypatch.setattr(path_utils_module, "CURRENT_ENV", "wsl")
    video, mappings = _setup_scrape_env(app_sandbox, kind_map[case], mapped=case == "same_mapped")
    old_uri = to_file_uri(str(video), mappings)

    if case in ("same", "same_mapped", "inlib", "outlib", "outlib_new_path", "inlib_inflow_failed"):
        repo.upsert(_make_video(path=old_uri, user_tags=["A"]))
    elif case == "inlib_step2_union":
        repo.upsert(_make_video(path=old_uri, user_tags=["A"]))
        _write_seed_nfo(video, ["B"])
    elif case == "same_no_row":
        _write_seed_nfo(video, ["A"])

    hook_called = []
    mid_results = []
    inflow_nfo_tags = []

    def _mid_hook(*_a, **_k):
        hook_called.append(True)
        if case in ("same", "same_mapped", "inlib", "outlib"):
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(video), add=["B"], remove=["A"]))
            )
        elif case == "outlib_new_path":
            new_target = video.parent / "ABC-001" / "ABC-001.mp4"
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(new_target), add=["B"]))
            )
        elif case == "inlib_step2_union":
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(video), add=["C"]))
            )
        elif case == "same_no_row":
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(video), add=["B"]))
            )
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(video), remove=["A"]))
            )
        elif case == "inlib_inflow_failed":
            mid_results.append(
                post_user_tags(UserTagsRequest(file_path=str(video), add=["B"]))
            )
        return 404

    app_sandbox.images(_mid_hook)   # 抓封面的當下＝整理途中

    if case == "inlib_inflow_failed":
        def _failing_write(_repo, _old_uri, _new_uri, video_row):
            nfo = Path(uri_to_fs_path(video_row.path)).with_suffix(".nfo")
            inflow_nfo_tags.append(_read_nfo_tags(nfo) if nfo.exists() else [])
            raise RuntimeError("disk full")

        monkeypatch.setattr(VideoRepository, "repath", _failing_write)

    body = _post_scrape(client, video)
    assert body["success"] is True, body
    assert hook_called == [True]
    assert mid_results and all(r.get("success") is True for r in mid_results), mid_results

    nfo_tags = _read_nfo_tags(body["nfo_path"])
    new_uri = to_file_uri(body["new_filename"], mappings)

    if case in ("same", "same_mapped"):
        assert nfo_tags == ["B"]
        assert repo.get_by_path(new_uri).user_tags == ["B"]
    elif case == "inlib":
        assert nfo_tags == ["B"]
        assert repo.get_by_path(new_uri).user_tags == ["B"]
    elif case == "outlib":
        assert nfo_tags == ["B"]
        assert repo.get_by_path(old_uri).user_tags == ["B"]
        assert repo.get_by_path(new_uri) is None
    elif case == "outlib_new_path":
        assert set(nfo_tags) == {"A", "B"}
        assert set(repo.get_by_path(new_uri).user_tags) == {"A", "B"}
    elif case == "inlib_step2_union":
        assert set(nfo_tags) == {"A", "B", "C"}
        assert set(repo.get_by_path(new_uri).user_tags) == {"A", "B", "C"}
    elif case == "same_no_row":
        assert nfo_tags == ["B"]
        assert repo.get_by_path(new_uri).user_tags == ["B"]
    elif case == "inlib_inflow_failed":
        assert inflow_nfo_tags and set(inflow_nfo_tags[0]) == {"A", "B"}
        assert set(nfo_tags) == {"A", "B"}


def test_first_tag_on_unindexed_video_keeps_nfo_tags(client, app_sandbox):
    """未進片庫但已有 NFO 的片貼第一個標籤時保留舊 NFO 標籤，後續移除並整理不會復活。"""
    from web.routers.collection import UserTagsRequest, post_user_tags

    repo = app_sandbox.repo()
    video, mappings = _setup_scrape_env(app_sandbox, "inlib")
    nfo = _write_seed_nfo(video, ["A"])
    old_uri = to_file_uri(str(video), mappings)

    res_add = post_user_tags(UserTagsRequest(file_path=str(video), add=["B"]))
    assert res_add["success"] is True, res_add
    assert set(repo.get_by_path(old_uri).user_tags) == {"A", "B"}
    assert set(_read_nfo_tags(nfo)) == {"A", "B"}

    res_rem = post_user_tags(UserTagsRequest(file_path=str(video), remove=["A"]))
    assert res_rem["success"] is True, res_rem

    body = _post_scrape(client, video)
    assert body["success"] is True, body
    assert _read_nfo_tags(body["nfo_path"]) == ["B"]
    assert repo.get_by_path(to_file_uri(body["new_filename"], mappings)).user_tags == ["B"]


def test_scrape_single_holds_nfo_lock_while_settling_tags(client, app_sandbox, monkeypatch):
    """收尾讀舊列到入庫全程持有 hold_nfo_write，兩個時點貼標籤都必須等鎖。"""
    import threading
    import web.routers.collection as collection_mod

    video, mappings = _setup_scrape_env(app_sandbox, "same")
    real_repo = app_sandbox.repo()
    old_uri = to_file_uri(str(video), mappings)
    nfo_path = video.with_suffix(".nfo")
    real_repo.upsert(_make_video(path=old_uri, user_tags=["A"]))

    real_apply = collection_mod.apply_user_tags
    current_event: dict[str, threading.Event] = {}

    def _spy_apply(*a, **k):
        ev = current_event.get("ev")
        if ev is not None:
            ev.set()
        return real_apply(*a, **k)

    monkeypatch.setattr(collection_mod, "apply_user_tags", _spy_apply)

    observations = []
    threads = []
    post_results = []

    def _probe(tag: str):
        snap_tags = list(real_get(real_repo, old_uri).user_tags)
        snap_nfo = nfo_path.read_bytes() if nfo_path.exists() else None
        ev = threading.Event()
        current_event["ev"] = ev

        def _worker():
            post_results.append(
                collection_mod.post_user_tags(
                    collection_mod.UserTagsRequest(file_path=str(video), add=[tag])
                )
            )

        t = threading.Thread(target=_worker)
        threads.append(t)
        t.start()
        arrived = ev.wait(timeout=2)
        t.join(timeout=0.5)
        after_tags = list(real_get(real_repo, old_uri).user_tags)
        after_nfo = nfo_path.read_bytes() if nfo_path.exists() else None
        observations.append((arrived, t.is_alive(), snap_tags == after_tags and snap_nfo == after_nfo))

    armed = {"value": False}
    real_get, real_write = VideoRepository.get_by_path, VideoRepository.repath

    def _probing_get(repo, path_uri):
        row = real_get(repo, path_uri)
        if armed["value"] and path_uri == old_uri:   # 整理完第一次讀舊列＝收尾開始
            armed["value"] = False
            _probe("C")
        return row

    def _probing_write(repo, *a, **k):   # 入庫寫列
        _probe("D")
        return real_write(repo, *a, **k)

    def _after_organize_started(_url):
        armed["value"] = True
        return 404

    app_sandbox.images(_after_organize_started)
    monkeypatch.setattr(VideoRepository, "get_by_path", _probing_get)
    monkeypatch.setattr(VideoRepository, "repath", _probing_write)

    body = _post_scrape(client, video)
    for t in threads:
        t.join(timeout=10)

    assert body["success"] is True, body
    assert all(r.get("success") is True for r in post_results), post_results
    assert len(observations) == 2, observations
    assert observations == [(True, True, True), (True, True, True)], observations
    assert {"C", "D"}.issubset(set(real_get(real_repo, old_uri).user_tags))
    assert {"C", "D"}.issubset(set(_read_nfo_tags(body["nfo_path"])))


# ── NFO updater ───────────────────────────────────────────────────────────────
