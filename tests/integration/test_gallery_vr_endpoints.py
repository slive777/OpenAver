"""TASK-223-T3b：/video/keyframes、/video/parts 白名單與行為契約。"""
import json
import shutil
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from core.path_utils import to_file_uri

_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "vr"


def _cfg(monkeypatch, directories, db_path=None):
    monkeypatch.setattr(
        "web.routers.gallery_media.load_config",
        lambda: {
            "gallery": {"directories": [str(d) for d in directories]},
            "scraper": {"video_extensions": [".mp4"]},
        },
    )
    if db_path is not None:
        monkeypatch.setattr("web.routers.gallery_media.get_db_path", lambda: db_path)


@pytest.mark.parametrize("endpoint", ["keyframes", "parts"])
@pytest.mark.parametrize(
    "scenario,status,body",
    [
        ("outside", 403, "路徑不在允許的資料夾範圍內"),
        ("bad_ext", 403, "不允許的檔案類型"),
        ("missing", 404, "檔案不存在"),
    ],
)
def test_whitelist_rejects_same_as_video(
    client, tmp_path, monkeypatch, endpoint, scenario, status, body
):
    """白名單外／非影片副檔名／不存在 → 與 /video 同拒，body 無影格或分段。"""
    allowed = tmp_path / f"ok_{endpoint}_{scenario}"
    allowed.mkdir()
    _cfg(monkeypatch, [allowed])
    if scenario == "outside":
        outside = tmp_path / f"out_{endpoint}"
        outside.mkdir()
        target = outside / "secret.mp4"
        target.write_bytes(b"secret-video")
    elif scenario == "bad_ext":
        target = allowed / "notes.txt"
        target.write_text("not a video")
    else:
        target = allowed / "gone.mp4"
    resp = client.get(
        f"/api/gallery/video/{endpoint}?path={quote(to_file_uri(str(target)))}"
    )
    assert resp.status_code == status
    # [lint-guard: pytest-justified] API 回應內容契約，非靜態字串
    assert resp.text == body
    assert "keys" not in resp.text and "parts" not in resp.text


def test_parts_returns_all_members_in_order(client, tmp_path, monkeypatch):
    """開 ABC-123-cd2 → parts 依段序兩段且 index 指到 cd2。"""
    from core.database import Video, VideoRepository, init_db

    video_dir = tmp_path / "multipart_videos"
    video_dir.mkdir()
    cd1 = video_dir / "ABC-123-cd1.mp4"
    cd2 = video_dir / "ABC-123-cd2.mp4"
    cd1.write_bytes(b"\x00part1\x00")
    cd2.write_bytes(b"\x00part2\x00")
    cd1_uri, cd2_uri = to_file_uri(str(cd1)), to_file_uri(str(cd2))
    db_path = tmp_path / "multipart.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    for uri, name in ((cd1_uri, cd1.name), (cd2_uri, cd2.name)):
        repo.upsert(Video(path=uri, number="ABC-123", title=name, mtime=1.0, nfo_mtime=0.0))
    _cfg(monkeypatch, [video_dir], db_path=db_path)
    data = client.get(f"/api/gallery/video/parts?path={quote(cd2_uri)}").json()
    assert data["success"] is True and data["index"] == 1 and len(data["parts"]) == 2
    assert unquote(data["parts"][0]["url"].split("path=", 1)[1]) == cd1_uri
    assert unquote(data["parts"][1]["url"].split("path=", 1)[1]) == cd2_uri
    assert data["parts"][0]["token"] == "cd1" and data["parts"][1]["token"] == "cd2"
    assert data["number"] == "ABC-123"


