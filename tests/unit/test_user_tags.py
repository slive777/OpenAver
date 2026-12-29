"""
test_user_tags.py - Phase 41b-T1: DB user_tags 欄位 + NFO 讀寫 TDD-lite 測試

涵蓋 TASK-41b-T1.md 的 user_tags 測試案例
"""

import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from core.path_utils import to_file_uri
from core.database.connection import init_db


@pytest.fixture(autouse=True)
def _t6_isolated_failure_db(tmp_path, monkeypatch):
    """TASK-144-T6：這支檔案裡的測試現在會間接碰到 organize_failures 這張表。

    `POST /api/search/filter-files` 會查失敗記憶、`scrape_single()` 成功時會清失敗記憶，
    兩者都開 sqlite 連線——而這些測試原本完全不碰 DB，於是被 repo-write 守衛（G1，
    `tests/conftest.py:250`）擋成 `RepoWriteGuardViolation`（繼承 `BaseException`，
    產品碼的 `except Exception` 攔不到，整個請求變 500）。

    **這不是放寬守衛**：守衛擋的是「寫進真實 output/openaver.db」，把預設 db_path 指到
    tmp 正是它訊息裡列的四種修法第一種。形狀照 `tests/unit/test_auto_organize.py::isolated_db`
    的既有慣例（T3 建立）。
    """
    db_path = tmp_path / "t6_organize_failures.db"
    init_db(db_path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db_path)
    return db_path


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


# ── 7. refresh_full 不覆蓋 user_tags ─────────────────────────────────────────

def test_refresh_full_does_not_overwrite_user_tags():
    """mock scraper，呼叫 enrich_single(mode='refresh_full') 後 DB user_tags 不變"""
    from core.database import init_db, VideoRepository
    from core.enricher import enrich_single

    db_path = _make_db()
    try:
        init_db(db_path)
        repo = VideoRepository(db_path)

        # 建立測試影片（暫存檔案）
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            video_path = f.name

        # 預先設定 user_tags
        from core.path_utils import to_file_uri
        path_uri = to_file_uri(video_path)
        v = _make_video(path=path_uri, user_tags=["★5", "足"])
        repo.upsert(v)

        scraper_data = {
            "number": "ABC-001",
            "title": "新タイトル",
            "original_title": "New Title",
            "actors": ["女優A"],
            "cover": "https://example.com/cover.jpg",
            "date": "2024-01-01",
            "maker": "SOD",
            "director": "",
            "series": "",
            "label": "",
            "tags": ["tag1"],
            "sample_images": [],
            "duration": 90,
            "url": "https://example.com/ABC-001",
            "source": "javbus",
        }

        with patch("core.database.connection.get_db_path", return_value=db_path), \
             patch("core.enricher.VideoRepository", return_value=repo):
            enrich_single(
                file_path=path_uri,
                number="ABC-001",
                mode="refresh_full",
                write_nfo=False,
                write_cover=False,
                scraper_data=scraper_data,
            )

        fetched = repo.get_by_path(path_uri)
        assert fetched is not None
        # user_tags 應保留，不被 refresh_full 覆蓋
        assert fetched.user_tags == ["★5", "足"]
    finally:
        if db_path.exists():
            db_path.unlink()
        if os.path.exists(video_path):
            os.unlink(video_path)


# ── 8. _write_nfo() 傳 user_tags ─────────────────────────────────────────────

def test_write_nfo_passes_user_tags_to_generate_nfo():
    """_write_nfo() 傳入 user_tags 後 NFO 含對應元素"""
    from core.enricher import _write_nfo
    from core.database import init_db, VideoRepository

    db_path = _make_db()
    try:
        init_db(db_path)
        repo = VideoRepository(db_path)

        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            video_path = f.name

        from core.path_utils import to_file_uri
        path_uri = to_file_uri(video_path)
        v = _make_video(path=path_uri, user_tags=["評5", "時間印"])
        repo.upsert(v)

        meta = {
            "title": "テスト",
            "original_title": "",
            "actresses": [],
            "tags": [],
            "release_date": "2024-01-01",
            "maker": "SOD",
            "url": "",
            "director": "",
            "duration": None,
            "series": "",
            "label": "",
        }

        with patch("core.database.connection.get_db_path", return_value=db_path), \
             patch("core.enricher.VideoRepository", return_value=repo):
            _write_nfo(
                fs_path=video_path,
                number="ABC-001",
                meta=meta,
                write_nfo=True,
                overwrite_existing=True,
                has_subtitle=False,
            )

        nfo_path = str(Path(video_path).with_suffix(".nfo"))
        try:
            content = Path(nfo_path).read_text(encoding="utf-8")
            assert "<user_tag>評5</user_tag>" in content
            assert "<user_tag>時間印</user_tag>" in content
        finally:
            if os.path.exists(nfo_path):
                os.unlink(nfo_path)
    finally:
        if db_path.exists():
            db_path.unlink()
        if os.path.exists(video_path):
            os.unlink(video_path)


