"""TASK-234a-T2：瀏覽頁清單留著用——四個獨立不變式。

依主 session 覆寫核准：`test_bad_reads_are_not_kept` 與
`test_star_clicked_while_phone_is_still_waiting` 可替換
`VideoRepository.get_wall_rows` 與 `TagBlacklistRepository.get_all`（plan CD-9）。
"""
import json
import random
import sqlite3
import threading
from urllib.parse import quote, unquote

from core import config as core_config
from core.database import TagAliasRepository, TagBlacklistRepository, Video, VideoRepository
from core.path_utils import to_file_uri

_QUERY_ASCII_TABLE = str.maketrans({i: quote(chr(i), safe="") for i in range(128)})
_URL_FIELDS = ("cover_url", "cover_full_url")


def _to_web_url(url: str) -> str:
    if not url or "?" not in url:
        return url
    base, qs = url.split("?", 1)
    parts = [
        f"{k}={unquote(v).translate(_QUERY_ASCII_TABLE)}" if "=" in pair else pair
        for pair in qs.split("&")
        for k, _, v in (pair.partition("="),)
    ]
    return f"{base}?{'&'.join(parts)}"


def _rewrite_item_urls(item: dict) -> dict:
    out = dict(item)
    for field in _URL_FIELDS:
        if field in out:
            out[field] = _to_web_url(out[field])
    if "sample_images" in out:
        out["sample_images"] = [_to_web_url(u) for u in out["sample_images"]]
    return out


def _to_web_payload(payload: dict) -> dict:
    """只把 cover_url、cover_full_url、sample_images（含 versions 內）轉成網頁編碼。"""
    videos = [
        {**c, "versions": [_rewrite_item_urls(v) for v in c["versions"]]} if c.get("versions") else c
        for c in (_rewrite_item_urls(card) for card in payload.get("videos", []))
    ]
    return {**payload, "videos": videos}


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _get_json(client, url: str, rng: random.Random) -> dict:
    resp = client.get(url, headers={"Accept-Encoding": rng.choice(("gzip", "identity"))})
    assert resp.status_code == 200, (url, resp.status_code, resp.text)
    return json.loads(resp.content.decode("utf-8"))


def _assert_matches(client, rng: random.Random) -> tuple[dict, dict]:
    full = _get_json(client, "/api/showcase/videos", rng)
    web = _get_json(client, "/api/showcase/videos?for=web", rng)
    assert _dump(web) == _dump(_to_web_payload(full)), "web list differs from full rebuild"
    return full, web


def _with_db(db_path, fn):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        res = fn(conn)
        conn.commit()
        return res
    finally:
        conn.close()


def _insert_row(conn: sqlite3.Connection, row: dict) -> None:
    cols = list(row)
    conn.execute(
        f"INSERT INTO videos ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
        [row[c] for c in cols],
    )


def _base_row(path: str, cover_path: str = "", **extra) -> dict:
    """只寫與資料表預設值不同的欄位。"""
    return {
        "path": path, "number": "", "title": "預設標題", "original_title": "orig",
        "actresses": "[]", "maker": "M1", "tags": json.dumps(["劇情", "高畫質"], ensure_ascii=False),
        "sample_images": "[]", "duration": 120, "size_bytes": 1000, "cover_path": cover_path,
        "release_date": "2025-01-01", "mtime": 1700000000.0, "nfo_mtime": 1700000000.0, "has_plot": 1,
        "cover_mtime_ns": 12345 if cover_path else None, "cover_size": 6789 if cover_path else None,
        "media_probe_status": "ok", "media_probe_mtime": 1700000000.0, "media_probe_size": 1000,
        "media_width": 1920, "media_height": 1080, "media_video_format": "h264",
        "media_duration_ms": 7200000, "media_bitrate": 5000000, **extra,
    }