def test_parts_number_field(client, tmp_path, monkeypatch):
    """單檔有 DB 列 → number；同目錄無 DB 列 → 空字串。"""
    from core.database import Video, VideoRepository, init_db

    video_dir = tmp_path / "number_videos"
    video_dir.mkdir()
    with_num = video_dir / "with-number.mp4"
    no_num = video_dir / "no-number.mp4"
    with_num.write_bytes(b"\x00has\x00")
    no_num.write_bytes(b"\x00none\x00")
    with_uri, no_uri = to_file_uri(str(with_num)), to_file_uri(str(no_num))
    db_path = tmp_path / "number.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert(Video(path=with_uri, number="XYZ-9", title=with_num.name, mtime=1.0, nfo_mtime=0.0))
    _cfg(monkeypatch, [video_dir], db_path=db_path)
    hit = client.get(f"/api/gallery/video/parts?path={quote(with_uri)}").json()
    assert hit["success"] is True and hit["number"] == "XYZ-9"
    miss = client.get(f"/api/gallery/video/parts?path={quote(no_uri)}").json()
    assert miss["success"] is True and isinstance(miss["number"], str) and miss["number"] == ""


def test_keyframes_bad_file_empty_and_fixture_ok(client, tmp_path, monkeypatch):
    """壞檔 → 200 keys=[]；合法夾具 keys 對齊 pts_time。"""
    video_dir = tmp_path / "kf_videos"
    video_dir.mkdir()
    _cfg(monkeypatch, [video_dir])
    bad = video_dir / "broken.mp4"
    bad.write_bytes(bytes(range(256)) * 4)
    bad_resp = client.get(
        f"/api/gallery/video/keyframes?path={quote(to_file_uri(str(bad)))}"
    )
    assert bad_resp.status_code == 200
    assert bad_resp.json() == {"success": True, "keys": []}
    good = video_dir / "nob_simple.mp4"
    shutil.copy(_FIX / "nob_simple.mp4", good)
    expected = json.loads((_FIX / "nob_simple.json").read_text(encoding="utf-8"))["pts_time"]
    good_resp = client.get(
        f"/api/gallery/video/keyframes?path={quote(to_file_uri(str(good)))}"
    )
    assert good_resp.status_code == 200
    body = good_resp.json()
    assert body["success"] is True and body["keys"] == expected


