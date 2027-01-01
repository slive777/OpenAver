"""test_api_thumb.py - 縮圖快取 API 整合測試（feature/71 T3）

涵蓋 TASK-71-T3 邊界 1-9：
- GET /api/gallery/thumb：hit serve webp + no-cache + 強 ETag；If-None-Match → 304；
  hit 零 DB/零 NAS；miss 生成；無 cover 404；generate 失敗 fallback 原圖。

隔離交給 `app_sandbox`（縮圖、資料庫、設定都在暫存資料根下）。
"""
import pytest
from pathlib import Path

from PIL import Image

from core.path_utils import to_file_uri
from core import thumbnail_cache


# ---------- helpers ----------

def _make_small_jpg(path: Path, size=(800, 600)):
    """產生一張真 JPG 小圖（用於 cover 來源）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (120, 60, 200)).save(path, "JPEG")
    return path


def _make_webp(path: Path, size=(400, 300)):
    """直接放一張真 webp 到 thumb 位置（用於 hit 測試）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (10, 200, 100)).save(path, "WEBP")
    return path


@pytest.fixture
def thumb_dir(app_sandbox):
    """縮圖跟著資料根走，這裡只是把資料夾位置拿出來看。"""
    return app_sandbox.root / "thumb"


def _seed(app_sandbox, uri, cover: Path):
    from core.database import Video
    app_sandbox.repo().upsert_batch([Video(path=uri, mtime=100.0, cover_path=to_file_uri(str(cover)))])


# ============ GET /api/gallery/thumb ============

class TestGetThumbHit:
    def test_hit_serves_webp_with_no_cache_and_etag(self, client, thumb_dir):
        """邊界1：hit → 200 image/webp + Cache-Control: no-cache + 強 ETag。"""
        uri = to_file_uri("/movies/v1.mp4")
        _make_webp(thumbnail_cache.thumb_file_for(uri))

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"
        assert resp.headers["cache-control"] == "no-cache"
        etag = resp.headers["etag"]
        assert etag.startswith('"') and etag.endswith('"')
        assert etag.strip('"').isdigit()

    def test_hit_zero_db_zero_nas(self, client, app_sandbox, thumb_dir):
        """邊界2：有縮圖就直接給，不查資料庫、不碰封面原檔（資料庫壞掉也照給）。"""
        uri = to_file_uri("/movies/v1.mp4")
        _make_webp(thumbnail_cache.thumb_file_for(uri))
        app_sandbox.db_path.write_bytes(b"broken" * 1000)

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"


class TestGetThumbMiss:
    def test_miss_generates_webp(self, client, app_sandbox, thumb_dir, tmp_path):
        """邊界4：miss + DB 有 video + cover 真小圖 → 200 image/webp，thumb 檔被建立。"""
        uri = to_file_uri("/movies/v1.mp4")
        _seed(app_sandbox, uri, _make_small_jpg(tmp_path / "cover.jpg"))
        tf = thumbnail_cache.thumb_file_for(uri)
        assert tf.is_relative_to(thumb_dir) and not tf.exists()

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"
        assert tf.exists()

    def test_generate_fail_fallbacks_to_original(self, client, app_sandbox, tmp_path):
        """邊界6：做不出縮圖（封面檔壞掉）→ 給原圖（200，非 image/webp、非 404）。"""
        uri = to_file_uri("/movies/v1.mp4")
        cover = tmp_path / "cover.jpg"
        cover.write_bytes(b"not an image")
        _seed(app_sandbox, uri, cover)

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/jpeg"
        assert resp.content == cover.read_bytes()


# ============ Codex round-2 P2: miss→generate 成功的 serve 在 OSError guard 外 ============


# ============ Codex round-2 P1: generate 後 fresh is None / 空 cover → stale ============


# ============ P1: generate 後 cover stale → invalidate + serve 當前封面 ============