def _seed_library(app_sandbox):
    """約 110 部、17 個資料夾（平放、片%20夾／片 夾、巢狀來源、設定外一個）。"""
    rng = random.Random(23402)
    root = app_sandbox.folder("main")
    nested = root / "nested_src"
    nested.mkdir(parents=True)
    app_sandbox.write_config(
        gallery={"directories": [{"path": str(root)}, {"path": str(nested)}]},
        thumbnail_cache_enabled=False,
    )
    outside = app_sandbox.media / "outside"
    outside_solo = app_sandbox.media / "outside_solo"
    outside_solo.mkdir(parents=True, exist_ok=True)
    names = [
        "flat", "片%20夾", "片 夾", "solo", "inferred", "multi", "parts",
        "no_cover", "no_num", "dir_a", "dir_b", "dir_c", "dir_d", "dir_e", "dir_f",
    ]
    folders = {name: root / name for name in names}
    for f in (*folders.values(), outside):
        f.mkdir(parents=True, exist_ok=True)
    folders["nested_src"], folders["outside"] = nested, outside

    def seed(conn):
        for suffix, num in (("A", "SONE-205"), ("B", "SONE-00205")):
            v, c = folders["inferred"] / f"SONE-205 {suffix}.mp4", folders["inferred"] / f"SONE-205 {suffix}.jpg"
            _insert_row(conn, _base_row(to_file_uri(str(v)), to_file_uri(str(c)), number=num, title=f"推斷 {suffix}", size_bytes=5000, mtime=1700001000.0, nfo_mtime=1700001000.0, media_probe_mtime=1700001000.0, media_probe_size=5000, media_duration_ms=3600000))
        _insert_row(conn, _base_row(to_file_uri(str(folders["solo"] / "SOLO-1.mp4")), to_file_uri(str(folders["solo"] / "SOLO-1.jpg")), number="SOLO-1", title="片%20名"))
        _insert_row(conn, _base_row(to_file_uri(str(folders["solo"] / "SOLO-1 花絮.mp4")), "", number="", title="花絮"))
        for idx, fname in enumerate(("MV-100.mp4", "MV-100-C.mp4", "MV-100-4K.mkv")):
            _insert_row(conn, _base_row(to_file_uri(str(folders["multi"] / fname)), to_file_uri(str(folders["multi"] / "MV-100.jpg")), number="MV-100", title=f"多版本 {idx}", mtime=1700000000.0 + idx * 100))
        for idx in (1, 2):
            _insert_row(conn, _base_row(to_file_uri(str(folders["parts"] / f"PT-200-cd{idx}.mp4")), to_file_uri(str(folders["parts"] / "PT-200.jpg")), number="PT-200", title=f"分段 {idx}", duration=90))
        _insert_row(conn, _base_row(to_file_uri(str(outside_solo / "OUT-SOLO.mp4")), number="OUT-SOLO", title="設定外單片"))
        _insert_row(conn, _base_row(to_file_uri(str(folders["flat"] / "TURN-001.mp4")), to_file_uri(str(folders["flat"] / "TURN-001.jpg")), number="TURN-001", title="準備變分段"))
        # 傳遞相連（A 和 B 同檔名鍵、B 和 C 同番號；故意按 A、C、B 順序插入）
        _insert_row(conn, _base_row(to_file_uri(str(folders["flat"] / "CHAIN-001-cd1.mp4")), number="", title="鏈 A"))
        _insert_row(conn, _base_row(to_file_uri(str(folders["flat"] / "OTHER-999.mp4")), number="CHN-202", title="鏈 C"))
        _insert_row(conn, _base_row(to_file_uri(str(folders["flat"] / "CHAIN-001-cd2.mp4")), number="CHN-202", title="鏈 B"))
        keys = list(folders)
        for i in range(1, 103):
            fk = keys[i % len(keys)]
            folder = folders[fk]
            num = "" if fk == "no_num" or i % 11 == 0 else f"TST-{i:03d}"
            fname = f"vid_{i:03d} 片 名.mp4" if fk in ("片%20夾", "片 夾") else f"{num or 'NONUM'}_{i:03d}.mp4"
            cpath = "" if fk == "no_cover" or i % 9 == 0 else to_file_uri(str(folder / f"c_{i:03d}.jpg"))
            samples = json.dumps([to_file_uri(str(folder / f"s_{i:03d}_1.jpg"))] if i % 5 == 0 else [], ensure_ascii=False)
            _insert_row(conn, _base_row(to_file_uri(str(folder / fname)), cpath, number=num, title=f"片名 {i} %20 測試" if i % 4 == 0 else f"片名 {i}", tags=json.dumps([f"標{i % 6}", "劇情", "秘密"], ensure_ascii=False), sample_images=samples, user_rating=i % 4 if i % 7 == 0 else 0, mtime=1700000000.0 + i * 10, size_bytes=1000 + i, media_probe_size=1000 + i, media_probe_mtime=1700000000.0 + i * 10))

    _with_db(app_sandbox.db_path, seed)
    return nested, folders, rng


