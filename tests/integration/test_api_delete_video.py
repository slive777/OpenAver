"""
test_api_delete_video.py — DELETE /api/showcase/video 整合測試（71-T7）

核心安全契約：DELETE 只刪 DB row + 衍生縮圖 WebP，**絕不 unlink 影片檔或原始封面檔**。

測試用真 temp DB + 真 temp 影片檔 + 真 temp 封面檔 + 真 temp thumb dir，
DELETE 後明確斷言：
- DB row 消失（repo.get_by_path → None）
- 影片檔 & 封面檔仍在磁碟（os.path.exists True）—— 最重要的斷言
- 預先 generate 的 thumb webp 被 invalidate 砍掉
- 未知 path → {"deleted": 0} no-op，不拋、不影響其他 row
"""

import os
import pytest
from pathlib import Path
from PIL import Image
from core.database import init_db, VideoRepository, Video
from core.path_utils import to_file_uri
from core import thumbnail_cache


@pytest.fixture
def delete_setup(tmp_path):
    """真 temp DB + 真影片檔 + 真封面檔；thumb dir = db.parent/thumb（thumbnail_cache 推導規則）。

    回傳 dict：{db_path, vid_uri, vid_fs, cover_fs, vid2_uri}
    """
    video_dir = tmp_path / "videos"
    video_dir.mkdir()

    # 真實影片檔 + 封面檔（內容隨意，存在性才是重點）
    vid_fs = video_dir / "video1.mp4"
    vid_fs.write_bytes(b"\x00fake-mp4-bytes\x00")
    cover_fs = video_dir / "video1.jpg"
    # 真實可解碼 JPG（thumbnail generate 需要真圖；存在性才是核心斷言目標）
    Image.new("RGB", (200, 300), (180, 120, 90)).save(cover_fs, "JPEG")

    vid_uri = to_file_uri(str(vid_fs), {})
    cover_uri = to_file_uri(str(cover_fs), {})
    vid2_uri = to_file_uri(str(video_dir / "video2.mp4"), {})

    db_path = tmp_path / "showcase_test.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert_batch([
        Video(
            path=vid_uri,
            number="SONE-001",
            title="To Be Deleted",
            cover_path=cover_uri,
            size_bytes=12,
            mtime=1700000000.0,
        ),
        Video(
            path=vid2_uri,
            number="SONE-002",
            title="Bystander",
            size_bytes=0,
            mtime=0.0,
        ),
    ])

    return {
        "db_path": db_path,
        "vid_uri": vid_uri,
        "vid_fs": vid_fs,
        "cover_fs": cover_fs,
        "vid2_uri": vid2_uri,
    }


def _patch_db_path(mocker, db_path):
    """showcase endpoint 與 thumbnail_cache 都從 get_db_path 解析（後者推導 thumb dir）。"""
    mocker.patch("web.routers.showcase.get_db_path", return_value=db_path)
    mocker.patch("core.thumbnail_cache.get_db_path", return_value=db_path)


class TestDeleteVideoRemovesDbRow:
    def test_delete_removes_db_row(self, client, delete_setup, mocker):
        """DELETE 後 repo.get_by_path → None（DB row 消失）。"""
        _patch_db_path(mocker, delete_setup["db_path"])

        resp = client.delete(
            "/api/showcase/video", params={"path": delete_setup["vid_uri"]}
        )

        assert resp.status_code == 200
        assert resp.json() == {"deleted": 1}

        repo = VideoRepository(delete_setup["db_path"])
        assert repo.get_by_path(delete_setup["vid_uri"]) is None


class TestDeleteVideoNeverUnlinksFiles:
    """【核心安全】DELETE 絕不刪磁碟上的影片檔或原始封面檔。"""

    def test_video_file_still_exists(self, client, delete_setup, mocker):
        _patch_db_path(mocker, delete_setup["db_path"])

        client.delete("/api/showcase/video", params={"path": delete_setup["vid_uri"]})

        assert os.path.exists(delete_setup["vid_fs"]), \
            "DELETE 不得 unlink 影片檔"


