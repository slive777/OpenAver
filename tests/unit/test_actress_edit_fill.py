"""TASK-220-T3d：換主名後補空欄（fill_from_web）預算①～③。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from core.database import Actress, ActressRepository, AliasRepository, init_db
from core.organizer import sanitize_filename
from core.scrapers.actress.orchestrator import ProfileResult


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "actress_edit_fill.db"
    init_db(path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: path)
    return path


@pytest.fixture
def gfriends_dir(tmp_path, monkeypatch):
    d = tmp_path / "Gfriends"
    d.mkdir()
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", d)
    return d


def _card(db_path, name: str, **fields) -> None:
    ActressRepository(db_path).save(Actress(name=name, **fields))


def _group(db_path, primary: str, aliases: list[str]) -> None:
    AliasRepository(db_path).add(primary, aliases)


def _write_photo(gfriends_dir: Path, name: str, data: bytes = b"photo-bytes") -> Path:
    path = gfriends_dir / f"{sanitize_filename(name)}.jpg"
    path.write_bytes(data)
    return path


def _row_dict(db_path, name: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(actresses)").fetchall()]
        row = conn.execute(
            f"SELECT {', '.join(cols)} FROM actresses WHERE name = ?", (name,)
        ).fetchone()
        assert row is not None
        return dict(zip(cols, row, strict=True))
    finally:
        conn.close()


def _snap_aliases(db_path):
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT primary_name, aliases, source FROM actress_aliases ORDER BY primary_name"
        ).fetchall()
        return [(p, json.loads(a) if a else [], s) for p, a, s in rows]
    finally:
        conn.close()


def _row_without_updated(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "updated_at"}


_ALL_UNREACHABLE = {
    "wiki": "unreachable",
    "xcity": "unreachable",
    "graphis": "unreachable",
    "avbase": "unreachable",
}


def _ok_profile(**text_overrides) -> dict:
    text = {
        "birth": "1990-01-01",
        "height": "170cm",
        "cup": "E",
        "hometown": "Osaka",
        "hobby": "reading",
        "agency": "AgencyX",
        "debut_work": "ABC-001",
        "tags": ["tag-a"],
        "nickname": "Nico",
        "blog_url": "https://example.test/blog",
        "official_url": "https://example.test/official",
        "bust": "90",
        "waist": "60",
        "hip": "88",
    }
    text.update(text_overrides)
    return {
        "name_en": "Test En",
        "text": text,
        "photo_url": None,
        "photo_source": None,
        "primary_text_source": "wiki",
        "source_status": {
            "wiki": "ok",
            "xcity": "not_found",
            "graphis": "not_found",
            "avbase": "not_found",
        },
    }


# ---------------------------------------------------------------------------
# 預算①：只補空欄（含寫入當下判斷 INV-6）
# ---------------------------------------------------------------------------

def test_fill_only_empty_fields(db_path, gfriends_dir, monkeypatch):
    from core import actress_edit as ae

    name = "FillA"
    _card(
        db_path, name,
        cup="C",
        hometown="Tokyo",
        tags=[],
        primary_text_source="local",
    )
    repo = ActressRepository(db_path)
    repo.set_user_rating(name, 2)
    repo.update_manual_focal(name, "0.4123,0.3456")
    _group(db_path, name, ["AliasA"])
    aliases_before = _snap_aliases(db_path)
    before = _row_dict(db_path, name)
    assert before["height"] in (None, "")
    assert before["tags"] in (None, "", "[]")
    assert before["cup"] == "C"
    assert before["hometown"] == "Tokyo"

    profile = _ok_profile()

    def _stub_profile(n, makers=None):
        ActressRepository(db_path).update_fields(name, {"height": "158cm"})
        return ProfileResult(data=profile, timed_out=False, source_status=profile["source_status"])

    download = MagicMock(return_value=False)
    monkeypatch.setattr(ae, "get_actress_profile", _stub_profile, raising=False)
    monkeypatch.setattr(ae, "download_actress_photo", download, raising=False)

    status, body = ae.fill_from_web(name)
    assert status == 200
    assert body["success"] is True
    assert "actress" not in body

    after = _row_dict(db_path, name)
    assert after["height"] == "158cm"
    assert after["cup"] == "C"
    assert after["hometown"] == "Tokyo"
    assert after["birth"] == "1990-01-01"
    assert after["name_en"] == "Test En"
    assert json.loads(after["tags"]) == ["tag-a"]
    assert after["user_rating"] == 2
    assert after["auto_focal"] == "0.4123,0.3456"
    assert after["crop_mode"] == before["crop_mode"]
    assert after["primary_text_source"] == "wiki"
    assert _snap_aliases(db_path) == aliases_before
    assert "height" not in body["filled"]
    assert "cup" not in body["filled"]
    assert "hometown" not in body["filled"]
    assert "birth" in body["filled"]
    assert "tags" in body["filled"]
    assert "name_en" in body["filled"]
    assert download.call_count == 0


# ---------------------------------------------------------------------------
# 預算②：照片條件（缺才下；已有不動）
# ---------------------------------------------------------------------------

def test_photo_only_when_missing(db_path, gfriends_dir, monkeypatch):
    from core import actress_edit as ae
    from core.actress_photo import get_local_photo_path

    # --- 已有照片：零呼叫、位元組不變 ---
    name_has = "HasPhoto"
    _card(db_path, name_has, photo_source="upload")
    original = b"hand-picked-bytes-unique"
    _write_photo(gfriends_dir, name_has, original)
    assert get_local_photo_path(name_has) is not None

    profile_has = {
        "name_en": None,
        "text": {"height": "160cm"},
        "photo_url": "https://example.test/new.jpg",
        "photo_source": "gfriends",
        "primary_text_source": "wiki",
        "source_status": {"wiki": "ok", "xcity": "ok", "graphis": "ok", "avbase": "ok"},
    }
    download = MagicMock(return_value=True)
    monkeypatch.setattr(
        ae, "get_actress_profile",
        lambda n, makers=None: ProfileResult(
            data=profile_has, timed_out=False, source_status=profile_has["source_status"]
        ),
        raising=False,
    )
    monkeypatch.setattr(ae, "download_actress_photo", download, raising=False)

    status, body = ae.fill_from_web(name_has)
    assert status == 200
    assert body["photo_added"] is False
    assert download.call_count == 0
    assert get_local_photo_path(name_has).read_bytes() == original
    assert _row_dict(db_path, name_has)["photo_source"] == "upload"

    # --- 無照片：呼叫一次、檔案落地、photo_source 更新 ---
    name_miss = "NoPhoto"
    _card(db_path, name_miss)
    assert get_local_photo_path(name_miss) is None

    profile_miss = {
        "name_en": None,
        "text": {"cup": "B"},
        "photo_url": "https://example.test/miss.jpg",
        "photo_source": "gfriends",
        "primary_text_source": "wiki",
        "source_status": {"wiki": "ok", "xcity": "ok", "graphis": "ok", "avbase": "ok"},
    }
    downloaded = b"downloaded-from-web"

    def _fake_download(n, url, source, *, only_if_missing=False):
        path = gfriends_dir / f"{sanitize_filename(n)}.jpg"
        path.write_bytes(downloaded)
        return True

    download2 = MagicMock(side_effect=_fake_download)
    monkeypatch.setattr(
        ae, "get_actress_profile",
        lambda n, makers=None: ProfileResult(
            data=profile_miss, timed_out=False, source_status=profile_miss["source_status"]
        ),
        raising=False,
    )
    monkeypatch.setattr(ae, "download_actress_photo", download2, raising=False)

    status2, body2 = ae.fill_from_web(name_miss)
    assert status2 == 200
    assert body2["photo_added"] is True
    assert download2.call_count == 1
    assert download2.call_args.kwargs.get("only_if_missing") is True
    landed = get_local_photo_path(name_miss)
    assert landed is not None
    assert landed.read_bytes() == downloaded
    assert _row_dict(db_path, name_miss)["photo_source"] == "gfriends"


# ---------------------------------------------------------------------------
# PR#319 Codex P2：下載途中使用者選圖 → 不覆蓋、photo_source 不變
# ---------------------------------------------------------------------------

def _synth_jpeg_bytes(rgb=(12, 34, 56)) -> bytes:
    from io import BytesIO
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (16, 16), rgb).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_fill_from_web_race_keeps_user_photo_and_source(
    db_path, gfriends_dir, monkeypatch
):
    """need_photo 為真後下載途中使用者寫入照片 → only_if_missing 拒絕覆蓋。

    斷言：照片 bytes 仍是使用者的；DB photo_source 不被改成網路來源。
    GOTCHA：patch 使用端 `core.actress_edit` 的 import binding。
    """
    from unittest.mock import patch

    from core import actress_edit as ae
    from core.actress_photo import get_local_photo_path

    name = "RaceFillPhoto"
    _card(db_path, name, photo_source="upload")
    assert get_local_photo_path(name) is None

    user_bytes = _synth_jpeg_bytes((7, 8, 9))
    web_bytes = _synth_jpeg_bytes((200, 1, 1))
    user_path = gfriends_dir / f"{sanitize_filename(name)}.png"

    profile = {
        "name_en": None,
        "text": {"height": "161cm"},
        "photo_url": "https://raw.githubusercontent.com/race.jpg",
        "photo_source": "gfriends",
        "primary_text_source": "wiki",
        "source_status": {
            "wiki": "ok",
            "xcity": "ok",
            "graphis": "ok",
            "avbase": "ok",
        },
    }
    monkeypatch.setattr(
        ae,
        "get_actress_profile",
        lambda n, makers=None: ProfileResult(
            data=profile, timed_out=False, source_status=profile["source_status"]
        ),
        raising=False,
    )
    # 使用真實 download_actress_photo（fill_from_web 會傳 only_if_missing=True）
    # 不 patch ae.download_actress_photo

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"Content-Type": "image/jpeg"}
    mock_resp.content = web_bytes

    def _get_mid_user_upload(*_a, **_k):
        user_path.write_bytes(user_bytes)
        return mock_resp

    with patch("core.actress_photo.requests.get", side_effect=_get_mid_user_upload):
        status, body = ae.fill_from_web(name)

    assert status == 200
    assert body["photo_added"] is False
    assert user_path.exists()
    assert user_path.read_bytes() == user_bytes
    assert get_local_photo_path(name).read_bytes() == user_bytes
    assert _row_dict(db_path, name)["photo_source"] == "upload"
    assert not (gfriends_dir / f"{sanitize_filename(name)}.jpg").exists()


# ---------------------------------------------------------------------------
# 預算③：失敗不影響卡＋原因傳遞
# ---------------------------------------------------------------------------

def test_fetch_failure_keeps_card_and_reports_notice(db_path, gfriends_dir, monkeypatch):
    from core import actress_edit as ae

    name = "FailCard"
    _card(
        db_path, name,
        height="165cm",
        cup="D",
        hometown="Kyoto",
        tags=["keep"],
        photo_source="local_crop",
        primary_text_source="wiki",
    )
    repo = ActressRepository(db_path)
    repo.set_user_rating(name, 3)
    repo.update_manual_focal(name, "0.1111,0.2222")
    _group(db_path, name, ["FailAlias"])
    photo = _write_photo(gfriends_dir, name, b"keep-photo-bytes")
    before = _row_dict(db_path, name)
    aliases_before = _snap_aliases(db_path)
    photo_before = photo.read_bytes()

    download = MagicMock(return_value=True)
    monkeypatch.setattr(
        ae, "get_actress_profile",
        lambda n, makers=None: ProfileResult(
            data=None, timed_out=False, source_status=dict(_ALL_UNREACHABLE)
        ),
        raising=False,
    )
    monkeypatch.setattr(ae, "download_actress_photo", download, raising=False)

    status, body = ae.fill_from_web(name)
    assert status == 200
    assert body["success"] is True
    assert body["filled"] == []
    assert body["photo_added"] is False
    assert body["fetch_notice"] is not None
    assert body["fetch_notice"]["card_created"] is False
    assert body["fetch_notice"]["sources"] == {
        "wiki": "unreachable",
        "xcity": "unreachable",
        "graphis": "unreachable",
        "avbase": "unreachable",
    }
    assert download.call_count == 0
    assert _row_without_updated(_row_dict(db_path, name)) == _row_without_updated(before)
    assert _snap_aliases(db_path) == aliases_before
    assert photo.read_bytes() == photo_before
