"""測試 Scanner SQLite 整合"""
import pytest
import tempfile
from pathlib import Path

from core.gallery_scanner import VideoScanner


@pytest.fixture
def temp_video_dir():
    """建立臨時影片目錄"""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


def create_video_file(dir_path: Path, name: str, size: int = 1024 * 1024) -> Path:
    """建立測試影片檔案"""
    video_path = dir_path / name
    with open(video_path, 'wb') as f:
        f.write(b'0' * size)
    return video_path


def create_nfo_file(video_path: Path, title: str = "測試影片", num: str = "ABC-123",
                    actor: str = "演員A", maker: str = "片商") -> Path:
    """建立測試 NFO 檔案"""
    nfo_path = video_path.with_suffix('.nfo')
    nfo_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<movie>
    <title>{title}</title>
    <num>{num}</num>
    <maker>{maker}</maker>
    <actor><name>{actor}</name></actor>
</movie>
"""
    with open(nfo_path, 'w', encoding='utf-8') as f:
        f.write(nfo_content)
    return nfo_path


class TestZeroSizeExtensionExemption:
    """.strm min_size exemption in fast_scan_directory"""

    def test_strm_not_filtered_by_min_size(self, temp_video_dir):
        """A .strm file with 100 bytes should NOT be filtered by min_size (ZERO_SIZE_EXTENSIONS exemption)"""
        from core.gallery_scanner import fast_scan_directory, VIDEO_EXTENSIONS
        # Create a .strm file (100 bytes - normally would be filtered by 1MB min_size)
        strm_file = temp_video_dir / "test.strm"
        strm_file.write_bytes(b'x' * 100)

        # Create a regular .mp4 file (100 bytes - should be filtered by 1MB min_size)
        mp4_file = temp_video_dir / "small.mp4"
        mp4_file.write_bytes(b'x' * 100)

        # Scan with 1MB min_size
        extensions = VIDEO_EXTENSIONS | {'.strm'}
        results = fast_scan_directory(str(temp_video_dir), extensions, min_size_bytes=1 * 1024 * 1024)

        # .strm should be found (exempted from min_size), .mp4 should be filtered out
        found_paths = [r['path'] for r in results]
        assert any('test.strm' in p for p in found_paths), \
            ".strm file should NOT be filtered by min_size"
        assert not any('small.mp4' in p for p in found_paths), \
            "small .mp4 file should be filtered by min_size"


class TestSampleImagesScanner:
    """extrafanart 掃描邊界條件測試"""

    def test_extrafanart_any_image_file_included(self, temp_video_dir):
        """非 fanart* 檔名與非 jpg 圖片都會被收；非圖片副檔名不收"""
        from core.gallery_scanner import VideoScanner
        video_path = create_video_file(temp_video_dir, "test.mp4")
        create_nfo_file(video_path)
        extrafanart = temp_video_dir / "extrafanart"
        extrafanart.mkdir()
        (extrafanart / "fanart1.jpg").write_bytes(b"img")
        (extrafanart / "fanart1.png").write_bytes(b"img")
        (extrafanart / "thumb.jpg").write_bytes(b"img")
        (extrafanart / "extrafanart-1.jpg").write_bytes(b"img")
        (extrafanart / "notes.txt").write_bytes(b"txt")
        scanner = VideoScanner()
        info = scanner.scan_file(str(video_path))
        names = [s.split("/")[-1] for s in info.sample_images]
        assert names == [
            "extrafanart-1.jpg",
            "fanart1.jpg",
            "fanart1.png",
            "thumb.jpg",
        ]


class TestSampleImagesDB:
    """sample_images DB 序列化/反序列化邊界條件"""


    def test_migration_adds_sample_images_column(self, tmp_path):
        """migration: 舊 schema 無 sample_images 欄位，init_db 後應自動補齊"""
        import sqlite3
        from core.database import init_db

        db_path = tmp_path / "migration_test.db"

        # 建立舊 schema（不含 sample_images、director、label 欄位）
        conn = sqlite3.connect(str(db_path))
        conn.execute("""
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT UNIQUE NOT NULL,
                number TEXT,
                title TEXT,
                original_title TEXT,
                actresses TEXT,
                maker TEXT,
                tags TEXT,
                duration INTEGER,
                size_bytes INTEGER,
                cover_path TEXT,
                release_date TEXT,
                mtime REAL,
                nfo_mtime REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        conn.close()

        # 執行 init_db（應執行 migration）
        init_db(db_path)

        # 驗證 sample_images 欄位存在
        conn = sqlite3.connect(str(db_path))
        cols = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
        conn.close()
        assert 'sample_images' in cols, "migration 應補齊 sample_images 欄位"