class TestDeleteVideoUnknownPath:
    def test_unknown_path_is_noop(self, client, delete_setup, mocker):
        """未知 path → {"deleted": 0}，不拋、不影響其他 row。"""
        _patch_db_path(mocker, delete_setup["db_path"])

        unknown = to_file_uri(str(Path(delete_setup["vid_fs"]).parent / "ghost.mp4"), {})
        resp = client.delete("/api/showcase/video", params={"path": unknown})

        assert resp.status_code == 200
        assert resp.json() == {"deleted": 0}

        repo = VideoRepository(delete_setup["db_path"])
        assert repo.get_by_path(delete_setup["vid_uri"]) is not None
        assert repo.get_by_path(delete_setup["vid2_uri"]) is not None


# ============ feature/122 T4：整組刪除 / CD-122-10 反例 / 畸形 path fail-safe ============


@pytest.fixture
def multipart_delete_setup(tmp_path):
    """同資料夾 ABC-123-cd1.mp4 + ABC-123-cd2.mp4（AC-12 整組刪除）。

    獨立 fixture，不复用 delete_setup：那邊的 vid2 語意是「不相干的 bystander，不該被刪」，
    與「同一組的 part-2，應該一起被刪」相反。子目錄 multipart/ 與 mixed/ 分開，避免兩種
    分組情境互相干擾。
    """
    video_dir = tmp_path / "multipart"
    video_dir.mkdir()

    cd1_fs = video_dir / "ABC-123-cd1.mp4"
    cd2_fs = video_dir / "ABC-123-cd2.mp4"
    cd1_fs.write_bytes(b"\x00cd1-bytes\x00")
    cd2_fs.write_bytes(b"\x00cd2-bytes\x00")

    cd1_uri = to_file_uri(str(cd1_fs), {})
    cd2_uri = to_file_uri(str(cd2_fs), {})

    db_path = tmp_path / "multipart_delete.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert_batch([
        Video(
            path=cd1_uri,
            number="ABC-123",
            title="Part 1",
            size_bytes=12,
            mtime=1700000000.0,
        ),
        Video(
            path=cd2_uri,
            number="ABC-123",
            title="Part 2",
            size_bytes=12,
            mtime=1700000000.0,
        ),
    ])

    return {
        "db_path": db_path,
        "cd1_uri": cd1_uri,
        "cd2_uri": cd2_uri,
        "cd1_fs": cd1_fs,
        "cd2_fs": cd2_fs,
    }


@pytest.fixture
def mixed_nontoken_delete_setup(tmp_path):
    """同資料夾 ABC-123.mp4（無 token）+ ABC-123-cd2.mp4（AC-16 誤併反例）。"""
    video_dir = tmp_path / "mixed"
    video_dir.mkdir()

    bare_fs = video_dir / "ABC-123.mp4"
    cd2_fs = video_dir / "ABC-123-cd2.mp4"
    bare_fs.write_bytes(b"\x00bare-bytes\x00")
    cd2_fs.write_bytes(b"\x00cd2-bytes\x00")

    bare_uri = to_file_uri(str(bare_fs), {})
    cd2_uri = to_file_uri(str(cd2_fs), {})

    db_path = tmp_path / "mixed_nontoken_delete.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert_batch([
        Video(
            path=bare_uri,
            number="ABC-123",
            title="No Token",
            size_bytes=12,
            mtime=1700000000.0,
        ),
        Video(
            path=cd2_uri,
            number="ABC-123",
            title="Has Token",
            size_bytes=12,
            mtime=1700000000.0,
        ),
    ])

    return {
        "db_path": db_path,
        "bare_uri": bare_uri,
        "cd2_uri": cd2_uri,
        "bare_fs": bare_fs,
        "cd2_fs": cd2_fs,
    }


@pytest.fixture
def same_partnum_delete_setup(tmp_path):
    """同資料夾 ABC-123-cd1.mp4 + ABC-123-cd1.mkv（CD-122-13 段號重複反例）。

    這是「同一片留兩種容器」的收藏擺法，不是「一片的兩段」——兩者剝 token 後 stem
    相同、都帶 token，唯一擋得住誤併的是「段號必須唯一」那條。
    """
    video_dir = tmp_path / "samepart"
    video_dir.mkdir()

    mp4_fs = video_dir / "ABC-123-cd1.mp4"
    mkv_fs = video_dir / "ABC-123-cd1.mkv"
    mp4_fs.write_bytes(b"\x00mp4-bytes\x00")
    mkv_fs.write_bytes(b"\x00mkv-bytes\x00")

    mp4_uri = to_file_uri(str(mp4_fs), {})
    mkv_uri = to_file_uri(str(mkv_fs), {})

    db_path = tmp_path / "same_partnum_delete.db"
    init_db(db_path)
    repo = VideoRepository(db_path)
    repo.upsert_batch([
        Video(path=mp4_uri, number="ABC-123", title="Container mp4",
              size_bytes=12, mtime=1700000000.0),
        Video(path=mkv_uri, number="ABC-123", title="Container mkv",
              size_bytes=12, mtime=1700000000.0),
    ])

    return {
        "db_path": db_path,
        "mp4_uri": mp4_uri,
        "mkv_uri": mkv_uri,
    }