# ── T5: organize_file 分離 + scrape_single DB upsert ─────────────────────────

def test_organize_file_separates_user_tags_in_nfo():
    """T5-RED1: organize_file 呼叫 generate_nfo 時 user_tags 分開寫 <user_tag>，不混入 <tag>"""
    import tempfile, os, shutil as _shutil
    from pathlib import Path
    from unittest.mock import patch

    # 獨立暫存夾：organize_file 會真的搬檔（T0 起改用 os.replace ＋ O_EXCL 佔位），
    # 產物若落在共用的系統暫存夾，同檔其他測試會撞到既有目標而被判 duplicate。
    work_dir = tempfile.mkdtemp(prefix="user_tags_organize_")
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False, dir=work_dir) as f:
        video_path = f.name

    from core.organizer import generate_nfo as real_generate_nfo
    captured_nfo_path = []

    def fake_generate_nfo(**kwargs):
        path = kwargs.get('output_path', '')
        captured_nfo_path.append(path)
        return real_generate_nfo(**kwargs)

    try:
        metadata = {
            'number': 'ABC-001',
            'title': 'テスト',
            'original_title': '',
            'actors': [],
            'tags': ['HD', '單體作品'],
            'user_tags': ['★5', '足'],
            'date': '2024-01-01',
            'maker': 'SOD',
            'url': '',
            'director': '',
            'duration': None,
            'series': '',
            'label': '',
            'cover': '',
            'sample_images': [],
        }

        scraper_config = {
            'output_dir': work_dir,
            'folder_name_template': '{number}',
        }

        with patch('core.organizer.shutil.move') as mock_move, \
             patch('core.organizer.download_image') as mock_dl, \
             patch('core.organizer.generate_nfo', side_effect=fake_generate_nfo):
            mock_move.return_value = None

            from core.organizer import organize_file
            result = organize_file(video_path, metadata, scraper_config)

        assert len(captured_nfo_path) > 0, "generate_nfo 沒被呼叫"
        nfo_path = captured_nfo_path[0]
        assert os.path.exists(nfo_path), f"NFO 不存在: {nfo_path}"

        content = Path(nfo_path).read_text(encoding='utf-8')

        assert '<user_tag>★5</user_tag>' in content, "★5 應在 <user_tag>"
        assert '<user_tag>足</user_tag>' in content, "足 應在 <user_tag>"
        assert '<tag>★5</tag>' not in content, "★5 不應在 <tag>"
        assert '<tag>足</tag>' not in content, "足 不應在 <tag>"

        if os.path.exists(nfo_path):
            os.unlink(nfo_path)
    finally:
        _shutil.rmtree(work_dir, ignore_errors=True)