class TestGetThumbStaleCoverAfterGenerate:
    """Codex P1：miss 路徑 generate(cover_fs) 成功後、serve 前 re-read DB cover；
    若 cover_path 已被並發換掉（enrich/rescrape）→ 丟棄剛寫的 stale thumb（invalidate）
    並改 serve 當前封面，避免把舊封面 thumb 當新圖回給用戶。
    """

    def test_stale_cover_invalidates_and_serves_current_cover(
        self, client, app_sandbox, tmp_path, monkeypatch
    ):
        cover_a = _make_small_jpg(tmp_path / "cover_a.jpg", size=(800, 600))
        cover_b = _make_small_jpg(tmp_path / "cover_b.jpg", size=(640, 480))
        uri = to_file_uri("/movies/v1.mp4")
        _seed(app_sandbox, uri, cover_a)
        real_open = Image.open

        def open_then_swap(fp, *args, **kwargs):  # 做縮圖讀舊封面的同時，重刮把封面換成 B
            got = real_open(fp, *args, **kwargs)
            if str(fp) == str(cover_a):
                _seed(app_sandbox, uri, cover_b)
            return got

        monkeypatch.setattr(Image, "open", open_then_swap)

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        # 舊封面做的縮圖丟掉，給當前封面 B 的原圖
        assert not thumbnail_cache.thumb_file_for(uri).exists()
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/jpeg"
        assert resp.content == cover_b.read_bytes()


# ============ M1: hit 後並發 unlink race（feature/71 T8）============


# ============ POST /api/gallery/thumb/clear (71b-T2) ============

class TestThumbClear:
    """71b-T2：DB-safe 清空端點。清 output/thumb/、回 {"cleared": True}，
    **絕不碰 videos DB**（row 數不變）。"""


    def test_clear_removes_thumb_dir_contents(self, client, thumb_dir):
        """thumb_dir 內既有 webp → 清後目錄被移除（rmtree，缺目錄 no-op）。"""
        uri = to_file_uri("/movies/v1.mp4")
        _make_webp(thumbnail_cache.thumb_file_for(uri))
        assert any(thumb_dir.iterdir()), "前置：thumb_dir 應有檔"

        resp = client.post("/api/gallery/thumb/clear")

        assert resp.status_code == 200
        # rmtree(_thumb_dir())：整個目錄移除（CD-11 缺目錄 no-op）
        assert not thumb_dir.exists() or not any(thumb_dir.iterdir()), \
            "thumb_dir 應被清空"

    def test_clear_does_not_touch_videos_db(self, client, app_sandbox, thumb_dir):
        """硬約束：videos DB row 數清前清後不變（端點絕不碰 DB）。"""
        from core.database import Video
        repo = app_sandbox.repo()
        repo.upsert_batch([
            Video(path=to_file_uri("/movies/a.mp4"), mtime=1.0),
            Video(path=to_file_uri("/movies/b.mp4"), mtime=2.0),
            Video(path=to_file_uri("/movies/c.mp4"), mtime=3.0),
        ])
        before = repo.count()
        assert before == 3, "前置：DB 應有 3 筆"

        resp = client.post("/api/gallery/thumb/clear")

        assert resp.status_code == 200
        assert repo.count() == before, \
            f"videos DB row 數不得變（清前 {before}，清後 {repo.count()}）"


# ============ TASK-71c P2-A：double-decode（字面 % 路徑 miss → 404）============