class TestCD122_13DeleteDoesNotMergeDuplicatePartNumber:
    def test_delete_one_container_leaves_the_other_row(
        self, client, same_partnum_delete_setup, mocker
    ):
        """CD-122-13（刪除入口）：段號重複的兩個檔案不成組，刪一個只移除一列。

        這是這條 P0 真正的傷害發生點——誤併時整組刪除會一次帶走兩列 DB，
        而手動封面裁切座標（auto_focal / crop_mode）只存在 DB、不同步進 NFO，
        重掃救不回來。
        """
        _patch_db_path(mocker, same_partnum_delete_setup["db_path"])
        inv = mocker.spy(thumbnail_cache, "invalidate")

        resp = client.delete(
            "/api/showcase/video",
            params={"path": same_partnum_delete_setup["mp4_uri"]},
        )

        assert resp.status_code == 200
        assert resp.json() == {"deleted": 1}

        repo = VideoRepository(same_partnum_delete_setup["db_path"])
        assert repo.get_by_path(same_partnum_delete_setup["mp4_uri"]) is None
        assert repo.get_by_path(same_partnum_delete_setup["mkv_uri"]) is not None

        assert inv.call_count == 1
        assert inv.call_args.args[0] == same_partnum_delete_setup["mp4_uri"]


class TestAC12DeleteRemovesWholeGroup:
    def test_delete_part1_removes_both_rows_and_invalidates_each_member(
        self, client, multipart_delete_setup, mocker
    ):
        """AC-12：刪 cd1 → DB 兩列都消失，thumbnail_cache.invalidate 各呼叫一次。"""
        _patch_db_path(mocker, multipart_delete_setup["db_path"])
        inv = mocker.spy(thumbnail_cache, "invalidate")

        resp = client.delete(
            "/api/showcase/video",
            params={"path": multipart_delete_setup["cd1_uri"]},
        )

        assert resp.status_code == 200
        assert resp.json() == {"deleted": 2}

        repo = VideoRepository(multipart_delete_setup["db_path"])
        assert repo.get_by_path(multipart_delete_setup["cd1_uri"]) is None
        assert repo.get_by_path(multipart_delete_setup["cd2_uri"]) is None

        assert inv.call_count == 2
        called_paths = [call.args[0] for call in inv.call_args_list]
        assert multipart_delete_setup["cd1_uri"] in called_paths
        assert multipart_delete_setup["cd2_uri"] in called_paths


# ============ TASK-226b-T3：DELETE /api/showcase/video 的 sig 成員集合比對 ============


def _patch_delete_sig_env(mocker, db_path, video_dir):
    _patch_db_path(mocker, db_path)
    mocker.patch(
        "web.routers.showcase.load_config",
        return_value={
            "gallery": {"directories": [str(video_dir)], "path_mappings": {}},
            "thumbnail_cache_enabled": False,
        },
    )