def _snapshot_state(db_path):
    rows = _with_db(db_path, lambda c: [dict(r) for r in c.execute("SELECT * FROM videos ORDER BY id")])
    bl = sorted(r["name"] for r in TagBlacklistRepository(db_path).get_all())
    aliases = sorted((r.primary_name, tuple(r.aliases)) for r in TagAliasRepository(db_path).get_all())
    cfg = core_config.load_config()
    return (rows, bl, aliases, bool(cfg.get("thumbnail_cache_enabled")), cfg["gallery"]["directories"])


def _build_mutations(app_sandbox, nested, folders, rng: random.Random):
    db_path = app_sandbox.db_path

    def update(sql, params):
        _with_db(db_path, lambda c: c.execute(sql, params))
        return True

    def row_of(pick):
        r = _with_db(db_path, lambda c: c.execute("SELECT * FROM videos WHERE path=?", (pick,)).fetchone())
        return dict(r) if r else {}

    def mutate_move(pick, _row, i, paths):
        if "SONE-205" in pick or "SOLO-1" in pick:
            return False
        dst = rng.choice([folders["dir_a"], folders["dir_b"], folders["片 夾"], nested])
        new_uri = to_file_uri(str(dst / f"moved_{i}_{rng.randint(1, 99999)}.mp4"))
        return new_uri != pick and new_uri not in paths and update("UPDATE videos SET path=? WHERE path=?", (new_uri, pick))

    def mutate_add(_p, _r, i, paths):
        dst = rng.choice([folders["flat"], folders["片%20夾"], nested])
        new_uri = to_file_uri(str(dst / f"added_{i}_{rng.randint(1, 99999)}.mp4"))
        if new_uri in paths:
            return False
        _with_db(db_path, lambda c: _insert_row(c, _base_row(new_uri, to_file_uri(str(dst / f"added_{i}.jpg")), number=f"ADD-{i}-{rng.randint(1, 999)}", title=f"新增 {i}")))
        return True

    def mutate_hidden(_p, _r, i, _ps):
        repo, name = TagBlacklistRepository(db_path), f"標{i % 6}" if i % 2 == 0 else "秘密"
        (repo.remove if name in {r["name"] for r in repo.get_all()} else repo.add)(name)
        return True

    def mutate_alias(_p, _r, i, _ps):
        repo, alias = TagAliasRepository(db_path), f"標{i % 6}"
        [repo.delete(rec.primary_name) for rec in repo.get_all() if alias in rec.aliases or rec.primary_name == alias]
        repo.add(f"主名_{i}_{rng.randint(1, 999)}", [alias])
        return True

    def mutate_pct20(pick, row, _i, _ps):
        old_t = row.get("title") or ""
        new_t = old_t.replace(" ", "%20") if " " in old_t else (old_t.replace("%20", " ") if "%20" in old_t else old_t + "%20x")
        return new_t != old_t and update("UPDATE videos SET title=? WHERE path=?", (new_t, pick))

    def mutate_cover(pick, row, i, _ps):
        new_c = "" if row.get("cover_path") else to_file_uri(str(folders["flat"] / f"newc_{i}.jpg"))
        return new_c != row.get("cover_path") and update("UPDATE videos SET cover_path=?, cover_mtime_ns=?, cover_size=? WHERE path=?", (new_c, (i + 1) * 100 if new_c else None, 2048 if new_c else None, pick))

    def mutate_probe(pick, row, _i, _ps):
        w, h, fmt = (3840, 2160, "hevc") if row.get("media_width") != 3840 else (1280, 720, "h264")
        return update("UPDATE videos SET media_width=?, media_height=?, media_video_format=? WHERE path=?", (w, h, fmt, pick))

    def mutate_thumb(*_a):
        flag = bool(core_config.load_config().get("thumbnail_cache_enabled", False))
        app_sandbox.write_config(thumbnail_cache_enabled=not flag)
        return True

    def mutate_reorder(*_a):
        dirs = list(core_config.load_config()["gallery"]["directories"])
        app_sandbox.write_config(gallery={"directories": list(reversed(dirs))})
        return True

    return {
        "title": lambda p, r, i, _: update("UPDATE videos SET title=? WHERE path=?", (f"新片名-{i}-{rng.randint(1, 99999)}", p)),
        "title_pct20": mutate_pct20,
        "number": lambda p, r, i, _: update("UPDATE videos SET number=? WHERE path=?", (f"NEW-{i}-{rng.randint(10, 999)}", p)),
        "move_or_rename": mutate_move,
        "add_video": mutate_add,
        "delete_video": lambda p, r, i, ps: ("SONE-205" not in p and "SOLO-1" not in p and len(ps) >= 50 and update("DELETE FROM videos WHERE path=?", (p,))),
        "clear_nfo": lambda p, r, i, _: bool(r.get("nfo_mtime") or 0) and update("UPDATE videos SET nfo_mtime=0 WHERE path=?", (p,)),
        "star_and_tag": lambda p, r, i, _: update(
            "UPDATE videos SET user_rating=?, user_tags=? WHERE path=?",
            (((r.get("user_rating") or 0) + 1) % 4, json.dumps([*json.loads(r.get("user_tags") or "[]"), f"ut_{i}_{rng.randint(1, 999)}"], ensure_ascii=False), p),
        ),
        "cover": mutate_cover,
        "cover_sig_only": lambda p, r, i, _: bool(r.get("cover_path")) and update("UPDATE videos SET cover_mtime_ns=? WHERE path=?", ((r.get("cover_mtime_ns") or 0) + 777 + i, p)),
        "media_probe": mutate_probe,
        "unused_col": lambda p, r, i, _: update("UPDATE videos SET media_bitrate=?, focal_model=? WHERE path=?", ((r.get("media_bitrate") or 0) + 12345 + i, f"model-{i}", p)),
        "hidden_tag": mutate_hidden,
        "alias": mutate_alias,
        "thumb_toggle": mutate_thumb,
        "reorder_dirs": mutate_reorder,
    }, row_of