def test_scrape_single_wsl_mapped_dir_user_tags_uses_mapped_namespace(monkeypatch):
    """TASK-91b-T1（axis-B 子形狀 ii，scraper.py:180 live bug 回歸）。

    WSL + gallery.path_mappings 下，organize_file 產出的 new_filename 是裸本機路徑
    （非 DB URI）。scrape_single 必須用 to_file_uri(new_filename, path_mappings) 建
    DB key（forward-map），才能命中既有 mapped 命名空間 DB row；否則
    repo.get_by_path 落非 mapped key → miss → 既有 user_tags 被靜默遺失（不會產生
    幽靈 row，update_user_tags 是純 UPDATE，0 行生效）。

    修前 RED：get_by_path/update_user_tags 收到 unmapped file:///mnt/nas/share/...
    key，existing_user_tags 恆 []，merged 只有新值、遺失既有 '★5'。
    修後 GREEN：兩者收到 mapped file:///...NAS/share/... key，merged 為既有 ∪ 新值。
    """
    import core.path_utils as path_utils_module
    from fastapi.testclient import TestClient
    # gotcha: CURRENT_ENV 是 core.path_utils 的 module-global，to_file_uri/
    # uri_to_local_fs_path 皆在同模組內查找，patch 該模組單一 binding 即可
    # （scraper.py 只 import 函式、未 import CURRENT_ENV 本身，無需雙重 patch）。
    monkeypatch.setattr(path_utils_module, 'CURRENT_ENV', 'wsl')

    # 注意：local prefix 不可用 /mnt/X（to_file_uri 會先吃 WSL-mount 規則、
    # 不會進 path_mappings fallback 分支），故用 /home/user/nas/share（比照
    # test_readonly_producer.py 既有 WSL+mapping 測試慣例）。
    path_mappings = {"/home/user/nas/share": "//NAS/share"}
    new_filename = "/home/user/nas/share/ABC-002/ABC-002.mp4"
    mapped_uri = to_file_uri(new_filename, path_mappings)
    # sanity: 映射確實改變命名空間（否則本測試無意義，測不出 bug）
    unmapped_uri = to_file_uri(new_filename)
    assert mapped_uri != unmapped_uri

    stored_tags = {mapped_uri: ["★5"]}

    def _get_by_path(path_uri):
        if path_uri in stored_tags:
            v = MagicMock()
            v.user_tags = list(stored_tags[path_uri])
            return v
        return None

    def _update_user_tags(path_uri, tags, **_kwargs):
        stored_tags[path_uri] = list(tags)
        return True

    mock_repo = MagicMock()
    mock_repo.get_by_path.side_effect = _get_by_path
    mock_repo.update_user_tags.side_effect = _update_user_tags

    fake_result = {
        'success': True,
        'duplicate': False,
        'new_filename': new_filename,
        'new_folder': '/home/user/nas/share/ABC-002',
        'original_path': new_filename,
        'cover_path': '',
        'nfo_path': '',
    }
    fake_config = {'scraper': {}, 'gallery': {'path_mappings': path_mappings}}

    with patch('web.routers.scraper.organize_file', return_value=fake_result), \
         patch('web.routers.scraper.VideoRepository', return_value=mock_repo), \
         patch('web.routers.scraper.load_config', return_value=fake_config):
        from web.app import app
        client = TestClient(app)
        resp = client.post('/api/scrape-single', json={
            'file_path': new_filename,
            'number': 'ABC-002',
            'metadata': {
                'number': 'ABC-002',
                'title': 'テスト',
                'tags': ['HD'],
                'user_tags': ['時間印'],
                'cover': '',
            },
        })

    assert resp.status_code == 200
    assert mock_repo.get_by_path.call_count >= 1
    for c in mock_repo.get_by_path.call_args_list:
        assert c[0] == (mapped_uri,), f"get_by_path 應只查 {mapped_uri!r}，實際: {c}"
    mock_repo.update_user_tags.assert_called_once()
    call_args = mock_repo.update_user_tags.call_args
    assert call_args[0][0] == mapped_uri, (
        f"update_user_tags 的 path 應落 mapped 命名空間 {mapped_uri!r}，"
        f"實際: {call_args[0][0]!r}"
    )
    merged = call_args[0][1]
    assert set(merged) == {"★5", "時間印"}, f"既有 tags 應與新值聯集，實際: {merged}"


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


