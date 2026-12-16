"""
test_favorite_sync.py — T3: Favorite 同步

測試 POST /api/actresses/favorite 成功後自動呼叫
AliasRepository.sync_from_favorite()。

策略：TestClient + monkeypatch mock 所有外部依賴。
"""
from collections import namedtuple
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# 共用 stub helpers
# ---------------------------------------------------------------------------

ProfileResult = namedtuple("ProfileResult", ["data", "timed_out"])


def _make_profile(name="橋本ありな", aliases=None):
    """建立假 scraper profile"""
    return {
        "name": name,
        "name_en": "Arina Hashimoto",
        "photo_url": None,
        "photo_source": None,
        "primary_text_source": "xcity",
        "text": {
            "birth": "1998-08-19",
            "aliases": aliases or [],
        },
    }


def _make_actress_mock(name="橋本ありな", aliases=None):
    """建立假 Actress-like MagicMock（DB re-read 後的值）"""
    actress = MagicMock()
    actress.name = name
    actress.name_en = "Arina Hashimoto"
    actress.birth = "1998-08-19"
    actress.height = None
    actress.cup = None
    actress.bust = None
    actress.waist = None
    actress.hip = None
    actress.hometown = None
    actress.hobby = None
    actress.aliases = aliases if aliases is not None else []
    actress.agency = None
    actress.debut_work = None
    actress.tags = []
    actress.nickname = None
    actress.blog_url = None
    actress.official_url = None
    actress.photo_source = None
    actress.primary_text_source = "xcity"
    actress.auto_focal = ''
    actress.crop_mode = 'auto'
    actress.user_rating = 0
    actress.created_at = datetime(2026, 4, 13)
    return actress


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_alias_repo():
    """Mock AliasRepository instance"""
    repo = MagicMock()
    repo.sync_from_favorite.return_value = {"primary_name": "橋本ありな", "skipped_aliases": []}
    return repo


@pytest.fixture
def mock_actress_repo():
    """Mock ActressRepository instance"""
    repo = MagicMock()
    repo.exists.return_value = False
    actress = _make_actress_mock()
    repo.get_by_name.return_value = actress
    repo.count_videos_for_actress.return_value = 0
    repo.count_videos_for_actress_names.return_value = 0
    return repo


@pytest.fixture
def client(mock_alias_repo, mock_actress_repo, monkeypatch):
    """
    TestClient — monkeypatch 所有 actress router 外部依賴：
    - init_db (no-op)
    - ActressRepository → mock_actress_repo
    - AliasRepository → mock_alias_repo
    - get_cached_profile → None（觸發 scraper）
    - get_actress_profile → dummy profile
    - download_actress_photo → False
    - get_local_photo_path → None
    """
    monkeypatch.setattr("web.routers.actress.init_db", lambda *a, **kw: None)
    monkeypatch.setattr(
        "web.routers.actress.ActressRepository",
        lambda *a, **kw: mock_actress_repo,
    )
    monkeypatch.setattr(
        "web.routers.actress.AliasRepository",
        lambda *a, **kw: mock_alias_repo,
    )
    # T1：_actress_to_response → alias_view_for_name 走 core.actress_edit 的 binding
    mock_alias_repo.get_by_primary.return_value = None
    mock_alias_repo.find_by_alias.return_value = None
    monkeypatch.setattr(
        "core.actress_edit.AliasRepository",
        lambda *a, **kw: mock_alias_repo,
    )
    monkeypatch.setattr(
        "web.routers.actress.get_cached_profile",
        lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        "web.routers.actress.get_actress_profile",
        lambda *a, **kw: ProfileResult(data=_make_profile(), timed_out=False),
    )
    monkeypatch.setattr(
        "web.routers.actress.download_actress_photo",
        lambda *a, **kw: False,
    )
    monkeypatch.setattr(
        "web.routers.actress.get_local_photo_path",
        lambda *a, **kw: None,
    )
    # suppress load_prefix_mapping side effects
    monkeypatch.setattr(
        "web.routers.actress.load_prefix_mapping",
        lambda *a, **kw: {},
    )
    from web.app import app
    return TestClient(app)


# ---------------------------------------------------------------------------
# 1. Happy path — sync called with correct args, response has skipped_aliases
# ---------------------------------------------------------------------------

class TestFavoriteSyncHappyPath:
    """正常收藏後 sync 被呼叫，response 含 skipped_aliases"""

    def test_sync_called_with_name_and_aliases(self, client, mock_alias_repo, mock_actress_repo):
        """favorite 成功 → sync_from_favorite(name, aliases) 被呼叫一次"""
        # actress.aliases 包含兩個 alias
        actress = _make_actress_mock(aliases=["新ありな", "アリス"])
        mock_actress_repo.get_by_name.return_value = actress

        resp = client.post("/api/actresses/favorite", json={"name": "橋本ありな"})
        assert resp.status_code == 200

        mock_alias_repo.sync_from_favorite.assert_called_once_with(
            "橋本ありな", ["新ありな", "アリス"]
        )


# ---------------------------------------------------------------------------
# 2. Empty aliases — sync still called with []
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 3. Sync returns skipped_aliases → response includes them
# ---------------------------------------------------------------------------

class TestFavoriteSyncSkippedAliases:
    """sync 回傳有衝突的 alias → response skipped_aliases 列出"""

    def test_skipped_aliases_passed_to_response(self, client, mock_alias_repo):
        """sync 回傳 skipped=['アリス'] → response skipped_aliases=['アリス']"""
        mock_alias_repo.sync_from_favorite.return_value = {
            "primary_name": "橋本ありな",
            "skipped_aliases": ["アリス"],
        }
        resp = client.post("/api/actresses/favorite", json={"name": "橋本ありな"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["skipped_aliases"] == ["アリス"]


# ---------------------------------------------------------------------------
# 4. Sync raises exception → favorite still succeeds (200), logged warning
# ---------------------------------------------------------------------------

class TestFavoriteSyncException:
    """sync 拋例外 → favorite 仍回 200，skipped_aliases=[]"""

    def test_sync_exception_does_not_block_favorite(self, client, mock_alias_repo):
        """sync_from_favorite 拋 RuntimeError → response 200, success True"""
        mock_alias_repo.sync_from_favorite.side_effect = RuntimeError("DB locked")
        resp = client.post("/api/actresses/favorite", json={"name": "橋本ありな"})
        assert resp.status_code == 200
        assert resp.json()["success"] is True