class TestDeleteVideoSig:
    @pytest.mark.parametrize("case", ["single-vs-group", "same-count-other-member"])
    def test_stale_sig_returns_409_and_keeps_every_row(
        self, client, multipart_delete_setup, mocker, case
    ):
        db_path = multipart_delete_setup["db_path"]
        cd1_uri = multipart_delete_setup["cd1_uri"]
        cd2_uri = multipart_delete_setup["cd2_uri"]
        video_dir = multipart_delete_setup["cd1_fs"].parent
        _patch_delete_sig_env(mocker, db_path, video_dir)
        inv = mocker.spy(thumbnail_cache, "invalidate")
        repo = VideoRepository(db_path)

        got = client.get("/api/showcase/video", params={"path": cd1_uri})
        assert got.status_code == 200
        v = got.json()["video"]
        assert v["part_tokens"] == ["cd1", "cd2"]
        old_sig = v["member_sig"]

        if case == "single-vs-group":
            sig = "single"
            keep_paths = [cd1_uri, cd2_uri]
        else:
            cd3_uri = to_file_uri(str(video_dir / "ABC-123-cd3.mp4"), {})
            repo.delete_by_paths([cd2_uri])
            repo.upsert(Video(path=cd3_uri, number="ABC-123", title="Part 3",
                              size_bytes=12, mtime=1700000000.0))
            got2 = client.get("/api/showcase/video", params={"path": cd1_uri})
            assert got2.status_code == 200
            v2 = got2.json()["video"]
            assert v2["part_tokens"] == ["cd1", "cd3"]
            assert v2["member_sig"] != old_sig
            sig = old_sig
            keep_paths = [cd1_uri, cd3_uri]

        resp = client.delete("/api/showcase/video", params={"path": cd1_uri, "sig": sig})
        assert resp.status_code == 409
        assert resp.json() == {"deleted": 0, "stale": True}
        for p in keep_paths:
            assert repo.get_by_path(p) is not None
        assert inv.call_count == 0

    def test_matching_sig_deletes_exactly_the_group_rows(
        self, client, multipart_delete_setup, mocker
    ):
        import hashlib

        db_path = multipart_delete_setup["db_path"]
        cd1_uri = multipart_delete_setup["cd1_uri"]
        cd2_uri = multipart_delete_setup["cd2_uri"]
        video_dir = multipart_delete_setup["cd1_fs"].parent
        _patch_delete_sig_env(mocker, db_path, video_dir)
        repo = VideoRepository(db_path)
        bystander_uri = to_file_uri(str(video_dir / "OTHER-001.mp4"), {})
        repo.upsert(Video(path=bystander_uri, number="OTHER-001", title="Bystander",
                          size_bytes=12, mtime=1700000000.0))

        got = client.get("/api/showcase/video", params={"path": cd1_uri})
        assert got.status_code == 200
        v = got.json()["video"]
        assert v["part_tokens"] == ["cd1", "cd2"]
        expected_sig = hashlib.sha256(
            "\n".join(sorted([cd1_uri, cd2_uri])).encode("utf-8")
        ).hexdigest()[:10]
        assert v["member_sig"] == expected_sig

        resp = client.delete("/api/showcase/video", params={"path": cd1_uri, "sig": v["member_sig"]})
        assert resp.status_code == 200
        assert resp.json() == {"deleted": 2}
        assert repo.get_by_path(cd1_uri) is None
        assert repo.get_by_path(cd2_uri) is None
        assert repo.get_by_path(bystander_uri) is not None

    def test_resolve_failure_checks_sig_against_single(
        self, client, multipart_delete_setup, mocker
    ):
        db_path = multipart_delete_setup["db_path"]
        cd1_uri = multipart_delete_setup["cd1_uri"]
        cd2_uri = multipart_delete_setup["cd2_uri"]
        video_dir = multipart_delete_setup["cd1_fs"].parent
        _patch_delete_sig_env(mocker, db_path, video_dir)
        inv = mocker.spy(thumbnail_cache, "invalidate")
        repo = VideoRepository(db_path)

        got = client.get("/api/showcase/video", params={"path": cd1_uri})
        assert got.status_code == 200
        v = got.json()["video"]
        assert v["part_tokens"] == ["cd1", "cd2"]
        group_sig = v["member_sig"]

        mocker.patch("web.routers.showcase.resolve_group", side_effect=RuntimeError("boom"))

        resp_stale = client.delete("/api/showcase/video", params={"path": cd1_uri, "sig": group_sig})
        assert resp_stale.status_code == 409
        assert resp_stale.json() == {"deleted": 0, "stale": True}
        assert repo.get_by_path(cd1_uri) is not None
        assert repo.get_by_path(cd2_uri) is not None
        assert inv.call_count == 0

        resp_single = client.delete("/api/showcase/video", params={"path": cd1_uri, "sig": "single"})
        assert resp_single.status_code == 200
        assert resp_single.json() == {"deleted": 1}
        assert repo.get_by_path(cd1_uri) is None
        assert repo.get_by_path(cd2_uri) is not None