class TestGetThumbDoubleDecodeP2A:
    """P2-A：get_thumb 對 FastAPI 已 decode 的 path 再 unquote → double-decode。
    路徑含字面 % 字元（如 file:///nas/Test%20File.mp4）→ key 失配 → miss 404。
    修法：移除 get_thumb 內的 path = unquote(path)，信任 FastAPI 已 decode。
    """

    def test_miss_with_literal_percent_in_path(self, client, app_sandbox, tmp_path):
        """P2-A RED → GREEN：path 含字面 %，FastAPI 已 decode，handler 不應再 unquote。
        TestClient 走真 FastAPI decode pipeline（quote → ASGI → FastAPI decode → handler）。
        修前 double-decode → key 失配 → 404（RED）。修後 200（GREEN）。
        """
        # path 含字面 %（不是 URL encode 序列，而是檔名本身含 % 的字串）
        v_path = to_file_uri("/nas/Test%20File.mp4")  # 字面 % 在 URI 中
        _seed(app_sandbox, v_path, _make_small_jpg(tmp_path / "cover_percent.jpg"))

        # TestClient(httpx) 自動 percent-encode params → FastAPI decode 一次 → handler 收到的
        # path 應等於原始 v_path（含字面 %）。修前多餘 unquote 會再 decode 一次 → key 失配。
        resp = client.get("/api/gallery/thumb", params={"path": v_path})

        # 修前：double-decode → key 失配 → 404（RED）
        # 修後：handler 直接用 FastAPI decode 後的值 → key 命中 → 不是 404（GREEN）
        assert resp.status_code != 404, (
            f"path 含字面 % 不應 double-decode 導致 key 失配 404，實際 {resp.status_code}\n"
            f"v_path={v_path!r}"
        )


# ============ TASK-71c P2-B：miss 路徑無 disabled gate ============

class TestGetThumbMissDisabledGateP2B:
    """P2-B：get_thumb miss 路徑未先檢查 thumbnail_cache_enabled，
    用戶關閉快取後仍重生 WebP → 「關閉並清除」無效。
    修法：generate 前加 gate，disabled → fall through 到 fallback 原圖。
    """

    def test_miss_disabled_does_not_generate(self, client, app_sandbox, tmp_path):
        """P2-B RED → GREEN：使用者關掉快取後，miss 路徑不再做縮圖，給原圖。"""
        app_sandbox.write_config(thumbnail_cache_enabled=False)
        uri = to_file_uri("/movies/disabled_test.mp4")
        _seed(app_sandbox, uri, _make_small_jpg(tmp_path / "cover_disabled.jpg"))

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert not thumbnail_cache.thumb_file_for(uri).exists()
        # fallback 原圖：200 image/jpeg（不是 404、不是 image/webp）
        assert resp.status_code == 200, (
            f"disabled miss 應 fallback 原圖 200，實際 {resp.status_code}"
        )
        assert resp.headers["content-type"] == "image/jpeg", (
            f"fallback 應是原圖 jpeg，實際 {resp.headers['content-type']}"
        )


# ============ TASK-91-T2b #9/#10/#11: WSL+UNC path_mappings 反解 ============

class TestUriToLocalFsPathReverseMappingThumb:
    """get_thumb miss 分支（#9 首次 generate 用的 cover_fs / #10 generate 後
    re-read 的 fresh_fs）在 WSL + UNC path_mappings 環境下，餵給磁碟 I/O
    （thumbnail_cache.generate/os.path.exists）的路徑必須是反解後的本機路徑，
    而不是裸 uri_to_fs_path() 產生的映射端 UNC 字串。
    """

    def test_get_thumb_miss_generate_uses_reverse_mapped_path(
        self, client, app_sandbox, tmp_path, monkeypatch
    ):
        """#9：miss→generate，DB cover_path 為 mapped UNC URI、config 帶 WSL+mapping
        → 反解成本機路徑才開得到檔、做得出縮圖（裸 UNC 字串在這裡不存在）。
        """
        import core.path_utils as path_utils
        from core.database import Video

        monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")
        cover = _make_small_jpg(tmp_path / "nas" / "cover.jpg")
        app_sandbox.write_config(gallery={"path_mappings": {str(cover.parent): "//NAS/share"}})
        uri = to_file_uri("/movies/wsl_unc.mp4")
        app_sandbox.repo().upsert_batch([Video(path=uri, mtime=100.0, cover_path="file://///NAS/share/cover.jpg")])

        resp = client.get("/api/gallery/thumb", params={"path": uri})

        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"