def _setup_scrape_env(tmp_path, monkeypatch, db_path, kind: str, path_mappings=None):
    """建立 CD-9 測試共用的目錄、影片檔與 config monkeypatch。"""
    lib = tmp_path / "lib"
    out = tmp_path / "out"
    lib.mkdir(exist_ok=True)
    out.mkdir(exist_ok=True)
    mappings = path_mappings if path_mappings is not None else {}

    if kind == "same":
        video = lib / "ABC-001.mp4"
        create_folder = False
    elif kind == "inlib":
        video = lib / "ABC-001.mp4"
        create_folder = True
    elif kind == "outlib":
        video = out / "ABC-001.mp4"
        create_folder = True
    else:
        raise ValueError(f"unknown kind: {kind}")

    video.write_bytes(b"fake-video")
    cfg = {
        "scraper": {
            "folder_format": "{num}",
            "filename_format": "{num}",
            "download_cover": True,
            "suffix_keywords": [],
            "external_manager": "off",
            "max_title_length": 50,
            "max_filename_length": 120,
            "create_folder": create_folder,
        },
        "gallery": {
            "directories": [str(lib)],
            "path_mappings": mappings,
        },
    }
    monkeypatch.setattr("web.routers.scraper.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: cfg)
    monkeypatch.setattr("core.db_inflow.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.scraper._post_ingest_after_scrape", lambda *a, **k: None)
    monkeypatch.setattr("web.routers.scraper._media_probe_after_scrape", lambda *a, **k: None)
    return video, lib, out, mappings


def _post_scrape(video: Path):
    from fastapi.testclient import TestClient
    from web.app import app
    client = TestClient(app)
    resp = client.post("/api/scrape-single", json={
        "file_path": str(video),
        "number": "ABC-001",
        "metadata": {"number": "ABC-001", "title": "T", "cover": "http://example.invalid/c.jpg"},
    })
    assert resp.status_code == 200
    return resp.json()


@pytest.mark.parametrize("case", ["db_only", "nfo_only", "db_read_raises"])
def test_scrape_single_keeps_preexisting_user_tags(tmp_path, monkeypatch, _t6_isolated_failure_db, case):
    """整理／重做時，只在 DB、只在舊 NFO、或 DB 讀丟例外時既有標籤都跟著走。"""
    from core.database import VideoRepository
    import core.path_utils as path_utils_module

    db_path = _t6_isolated_failure_db
    repo = VideoRepository(db_path)

    if case == "db_only":
        monkeypatch.setattr(path_utils_module, "CURRENT_ENV", "wsl")
        mappings = {str(tmp_path): "//NAS/share"}
        video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, "outlib", mappings)
        mapped_uri = to_file_uri(str(video), mappings)
        assert mapped_uri != to_file_uri(str(video))
        repo.upsert(_make_video(path=mapped_uri, user_tags=["A"]))
    elif case == "nfo_only":
        video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, "inlib")
        _write_seed_nfo(video, ["A"])
    else:
        video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, "inlib")
        _write_seed_nfo(video, ["A"])
        real_repo_cls = VideoRepository

        class _FailingReadRepo(real_repo_cls):
            def get_by_path(self, path_uri):
                raise RuntimeError("boom")

        monkeypatch.setattr("web.routers.scraper.VideoRepository", _FailingReadRepo)

    monkeypatch.setattr("core.organizer.download_image", lambda *a, **k: False)
    body = _post_scrape(video)
    assert body["success"] is True, body
    nfo_tags = _read_nfo_tags(body["nfo_path"])
    assert "A" in nfo_tags
    if case == "nfo_only":
        new_row = repo.get_by_path(to_file_uri(body["new_filename"], mappings))
        assert new_row is not None
        assert "A" in new_row.user_tags


@pytest.mark.parametrize(
    "case",
    [
        "same",
        "inlib",
        "outlib",
        "outlib_new_path",
        "inlib_step2_union",
        "same_no_row",
        "inlib_inflow_failed",
    ],
)
def test_scrape_single_respects_tag_edits_made_mid_organize(
    tmp_path, monkeypatch, _t6_isolated_failure_db, case
):
    """整理途中回報成功的加／刪標籤不會被收尾或入庫蓋掉。"""
    from core.database import VideoRepository
    from web.routers.collection import UserTagsRequest, post_user_tags

    db_path = _t6_isolated_failure_db
    repo = VideoRepository(db_path)

    kind_map = {
        "same": "same",
        "inlib": "inlib",
        "outlib": "outlib",
        "outlib_new_path": "outlib",
        "inlib_step2_union": "inlib",
        "same_no_row": "same",
        "inlib_inflow_failed": "inlib",
    }
    video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, kind_map[case])
    old_uri = to_file_uri(str(video), mappings)

    if case in ("same", "inlib", "outlib", "outlib_new_path", "inlib_inflow_failed"):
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
        if case in ("same", "inlib", "outlib"):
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
        return False

    monkeypatch.setattr("core.organizer.download_image", _mid_hook)

    if case == "inlib_inflow_failed":
        def _failing_inflow(target_file, old_file_path=None):
            nfo = Path(target_file).with_suffix(".nfo")
            inflow_nfo_tags.append(_read_nfo_tags(nfo) if nfo.exists() else [])
            return "failed"

        monkeypatch.setattr("web.routers.scraper.try_inflow_upsert", _failing_inflow)

    body = _post_scrape(video)
    assert body["success"] is True, body
    assert hook_called == [True]
    assert mid_results and all(r.get("success") is True for r in mid_results), mid_results

    nfo_tags = _read_nfo_tags(body["nfo_path"])
    new_uri = to_file_uri(body["new_filename"], mappings)

    if case == "same":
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


