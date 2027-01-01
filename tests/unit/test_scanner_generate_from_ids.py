"""
T60-2 / B1 regression — `POST /api/gallery/generate-from-ids` DB-miss scrape 路徑
須使用 scraper 回傳的 `tags` key（而非不存在的 `genres` key）建構 VideoInfo.genre。

Bug 來源：讀 `r.get('genres', [])`、實際 key 為 'tags' → NFO `<genre>` 欄位空白（用戶可見）。
"""
import hashlib
import json
import re
from pathlib import Path

from core.data_root import get_data_root
from core.scrapers.models import Video


def _generate(client, app_sandbox, number, tags=()):
    """庫裡沒有這部、來源查得到 → 產生自訂頁面；回 (頁面路徑, genre 欄位)。"""
    app_sandbox.sources(javbus=lambda n: Video(number=n, title="Scraped", date="2026-01-01", tags=list(tags), source="javbus"))
    response = client.post('/api/gallery/generate-from-ids', json={'numbers': [number]})
    assert response.status_code == 200
    body = response.json()
    assert body.get("success") is True
    path = Path(body["html_path"])
    genre = re.search(r'genre:("(?:[^"\\]|\\.)*")', path.read_text(encoding="utf-8")).group(1)
    return path, json.loads(genre)


class TestScannerGenerateFromIdsTags:
    """DB-miss scrape 路徑必須讀取 scraper 的 'tags' key 填入 genre 欄位。"""

    def test_db_miss_tags_populated_into_genre(self, client, app_sandbox):
        _path, genre = _generate(client, app_sandbox, 'SONE-100', ['巨乳', 'OL', '單體作品'])

        assert genre == '巨乳,OL,單體作品'


class TestScannerGenerateUsesResolveGalleryOutputPath:
    """TASK-153b-T3：generate-from-ids 經 resolve_gallery_output_path 落檔。"""

    @staticmethod
    def _keep(folder: Path):
        """既有檔案：產生前後 hash 不變（自訂／空值都不得搬既有檔）。"""
        existing = folder / "keep.html"
        existing.write_bytes(b"<html>keep-me</html>")
        return existing, hashlib.sha256(existing.read_bytes()).hexdigest()

    def test_empty_output_dir_writes_under_data_root(self, client, app_sandbox):
        """output_dir=''（預設）→ 寫入資料根之下。"""
        existing, before = self._keep(app_sandbox.root)

        path, _genre = _generate(client, app_sandbox, 'SNIS-001')

        assert path.parent == get_data_root() == app_sandbox.root
        assert path.exists()
        assert hashlib.sha256(existing.read_bytes()).hexdigest() == before

    def test_absolute_custom_dir_unchanged_and_hash_stable(self, client, app_sandbox, tmp_path):
        """自訂絕對路徑：寫入該處，既有 HTML hash 不變。"""
        custom = tmp_path / "custom_abs"
        custom.mkdir()
        existing, before = self._keep(custom)
        app_sandbox.write_config(gallery={"output_dir": str(custom)})

        path, _genre = _generate(client, app_sandbox, 'SNIS-002')

        assert path.parent == custom
        assert hashlib.sha256(existing.read_bytes()).hexdigest() == before