@pytest.mark.parametrize(
    "scenario",
    ["no_db_row", "single", "multipart_stills_on_cd1", "multiversion_best", "extras_raises"],
)
def test_parts_extra_fields(client, tmp_path, monkeypatch, scenario):
    """parts 三欄：video_id／user_rating／stills；既有鍵不變。"""
    from core.database import Video, VideoRepository, init_db

    video_dir = tmp_path / f"parts_extra_{scenario}"
    video_dir.mkdir()

    def _file(name: str) -> Path:
        p = video_dir / name
        p.write_bytes(b"\x00vid\x00")
        return p

    if scenario == "no_db_row":
        target = _file("orphan.mp4")
        _cfg(monkeypatch, [video_dir], db_path=tmp_path / "empty_missing.db")
        # DB 檔不存在 → 查詢失敗退預設
        data = client.get(f"/api/gallery/video/parts?path={quote(to_file_uri(str(target)))}").json()
        assert data["success"] is True and "parts" in data and "index" in data and "number" in data
        assert data["video_id"] is None
        assert data["user_rating"] == 0
        assert data["stills"] == []
        return

    db_path = tmp_path / f"parts_extra_{scenario}.db"
    init_db(db_path)
    repo = VideoRepository(db_path)

    if scenario == "single":
        target = _file("SINGLE-1.mp4")
        uri = to_file_uri(str(target))
        still_uris = [to_file_uri(str(video_dir / f"fanart{n}.jpg")) for n in (1, 10, 2)]
        for n in (1, 10, 2):
            (video_dir / f"fanart{n}.jpg").write_bytes(b"img")
        vid = repo.upsert(Video(
            path=uri, number="SINGLE-1", title="s", mtime=1.0, nfo_mtime=1.0,
            sample_images=still_uris,
        ))
        assert repo.set_user_rating(uri, 2) is True
        _cfg(monkeypatch, [video_dir], db_path=db_path)
        data = client.get(f"/api/gallery/video/parts?path={quote(uri)}").json()
        assert data["success"] is True and data["number"] == "SINGLE-1"
        assert data["video_id"] == vid
        assert data["user_rating"] == 2
        assert len(data["stills"]) == 3
        # 自然排序：1, 2, 10
        assert "fanart1.jpg" in unquote(data["stills"][0])
        assert "fanart2.jpg" in unquote(data["stills"][1])
        assert "fanart10.jpg" in unquote(data["stills"][2])
        return

    if scenario == "multipart_stills_on_cd1":
        cd1 = _file("ABC-9-cd1.mp4")
        cd2 = _file("ABC-9-cd2.mp4")
        cd1_uri, cd2_uri = to_file_uri(str(cd1)), to_file_uri(str(cd2))
        stills = []
        for n in range(1, 25):
            p = video_dir / f"shot{n}.jpg"
            p.write_bytes(b"img")
            stills.append(to_file_uri(str(p)))
        repo.upsert(Video(
            path=cd1_uri, number="ABC-9", title="cd1", mtime=1.0, nfo_mtime=1.0,
            sample_images=stills,
        ))
        repo.upsert(Video(
            path=cd2_uri, number="ABC-9", title="cd2", mtime=2.0, nfo_mtime=0.0,
            sample_images=[],
        ))
        assert repo.set_user_rating(cd1_uri, 3) is True
        _cfg(monkeypatch, [video_dir], db_path=db_path)
        data = client.get(f"/api/gallery/video/parts?path={quote(cd2_uri)}").json()
        assert data["success"] is True and data["index"] == 1 and len(data["parts"]) == 2
        assert data["video_id"] == repo.get_by_path(cd2_uri).id
        assert data["user_rating"] == 3
        assert len(data["stills"]) == 18
        assert "shot1.jpg" in unquote(data["stills"][0])
        assert "shot2.jpg" in unquote(data["stills"][1])
        assert "shot10.jpg" in unquote(data["stills"][9])
        return

    if scenario == "extras_raises":
        # extras 查詢拋例外時，分段清單／index／number 仍完整；三新欄退預設
        cd1 = _file("EX-1-cd1.mp4")
        cd2 = _file("EX-1-cd2.mp4")
        cd1_uri, cd2_uri = to_file_uri(str(cd1)), to_file_uri(str(cd2))
        repo.upsert(Video(path=cd1_uri, number="EX-1", title="cd1", mtime=1.0, nfo_mtime=1.0))
        repo.upsert(Video(path=cd2_uri, number="EX-1", title="cd2", mtime=2.0, nfo_mtime=0.0))
        _cfg(monkeypatch, [video_dir], db_path=db_path)

        def _boom(*_a, **_k):
            raise RuntimeError("extras boom")

        monkeypatch.setattr("web.routers.gallery_media._parts_extra_fields", _boom)
        data = client.get(f"/api/gallery/video/parts?path={quote(cd2_uri)}").json()
        assert data["success"] is True
        assert data["number"] == "EX-1"
        assert data["index"] == 1
        assert len(data["parts"]) == 2
        assert data["parts"][0]["token"] == "cd1" and data["parts"][1]["token"] == "cd2"
        assert data["video_id"] is None
        assert data["user_rating"] == 0
        assert data["stills"] == []
        return

    # multiversion_best：同資料夾兩版本，評分各在不同版本代表段 → best
    v1 = _file("MV-1.mp4")
    v2 = _file("MV-1-C.mp4")
    v1_uri, v2_uri = to_file_uri(str(v1)), to_file_uri(str(v2))
    repo.upsert(Video(path=v1_uri, number="MV-1", title="orig", mtime=1.0, nfo_mtime=1.0))
    repo.upsert(Video(path=v2_uri, number="MV-1", title="sub", mtime=2.0, nfo_mtime=1.0))
    assert repo.set_user_rating(v1_uri, 1) is True
    assert repo.set_user_rating(v2_uri, 3) is True
    _cfg(monkeypatch, [video_dir], db_path=db_path)
    data = client.get(f"/api/gallery/video/parts?path={quote(v1_uri)}").json()
    assert data["success"] is True
    assert data["video_id"] == repo.get_by_path(v1_uri).id
    assert data["user_rating"] == 3
    assert data["stills"] == []