def test_every_change_looks_like_a_full_rebuild(client, app_sandbox):
    nested, folders, rng = _seed_library(app_sandbox)
    full, _ = _assert_matches(client, rng)
    videos = full["videos"]
    assert any(len(c.get("versions") or []) > 1 for c in videos)
    assert any(c.get("part_tokens") for c in videos)
    assert any(not c.get("number") for c in videos)
    assert any(not c.get("has_cover") for c in videos)

    # 先固定做「單檔變分段」（改成 -cd1 / -cd2）
    old_uri = to_file_uri(str(folders["flat"] / "TURN-001.mp4"))
    cd1_uri = to_file_uri(str(folders["flat"] / "TURN-001-cd1.mp4"))
    cd2_uri = to_file_uri(str(folders["flat"] / "TURN-001-cd2.mp4"))
    _with_db(app_sandbox.db_path, lambda c: (
        c.execute("UPDATE videos SET path=? WHERE path=?", (cd1_uri, old_uri)),
        _insert_row(c, _base_row(cd2_uri, to_file_uri(str(folders["flat"] / "TURN-001.jpg")), number="TURN-001", title="準備變分段 cd2")),
    ))
    full_after_part, _ = _assert_matches(client, rng)
    assert any(c.get("part_tokens") == ["cd1", "cd2"] for c in full_after_part["videos"])

    # 固定做「改番號與同夾另一部相同」（必須重算分群鍵並併成一張卡）
    m1 = to_file_uri(str(folders["flat"] / "MERGE-A.mp4"))
    m2 = to_file_uri(str(folders["flat"] / "MERGE-B.mp4"))
    _with_db(app_sandbox.db_path, lambda c: (
        _insert_row(c, _base_row(m1, number="MRG-001", title="合併 A")),
        _insert_row(c, _base_row(m2, number="MRG-002", title="合併 B")),
    ))
    _assert_matches(client, rng)
    _with_db(app_sandbox.db_path, lambda c: c.execute("UPDATE videos SET number='MRG-001' WHERE path=?", (m2,)))
    merged, _ = _assert_matches(client, rng)
    assert sum(1 for c in merged["videos"] if c.get("number") == "MRG-001") == 1

    # 固定做「改傳遞鏈其中一部」（A-B 同檔名鍵、B-C 同番號，須同群重算）
    chain_a = to_file_uri(str(folders["flat"] / "CHAIN-001-cd1.mp4"))
    _with_db(app_sandbox.db_path, lambda c: c.execute("UPDATE videos SET title='鏈 A 已改' WHERE path=?", (chain_a,)))
    _assert_matches(client, rng)

    mutations, row_of = _build_mutations(app_sandbox, nested, folders, rng)
    schedule = list(mutations) * 3
    rng.shuffle(schedule)
    for idx, kind in enumerate(schedule):
        before = _snapshot_state(app_sandbox.db_path)
        for _ in range(20):
            paths = [r["path"] for r in before[0]]
            pick = rng.choice(paths)
            if mutations[kind](pick, row_of(pick), idx, paths) and _snapshot_state(app_sandbox.db_path) != before:
                break
        else:
            raise AssertionError(f"mutation {kind!r} failed to change state after 20 attempts")
        _assert_matches(client, rng)


