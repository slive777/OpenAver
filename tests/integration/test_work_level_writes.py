"""TASK-198b-T3: 跟作品走的寫入（精選、使用者標籤、AI 標籤回應）。

三版本同資料夾同番號 ABF-348：
  ABF-348.mp4（4K，有 NFO）、ABF-348-C.mkv（中字，有 NFO）、ABF-348-LTX.mkv（無 NFO）。
預設順序由 T1 規則決定（中字→4K 原版→LTX），測試只斷言成員、不斷言 work_user_tags 內順序。
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from core.ai_services.tagging_vocab import load_builtin
from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri

_MINIMAL_NFO = b"""<?xml version='1.0' encoding='utf-8'?>
<movie>
  <title>ABF-348</title>
</movie>
"""


@pytest.fixture(autouse=True)
def _isolate_canonicalize_cache():
    """canonicalize 的模組級 alias map 冷時會連真 DB → 每支測試前後隔離。"""
    from core.similar import canonicalize

    mock_repo = MagicMock()
    mock_repo.get_all.return_value = []
    canonicalize._invalidate_cache()
    with patch("core.database.TagAliasRepository", return_value=mock_repo), \
         patch("core.database.TagBlacklistRepository", return_value=MagicMock(**{"get_all.return_value": []})):
        yield
    canonicalize._invalidate_cache()


@pytest.fixture(autouse=True)
def _isolate_tags_state(monkeypatch):
    """tag_video 會呼叫 tags_state.observe_*（寫 app_meta）→ 不得碰真實預設 DB（G1）。

    meta_set 換成 no-op，並把模組層觀察值歸零（BE-TEST-38）。
    """
    from core.ai_services import tags_state

    monkeypatch.setattr(tags_state, "meta_set", lambda key, value: None)
    for name, val in (
        ("unreachable", False), ("last_success_at", None), ("last_persist_mono", None),
        ("notified", False), ("notification_sink", None),
    ):
        monkeypatch.setattr(tags_state._STATE, name, val)


def _nfo_user_tags(nfo: Path) -> set:
    import xml.etree.ElementTree as ET

    return {e.text for e in ET.parse(str(nfo)).getroot().findall("user_tag")}


def _seed_work(tmp_path, monkeypatch, *, cover_for=None, ltx_tags=(), c_tags=(), uhd_tags=()):
    """三版本＋兩份 NFO＋tmp DB 一列一版本＋TestClient。回 dict 供測試用。"""
    from PIL import Image

    db_path = tmp_path / "test_work_level_writes.db"
    init_db(db_path)

    items = {
        "uhd": ("ABF-348.mp4", uhd_tags, True),
        "c": ("ABF-348-C.mkv", c_tags, True),
        "ltx": ("ABF-348-LTX.mkv", ltx_tags, False),
    }
    mp4 = {k: tmp_path / name for k, (name, _, _) in items.items()}
    for p in mp4.values():
        p.write_bytes(b"fake-video")
    nfo = {}
    for key, (name, _, has_nfo) in items.items():
        if has_nfo:
            n = (tmp_path / name).with_suffix(".nfo")
            n.write_bytes(_MINIMAL_NFO)
            nfo[key] = n

    uris = {k: to_file_uri(str(mp4[k])) for k in mp4}
    covers = {}
    if cover_for is not None:
        jpg = tmp_path / "ABF-348-poster.jpg"
        Image.new("RGB", (300, 400), (120, 80, 200)).save(jpg, format="JPEG")
        covers[cover_for] = to_file_uri(str(jpg))
    repo = VideoRepository(db_path)
    for key, (_, tags, _) in items.items():
        repo.upsert(Video(
            path=uris[key],
            number="ABF-348",
            title="ABF-348",
            user_tags=list(tags),
            cover_path=covers.get(key, ""),
        ))

    ai_config = {
        "gallery": {"path_mappings": {}},
        "ai_services": {"tags": {"enabled": True, "provider": "ollama", "model": "m"}},
        "translate": {"ollama": {"url": ""}},
    }
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: ai_config)
    monkeypatch.setattr("web.routers.ai_tags.VideoRepository", lambda *a, **k: repo)
    monkeypatch.setattr("core.ai_services.tagging.VideoRepository", lambda *a, **k: repo)
    monkeypatch.setattr("core.ai_services.tagging.load_config", lambda: ai_config)

    from web.app import app
    client = TestClient(app)
    return {"client": client, "repo": repo, "uris": uris, "nfo": nfo, "db_path": db_path}


def _ratings(repo, uris):
    return {k: repo.get_by_path(u).user_rating for k, u in uris.items()}


def _tags(repo, uris):
    return {k: list(repo.get_by_path(u).user_tags) for k, u in uris.items()}


def test_pick_and_unpick_apply_to_every_version_of_the_work(tmp_path, monkeypatch):
    """使用者在中字版按取消精選 → 三版的星一起沒了；再按精選 → 三版都亮。"""
    seed = _seed_work(tmp_path, monkeypatch)
    client, repo, uris = seed["client"], seed["repo"], seed["uris"]

    repo.set_user_rating_bulk(list(uris.values()), 0)
    assert repo.set_user_rating_bulk([uris["ltx"]], 1) == {uris["ltx"]: True}
    assert _ratings(repo, uris) == {"uhd": 1, "c": 1, "ltx": 1}

    resp = client.post("/api/user-rating", json={"file_path": uris["c"], "picked": False})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert _ratings(repo, uris) == {"uhd": 0, "c": 0, "ltx": 0}

    resp = client.post("/api/user-rating", json={"paths": [uris["c"], uris["uhd"]], "picked": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["tier"] == "gold"
    assert data["results"] == [
        {"path": uris["c"], "ok": True},
        {"path": uris["uhd"], "ok": True},
    ]
    assert data["changed"] == 1
    assert _ratings(repo, uris) == {"uhd": 3, "c": 3, "ltx": 3}


def test_user_tags_follow_the_work_without_creating_nfo(tmp_path, monkeypatch):
    """使用者在 4K 版加「想看」→ 三版都有、回應 work_user_tags 含聯集；LTX 版不新增 NFO。"""
    seed = _seed_work(
        tmp_path, monkeypatch, uhd_tags=["★4"], c_tags=["珍藏"], ltx_tags=[],
    )
    client, repo, uris, nfo = seed["client"], seed["repo"], seed["uris"], seed["nfo"]

    assert _tags(repo, uris) == {"uhd": ["★4"], "c": ["珍藏"], "ltx": []}
    before = {p.name for p in tmp_path.glob("*.nfo")}
    assert before == {"ABF-348.mp4".replace(".mp4", ".nfo"), "ABF-348-C.nfo"}

    resp = client.post("/api/user-tags", json={"file_path": uris["uhd"], "add": ["想看"]})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert set(data["user_tags"]) == {"★4", "想看"}
    assert "珍藏" not in data["user_tags"]
    assert set(data["work_user_tags"]) == {"★4", "想看", "珍藏"}
    after = {p.name for p in tmp_path.glob("*.nfo")}
    assert after == before
    assert "想看" in _nfo_user_tags(nfo["uhd"])
    assert "想看" in _nfo_user_tags(nfo["c"])
    for key in uris:
        assert "想看" in repo.get_by_path(uris[key]).user_tags

    resp = client.post("/api/user-tags", json={"file_path": uris["uhd"], "remove": ["想看"]})
    assert resp.status_code == 200
    assert resp.json()["success"] is True
    for key in uris:
        assert "想看" not in repo.get_by_path(uris[key]).user_tags

    import web.routers.collection as collection_mod

    real_apply = collection_mod.apply_user_tags

    def _fake_apply(repo_arg, file_path_arg, *args, **kwargs):
        res = real_apply(repo_arg, file_path_arg, *args, **kwargs)
        if file_path_arg != uris["uhd"] and res.ok:
            res.readonly_no_output = True
        return res

    monkeypatch.setattr(collection_mod, "apply_user_tags", _fake_apply)
    resp = client.post("/api/user-tags", json={"file_path": uris["uhd"], "add": ["想看"]})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert set(data["user_tags"]) == {"★4", "想看"}
    assert data["nfo_updated"] is True
    assert data["readonly_no_output"] is True
    assert data["nfo_write_blocked"] is False

    monkeypatch.setattr(collection_mod, "apply_user_tags", real_apply)
    resp = client.post(
        "/api/user-tags",
        json={"file_path": uris["c"], "add": ["客製"], "ai_tagged": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert "客製" in data["user_tags"]
    assert "客製" in data["work_user_tags"]
    assert "客製" in repo.get_by_path(uris["c"]).user_tags
    assert "客製" not in repo.get_by_path(uris["uhd"]).user_tags
    assert "客製" not in repo.get_by_path(uris["ltx"]).user_tags
    assert "客製" not in _nfo_user_tags(nfo["uhd"])


def test_ai_tag_reply_carries_work_user_tags_and_marks_only_current_version(tmp_path, monkeypatch):
    """使用者在中字版按 AI 標籤 → 回應 work_user_tags 含新字與 LTX 版「想看」；只有中字版記 ai_tagged_at。"""
    seed = _seed_work(tmp_path, monkeypatch, cover_for="c", ltx_tags=["想看"])
    client, repo, uris = seed["client"], seed["repo"], seed["uris"]

    assert _tags(repo, uris)["ltx"] == ["想看"]
    for key in uris:
        assert repo.get_ai_tagged_at(uris[key]) is None

    item = load_builtin()[0]
    reply = '{"tags":[{"tag":"%s","confidence":"high"}]}' % item.model_name
    calls: list = []

    async def fake(conn, system, user_text, poster_uri):
        calls.append((conn, system, user_text, poster_uri))
        return reply

    monkeypatch.setattr("core.ai_services.tagging.vision_chat", fake)

    resp = client.post("/api/ai/tags/videos", json={"file_path": uris["c"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert len(calls) == 1
    assert item.name in body["work_user_tags"]
    assert "想看" in body["work_user_tags"]
    assert repo.get_ai_tagged_at(uris["c"]) is not None
    assert repo.get_ai_tagged_at(uris["uhd"]) is None
    assert repo.get_ai_tagged_at(uris["ltx"]) is None


def test_pick_across_folders_normalizes_number_and_reports_affected_paths(tmp_path, monkeypatch):
    """兩個資料夾、番號只差大小寫與空白 → 點星/改銀/改銅/取消同步兩列並回 affected_paths。"""
    import sqlite3
    from web.app import app

    db_path = tmp_path / "picks_cross_folder.db"
    init_db(db_path)
    d1 = tmp_path / "folder_a"
    d2 = tmp_path / "folder_b"
    d1.mkdir()
    d2.mkdir()
    p1 = d1 / "SSIS-001.mp4"
    p2 = d2 / "ssis-001.mp4"
    p1.write_bytes(b"fake-video")
    p2.write_bytes(b"fake-video")
    u1 = to_file_uri(str(p1))
    u2 = to_file_uri(str(p2))

    repo = VideoRepository(db_path)
    repo.upsert(Video(path=u1, number="SSIS-001", title="a"))
    repo.upsert(Video(path=u2, number=" ssis-001 ", title="b"))

    # 確認插入後兩列的 number 字串真的不同
    conn = sqlite3.connect(str(db_path))
    try:
        nums = {p: n for p, n in conn.execute("SELECT path, number FROM videos").fetchall()}
    finally:
        conn.close()
    assert nums[u1] != nums[u2]
    assert nums[u1].strip().upper() == nums[u2].strip().upper()

    cfg = {"gallery": {"path_mappings": {}}}
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: cfg)
    client = TestClient(app)

    def _sql_ratings():
        r = client.post("/api/collection/sql", json={"sql": "SELECT path, user_rating FROM videos"})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        return {row[0]: row[1] for row in body["rows"]}

    for tier, expected in (("gold", 3), ("silver", 2), ("bronze", 1), ("none", 0)):
        resp = client.post("/api/user-rating", json={"file_path": u1, "tier": tier})
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert _sql_ratings() == {u1: expected, u2: expected}
        assert set(data["affected_paths"]) == {u1, u2}

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT ident, rating FROM video_picks").fetchall()
    finally:
        conn.close()
    assert rows == []


def test_mixed_work_pick_records_number_only(tmp_path, monkeypatch):
    """混合作品點星只記 n:；展示卡分數＝各列最大值；別的資料夾取消同番號 → 兩邊 0、卡片 0。"""
    import sqlite3
    from core.version_group import resolve_works_bulk
    from web.app import app

    db_path = tmp_path / "picks_mixed.db"
    init_db(db_path)
    video_dir = tmp_path / "videos"
    d_mix = video_dir / "mix"
    d_other = video_dir / "other"
    d_mix.mkdir(parents=True)
    d_other.mkdir(parents=True)

    f_cd1 = d_mix / "ABC-123-cd1.mp4"
    f_cd2 = d_mix / "ABC-123-cd2.mp4"
    f_other = d_other / "ABC-123.mp4"
    for f in (f_cd1, f_cd2, f_other):
        f.write_bytes(b"fake-video")

    u_cd1 = to_file_uri(str(f_cd1))
    u_cd2 = to_file_uri(str(f_cd2))
    u_other = to_file_uri(str(f_other))

    repo = VideoRepository(db_path)
    repo.upsert(Video(path=u_cd1, number="ABC-123", title="cd1"))
    repo.upsert(Video(path=u_cd2, number=None, title="cd2"))
    repo.upsert(Video(path=u_other, number="ABC-123", title="other"))

    # 先確認 cd1 和 cd2 真的在同一張卡
    w = resolve_works_bulk(repo, [u_cd1], {})[u_cd1]
    assert w is not None
    card_paths = {m.path for v in w.versions for m in v.members}
    assert {u_cd1, u_cd2}.issubset(card_paths)

    cfg = {
        "gallery": {
            "directories": [str(video_dir)],
            "path_mappings": {},
            "min_size_mb": 0,
            "thumbnail_width": 400,
        },
        "scraper": {"video_extensions": [".mp4", ".mkv"], "image_extensions": [".jpg"]},
    }
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.showcase.load_config", lambda: cfg)
    client = TestClient(app)

    resp = client.post("/api/user-rating", json={"file_path": u_cd1, "tier": "silver"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True

    r_sql = client.post(
        "/api/collection/sql",
        json={"sql": "SELECT path, user_rating FROM videos"},
    )
    assert r_sql.status_code == 200
    sql_map = {row[0]: row[1] for row in r_sql.json()["rows"]}
    assert sql_map[u_cd1] == 2
    assert sql_map[u_other] == 2
    assert sql_map[u_cd2] == 0
    assert set(data["affected_paths"]) == {u_cd1, u_cd2, u_other}

    conn = sqlite3.connect(str(db_path))
    try:
        picks = dict(conn.execute("SELECT ident, rating FROM video_picks").fetchall())
    finally:
        conn.close()
    assert picks == {"n:ABC-123": 2}

    # showcase 卡片分數 == SQL 各列最大值
    r_show = client.get("/api/showcase/videos")
    assert r_show.status_code == 200
    card = next(v for v in r_show.json()["videos"] if v["path"] == u_cd1)
    assert card["user_rating"] == max(sql_map[u_cd1], sql_map[u_cd2]) == 2

    # 另一資料夾取消同番號 → 兩邊副本都 0、卡片 0
    resp2 = client.post("/api/user-rating", json={"file_path": u_other, "tier": "none"})
    assert resp2.status_code == 200
    assert resp2.json()["success"] is True

    r_sql2 = client.post(
        "/api/collection/sql",
        json={"sql": "SELECT path, user_rating FROM videos"},
    )
    sql_map2 = {row[0]: row[1] for row in r_sql2.json()["rows"]}
    assert sql_map2 == {u_cd1: 0, u_cd2: 0, u_other: 0}

    r_show2 = client.get("/api/showcase/videos")
    assert r_show2.status_code == 200
    card2 = next(v for v in r_show2.json()["videos"] if v["path"] == u_cd1)
    assert card2["user_rating"] == 0


@pytest.mark.parametrize("mutation_kind", ["change_number", "delete_all"])
def test_unpick_uses_snapshot_when_members_mutated_mid_request(
    tmp_path, monkeypatch, mutation_kind
):
    """resolve_works_bulk 後、寫入前，同伴列被改番號 Y 或被刪 → 取消只刪 X 與成員位置，不動 Y。"""
    import sqlite3
    import web.routers.collection as collection_mod
    from web.app import app

    db_path = tmp_path / f"picks_mid_{mutation_kind}.db"
    init_db(db_path)
    f1 = tmp_path / "AAA-111-A.mp4"
    f2 = tmp_path / "AAA-111-B.mp4"
    f1.write_bytes(b"fake-video")
    f2.write_bytes(b"fake-video")
    u1 = to_file_uri(str(f1))
    u2 = to_file_uri(str(f2))

    repo = VideoRepository(db_path)
    repo.upsert(Video(path=u1, number="AAA-111", title="a"))
    repo.upsert(Video(path=u2, number="AAA-111", title="b"))

    cfg = {"gallery": {"path_mappings": {}}}
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: cfg)
    client = TestClient(app)

    # 先把 X（AAA-111）與 Y（BBB-222）都種成金星
    assert client.post("/api/user-rating", json={"file_path": u1, "tier": "gold"}).json()["success"] is True
    f_y = tmp_path / "BBB-222.mp4"
    f_y.write_bytes(b"fake-video")
    u_y = to_file_uri(str(f_y))
    repo.upsert(Video(path=u_y, number="BBB-222", title="y"))
    assert client.post("/api/user-rating", json={"file_path": u_y, "tier": "silver"}).json()["success"] is True

    real_resolve = collection_mod.resolve_works_bulk

    def _wrapped_resolve(*args, **kwargs):
        out = real_resolve(*args, **kwargs)
        conn = sqlite3.connect(str(db_path))
        try:
            if mutation_kind == "change_number":
                conn.execute("UPDATE videos SET number = 'BBB-222' WHERE path = ?", (u2,))
            else:
                conn.execute("DELETE FROM videos WHERE path IN (?, ?)", (u1, u2))
            conn.commit()
        finally:
            conn.close()
        return out

    monkeypatch.setattr(collection_mod, "resolve_works_bulk", _wrapped_resolve)
    resp = client.post("/api/user-rating", json={"file_path": u1, "tier": "none"})
    assert resp.status_code == 200
    assert resp.json()["success"] is True

    conn = sqlite3.connect(str(db_path))
    try:
        picks = dict(conn.execute("SELECT ident, rating FROM video_picks").fetchall())
    finally:
        conn.close()
    assert picks == {"n:BBB-222": 2}


def test_part_with_mismatched_suffix_number_does_not_leak_pick(tmp_path, monkeypatch):
    """分段片第二段無 NFO 被檔尾標記猜成 MKX-200 時，精選只認卡片顯示的番號，不波及別部片。"""
    import sqlite3
    from core.gallery_scanner import VideoScanner
    from core.version_group import resolve_works_bulk
    from web.app import app

    scanner = VideoScanner()
    abc2_name = "ABC-123-cd2_MKX200.mp4"
    def2_name = "DEF-456-cd2_MKX200.mp4"
    ghi_name = "GHI-789_MKX200.mp4"
    guessed_abc2 = scanner.find_num_from_filename(abc2_name)
    guessed_def2 = scanner.find_num_from_filename(def2_name)
    guessed_ghi = scanner.find_num_from_filename(ghi_name)
    assert guessed_abc2 == "MKX-200"
    assert guessed_def2 == "MKX-200"
    assert guessed_ghi == "MKX-200"

    db_path = tmp_path / "picks_suffix_leak.db"
    init_db(db_path)
    video_dir = tmp_path / "videos"
    d_abc = video_dir / "abc"
    d_def = video_dir / "def"
    d_ghi = video_dir / "ghi"
    for d in (d_abc, d_def, d_ghi):
        d.mkdir(parents=True)

    files = {
        "abc1": d_abc / "ABC-123-cd1_MKX200.mp4",
        "abc2": d_abc / abc2_name,
        "def1": d_def / "DEF-456-cd1_MKX200.mp4",
        "def2": d_def / def2_name,
        "ghi": d_ghi / ghi_name,
    }
    for f in files.values():
        f.write_bytes(b"fake-video")
    uris = {k: to_file_uri(str(f)) for k, f in files.items()}

    repo = VideoRepository(db_path)
    repo.upsert_batch([
        Video(path=uris["abc1"], number="ABC-123", title="abc1", nfo_mtime=100.0),
        Video(path=uris["abc2"], number=guessed_abc2, title="abc2", nfo_mtime=0.0),
        Video(path=uris["def1"], number="DEF-456", title="def1", nfo_mtime=100.0),
        Video(path=uris["def2"], number=guessed_def2, title="def2", nfo_mtime=0.0),
        Video(path=uris["ghi"], number=guessed_ghi, title="ghi", nfo_mtime=0.0),
    ])

    works = resolve_works_bulk(repo, [uris["abc1"], uris["def1"], uris["ghi"]], {})
    assert {m.path for v in works[uris["abc1"]].versions for m in v.members} == {uris["abc1"], uris["abc2"]}
    assert {m.path for v in works[uris["def1"]].versions for m in v.members} == {uris["def1"], uris["def2"]}

    cfg = {
        "gallery": {
            "directories": [str(video_dir)],
            "path_mappings": {},
            "min_size_mb": 0,
            "thumbnail_width": 400,
        },
        "scraper": {"video_extensions": [".mp4", ".mkv"], "image_extensions": [".jpg"]},
    }
    monkeypatch.setattr("web.routers.collection.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.collection.load_config", lambda: cfg)
    monkeypatch.setattr("web.routers.showcase.get_db_path", lambda: db_path)
    monkeypatch.setattr("web.routers.showcase.load_config", lambda: cfg)
    client = TestClient(app)

    def _read_picks():
        conn = sqlite3.connect(str(db_path))
        try:
            return dict(conn.execute("SELECT ident, rating FROM video_picks").fetchall())
        finally:
            conn.close()

    def _card_state():
        r = client.get("/api/showcase/videos")
        assert r.status_code == 200
        by_path = {v["path"]: (v["number"], v["user_rating"]) for v in r.json()["videos"]}
        return (
            by_path[uris["abc1"]],
            by_path[uris["def1"]],
            by_path[uris["ghi"]],
        )

    assert _card_state() == (("ABC-123", 0), ("DEF-456", 0), ("MKX-200", 0))

    resp = client.post("/api/user-rating", json={"file_path": uris["abc1"], "tier": "gold"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert _read_picks() == {"n:ABC-123": 3}
    assert _card_state() == (("ABC-123", 3), ("DEF-456", 0), ("MKX-200", 0))

    resp = client.post("/api/user-rating", json={"file_path": uris["abc1"], "tier": "none"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert _read_picks() == {}
    assert _card_state() == (("ABC-123", 0), ("DEF-456", 0), ("MKX-200", 0))

    resp = client.post("/api/user-rating", json={"file_path": uris["ghi"], "tier": "gold"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert _read_picks() == {"n:MKX-200": 3}
    assert _card_state() == (("ABC-123", 0), ("DEF-456", 0), ("MKX-200", 3))

    resp = client.post("/api/user-rating", json={"file_path": uris["abc1"], "tier": "gold"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert _read_picks() == {"n:MKX-200": 3, "n:ABC-123": 3}
    assert _card_state() == (("ABC-123", 3), ("DEF-456", 0), ("MKX-200", 3))

    resp = client.post("/api/user-rating", json={"file_path": uris["abc1"], "tier": "none"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert _read_picks() == {"n:MKX-200": 3}
    assert _card_state() == (("ABC-123", 0), ("DEF-456", 0), ("MKX-200", 3))