def test_first_tag_on_unindexed_video_keeps_nfo_tags(tmp_path, monkeypatch, _t6_isolated_failure_db):
    """未進片庫但已有 NFO 的片貼第一個標籤時保留舊 NFO 標籤，後續移除並整理不會復活。"""
    from core.database import VideoRepository
    from web.routers.collection import UserTagsRequest, post_user_tags

    db_path = _t6_isolated_failure_db
    repo = VideoRepository(db_path)
    video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, "inlib")
    nfo = _write_seed_nfo(video, ["A"])
    old_uri = to_file_uri(str(video), mappings)

    res_add = post_user_tags(UserTagsRequest(file_path=str(video), add=["B"]))
    assert res_add["success"] is True, res_add
    assert set(repo.get_by_path(old_uri).user_tags) == {"A", "B"}
    assert set(_read_nfo_tags(nfo)) == {"A", "B"}

    res_rem = post_user_tags(UserTagsRequest(file_path=str(video), remove=["A"]))
    assert res_rem["success"] is True, res_rem

    monkeypatch.setattr("core.organizer.download_image", lambda *a, **k: False)
    body = _post_scrape(video)
    assert body["success"] is True, body
    assert _read_nfo_tags(body["nfo_path"]) == ["B"]
    assert repo.get_by_path(to_file_uri(body["new_filename"], mappings)).user_tags == ["B"]


def test_scrape_single_holds_nfo_lock_while_settling_tags(tmp_path, monkeypatch, _t6_isolated_failure_db):
    """收尾讀舊列到入庫全程持有 hold_nfo_write，兩個時點貼標籤都必須等鎖。"""
    import threading
    import web.routers.collection as collection_mod
    import web.routers.scraper as scraper_mod
    from core.database import VideoRepository

    db_path = _t6_isolated_failure_db
    real_repo_cls = VideoRepository
    real_repo = real_repo_cls(db_path)
    video, _, _, mappings = _setup_scrape_env(tmp_path, monkeypatch, db_path, "same")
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
        snap_tags = list(real_repo.get_by_path(old_uri).user_tags)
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
        after_tags = list(real_repo.get_by_path(old_uri).user_tags)
        after_nfo = nfo_path.read_bytes() if nfo_path.exists() else None
        observations.append((arrived, t.is_alive(), snap_tags == after_tags and snap_nfo == after_nfo))

    armed = {"value": False}
    real_organize = scraper_mod.organize_file

    def _wrap_organize(*a, **k):
        res = real_organize(*a, **k)
        armed["value"] = True
        return res

    class _ProbingRepo(real_repo_cls):
        def get_by_path(self, path_uri):
            if armed["value"] and path_uri == old_uri:
                armed["value"] = False
                row = super().get_by_path(path_uri)
                _probe("C")
                return row
            return super().get_by_path(path_uri)

    real_inflow = scraper_mod.try_inflow_upsert

    def _wrap_inflow(*a, **k):
        _probe("D")
        return real_inflow(*a, **k)

    monkeypatch.setattr("core.organizer.download_image", lambda *a, **k: False)
    monkeypatch.setattr(scraper_mod, "organize_file", _wrap_organize)
    monkeypatch.setattr(scraper_mod, "VideoRepository", _ProbingRepo)
    monkeypatch.setattr(scraper_mod, "try_inflow_upsert", _wrap_inflow)

    body = _post_scrape(video)
    for t in threads:
        t.join(timeout=10)

    assert body["success"] is True, body
    assert all(r.get("success") is True for r in post_results), post_results
    assert len(observations) == 2, observations
    assert observations == [(True, True, True), (True, True, True)], observations
    assert {"C", "D"}.issubset(set(real_repo.get_by_path(old_uri).user_tags))
    assert {"C", "D"}.issubset(set(_read_nfo_tags(body["nfo_path"])))


# ── NFO updater ───────────────────────────────────────────────────────────────