def test_star_clicked_while_phone_is_still_waiting(client, app_sandbox, monkeypatch):
    lib = app_sandbox.folder("lib")
    uri = to_file_uri(str(app_sandbox.film(lib / "STAR-001.mp4", size=100)))
    app_sandbox.repo().upsert(Video(path=uri, number="STAR-001", title="星星測試"))

    real_get_wall_rows = VideoRepository.get_wall_rows
    entered = threading.Event()
    release = threading.Event()
    slowed = []

    def slow_get_wall_rows(self):
        result = real_get_wall_rows(self)
        if not slowed:
            slowed.append(True)
            entered.set()
            assert release.wait(timeout=5), "release event timed out"
        return result

    monkeypatch.setattr(VideoRepository, "get_wall_rows", slow_get_wall_rows)

    results = {}

    def fetch(name):
        results[name] = client.get("/api/showcase/videos?for=web")

    phone = threading.Thread(target=fetch, args=("phone",))
    phone.start()
    assert entered.wait(timeout=5), "phone request did not reach get_wall_rows"

    # 手機還停在讀資料時：點星並用另一條執行緒送出電腦請求
    rate_resp = client.post("/api/user-rating", json={"file_path": uri, "tier": "gold"})
    assert rate_resp.status_code == 200 and rate_resp.json()["success"]

    desktop = threading.Thread(target=fetch, args=("desktop",))
    desktop.start()

    release.set()
    for t in (phone, desktop):
        t.join(timeout=5)
        assert not t.is_alive()

    assert results["phone"].status_code == 200
    assert results["desktop"].status_code == 200
    assert results["desktop"].json()["videos"][0]["user_rating"] == 3


def test_bad_reads_are_not_kept(client, app_sandbox, monkeypatch):
    lib = app_sandbox.folder("lib")
    uri = to_file_uri(str(app_sandbox.film(lib / "BAD-001.mp4", size=100)))
    app_sandbox.repo().upsert(Video(path=uri, number="BAD-001", title="壞讀測試", tags=["秘密標籤", "公開標籤"]))
    TagBlacklistRepository(app_sandbox.db_path).add("秘密標籤")

    real_bl_get_all = TagBlacklistRepository.get_all
    monkeypatch.setattr(TagBlacklistRepository, "get_all", lambda self: (_ for _ in ()).throw(RuntimeError("blacklist read failed")))
    bad_bl = client.get("/api/showcase/videos?for=web")
    assert bad_bl.status_code == 200
    assert "秘密標籤" in bad_bl.json()["videos"][0]["tags_display"].split(",")

    monkeypatch.setattr(TagBlacklistRepository, "get_all", real_bl_get_all)
    recovered_bl = client.get("/api/showcase/videos?for=web").json()
    assert "秘密標籤" not in recovered_bl["videos"][0]["tags_display"].split(",")

    assert client.post("/api/user-rating", json={"file_path": uri, "tier": "gold"}).json()["success"]
    real_wall_rows = VideoRepository.get_wall_rows
    monkeypatch.setattr(VideoRepository, "get_wall_rows", lambda self: (_ for _ in ()).throw(RuntimeError("wall read failed")))
    assert client.get("/api/showcase/videos?for=web").status_code == 500

    monkeypatch.setattr(VideoRepository, "get_wall_rows", real_wall_rows)
    recovered_wall = client.get("/api/showcase/videos?for=web")
    assert recovered_wall.status_code == 200
    assert recovered_wall.json()["videos"][0]["user_rating"] == 3


def test_bookmark_does_not_resend_the_list(client, app_sandbox, monkeypatch):
    lib = app_sandbox.folder("lib")
    first_uri = ""
    for i in range(5):
        uri = to_file_uri(str(app_sandbox.film(lib / f"BM-{i:03d}.mp4", size=100 + i)))
        first_uri = first_uri or uri
        app_sandbox.repo().upsert(Video(path=uri, number=f"BM-{i:03d}", title=f"書籤測試片 {i}"))

    r_gzip = client.get("/api/showcase/videos?for=web", headers={"Accept-Encoding": "gzip"})
    r_id = client.get("/api/showcase/videos?for=web", headers={"Accept-Encoding": "identity"})
    assert r_gzip.status_code == 200 and r_id.status_code == 200
    assert r_gzip.headers["ETag"] == r_id.headers["ETag"]
    assert "content-encoding" not in {k.lower() for k in r_id.headers}
    assert r_gzip.content == r_id.content
    assert r_gzip.headers.get("Content-Encoding") == "gzip"

    calls = 0
    real_get_wall_rows = VideoRepository.get_wall_rows

    def counting_get_wall_rows(self):
        nonlocal calls
        calls += 1
        return real_get_wall_rows(self)

    monkeypatch.setattr(VideoRepository, "get_wall_rows", counting_get_wall_rows)
    r_again = client.get("/api/showcase/videos?for=web")
    assert r_again.status_code == 200 and r_again.headers["ETag"] == r_id.headers["ETag"]
    assert calls == 0

    old_etag = r_id.headers["ETag"]
    wish = client.post("/api/wishlist", json={"number": "WISH-999", "title": "想看"})
    assert wish.status_code == 200 and wish.json()["success"]
    assert client.get("/api/showcase/videos?for=web", headers={"If-None-Match": old_etag}).status_code == 304

    rate = client.post("/api/user-rating", json={"file_path": first_uri, "tier": "gold"})
    assert rate.status_code == 200 and rate.json()["success"]
    assert client.get("/api/showcase/videos?for=web", headers={"If-None-Match": old_etag}).status_code == 200
