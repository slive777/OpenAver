"""
test_api_gallery.py - 畫廊 API 整合測試

測試圖片代理等 Gallery API 端點。
"""

import base64
import json
import re
from pathlib import Path

import pytest
import requests
from _app_sandbox import jpeg
from starlette.responses import FileResponse, Response

from core.database import Video
from core.path_utils import to_file_uri
from core.scrapers.models import Video as ScrapedVideo


# ============ 圖片代理測試 ============

class TestImageProxy:
    """測試圖片代理 API /api/gallery/image"""

    def test_image_proxy_local_file(self, client, tmp_path, app_sandbox):
        """本地圖片檔案代理"""
        # 建立測試圖片
        test_image = tmp_path / "test.jpg"
        test_image.write_bytes(b'\xff\xd8\xff\xe0' + b'\x00' * 100)  # JPEG magic bytes

        app_sandbox.write_config(gallery={'directories': [str(tmp_path)]})

        response = client.get('/api/gallery/image', params={'path': str(test_image)})

        assert response.status_code == 200
        assert response.headers['content-type'] == 'image/jpeg'


    def test_image_proxy_svg_forbidden(self, client, tmp_path, app_sandbox):
        """不服務 .svg（可執行內容）；即使檔案在白名單目錄內也 403"""
        test_image = tmp_path / "logo.svg"
        test_image.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>')

        app_sandbox.write_config(gallery={'directories': [str(tmp_path)]})

        response = client.get('/api/gallery/image', params={'path': str(test_image)})

        assert response.status_code == 403


class TestImageProxyUNCAllowlist:
    """UNC NAS 路徑白名單 — 大小寫不敏感修正（TASK-62-NAS-UNC）"""

    def test_unc_host_uppercase_allowed(self, client, mocker, app_sandbox):
        """realpath 回傳 host 大寫 UNC → 白名單命中 → 200"""
        # 白名單設 \\DiskStation\usbshare1，realpath 回傳 \\DISKSTATION\usbshare1\a.jpg
        app_sandbox.write_config(gallery={'directories': [r'\\DiskStation\usbshare1']})
        # TASK-89a-T2 (CD-89a-7): scope the fake host-case rewrite to the two UNC
        # strings this test is about. A blanket return_value would ALSO corrupt the
        # off-flavor fixed-root candidate that _image_whitelist_dirs now always
        # injects (config omits `scraper` → defaults off), making every realpath()
        # return the same value and spuriously widening the whitelist.
        request_path = r'\\DiskStation\usbshare1\a.jpg'
        dir_path = r'\\DiskStation\usbshare1'
        fake_realpath_result = r'\\DISKSTATION\usbshare1\a.jpg'
        mocker.patch(
            'os.path.realpath',
            side_effect=lambda p: fake_realpath_result if p in (request_path, dir_path) else p,
        )
        mocker.patch('os.path.exists', return_value=True)

        async def sent(_self, scope, receive, send):  # 假路徑沒有檔案可送，只看白名單放不放行
            await Response(status_code=200)(scope, receive, send)
        mocker.patch.object(FileResponse, '__call__', sent)

        response = client.get('/api/gallery/image', params={'path': request_path})
        assert response.status_code == 200

    def test_unc_outside_allowlist_still_403(self, client, mocker, app_sandbox):
        """realpath 回傳白名單外 UNC → 403（安全守衛不退化）"""
        app_sandbox.write_config(gallery={'directories': [r'\\DiskStation\usbshare1']})
        # TASK-89a-T2 (CD-89a-7): scope the realpath rewrite to the ONE request
        # path (same rationale as test_unc_host_uppercase_allowed) so a blanket
        # mock doesn't corrupt the off-flavor fixed-root candidate that
        # _image_whitelist_dirs now always injects. This must still exercise the
        # realpath ESCAPE it exists for: the request normpath-looks INSIDE the
        # whitelist (\\DiskStation\usbshare1\evil.jpg) but realpath resolves it
        # OUT to \\OtherServer\secret — without the realpath step it would be
        # 200, so the mock is load-bearing (drop it → test goes 200 → RED).
        # Whitelist dir + off-candidate stay identity (not escaped).
        inside_looking = r'\\DiskStation\usbshare1\evil.jpg'
        escaped_outside = r'\\OtherServer\secret\evil.jpg'
        mocker.patch(
            'os.path.realpath',
            side_effect=lambda p: escaped_outside if p == inside_looking else p,
        )
        mocker.patch('os.path.exists', return_value=True)

        response = client.get('/api/gallery/image', params={'path': inside_looking})
        assert response.status_code == 403


class TestImageProxyOutputPath:
    """TASK-88c-T1: /api/gallery/image 白名單納入各來源非空 output_path"""

    def test_cover_under_output_path_allowed(self, client, tmp_path, app_sandbox):
        """封面在唯讀來源的 output_path 底下 → 200（原 403 → 現 200，Acceptance #16）"""
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        cover = out_dir / "MOVIE-001" / "poster.jpg"
        cover.parent.mkdir()
        cover.write_bytes(b'\xff\xd8\xff\xe0' + b'\x00' * 50)  # JPEG magic

        # TASK-89a-T2 (CD-89a-7): this test asserts a cover under the *configured*
        # output_path is whitelisted — that is media-server semantics now, so pin
        # external_manager to jellyfin. Under off, resolve_output_root ignores
        # output_path and returns the fixed output/lib/<name> root instead.
        app_sandbox.write_config(
            scraper={'external_manager': 'jellyfin'},
            gallery={'directories': [{'path': str(src_dir), 'readonly': True, 'output_path': str(out_dir)}]},
        )

        response = client.get('/api/gallery/image', params={'path': str(cover)})
        assert response.status_code == 200
        assert response.headers['content-type'] == 'image/jpeg'

    def test_file_outside_output_path_still_403(self, client, tmp_path, app_sandbox):
        """檔案在 output_path 外、且不在任何 src.path 底下 → 403（守衛不退化）"""
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        cover = elsewhere / "poster.jpg"
        cover.write_bytes(b'\xff\xd8\xff\xe0' + b'\x00' * 50)

        app_sandbox.write_config(
            gallery={'directories': [{'path': str(src_dir), 'readonly': True, 'output_path': str(out_dir)}]})

        response = client.get('/api/gallery/image', params={'path': str(cover)})
        assert response.status_code == 403


# ============ Gallery View 測試 ============

class TestGalleryView:
    """測試 Gallery 列表檢視"""

    def test_view_list_with_html(self, client, app_sandbox, tmp_path):
        """有 HTML 檔案時應返回 200 HTML 內容"""
        (tmp_path / "gallery_output.html").write_text('<html><body>Test Gallery</body></html>', encoding='utf-8')
        app_sandbox.write_config(gallery={'output_dir': str(tmp_path)})

        response = client.get('/api/gallery/view')

        assert response.status_code == 200
        assert 'text/html' in response.headers.get('content-type', '')


# ============ Generate From IDs 測試 ============

class TestGenerateFromIds:
    """測試 POST /api/gallery/generate-from-ids（封面嵌入功能）"""

    COVER_URL = 'https://www.javbus.com/pics/cover/SONE-205.jpg'

    @staticmethod
    def _generate(client, **body):
        """按下產生自訂頁面，回 (回應, 頁面裡第一部片的封面欄位)。"""
        response = client.post('/api/gallery/generate-from-ids', json={'numbers': ['SONE-205'], **body})
        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        page = Path(data['html_path']).read_text(encoding='utf-8')
        row = re.search(r'videos\[0\] = .*?img:("(?:[^"\\]|\\.)*")', page)
        return data, json.loads(row.group(1))

    def _found_online(self, app_sandbox, mocker, status_or_bytes):
        """庫裡沒有、來源查得到；圖床收到的請求記下來。"""
        app_sandbox.sources(javbus=lambda n: ScrapedVideo(number=n, title='Test', cover_url=self.COVER_URL, source='javbus'))
        sent = []

        def send(_adapter, request, **_kwargs):  # 要看 Referer，`images()` 只給網址
            sent.append(request)
            if status_or_bytes is None:
                raise requests.exceptions.Timeout(request.url)
            got = requests.Response()
            got.url, got.status_code, got._content = request.url, 200, status_or_bytes
            got.headers['Content-Type'] = 'image/jpeg'
            return got

        mocker.patch.object(requests.adapters.HTTPAdapter, 'send', send)
        return sent

    def test_embed_covers_downloads_with_site_referer(self, client, app_sandbox, mocker):
        """網路上查到的片，封面嵌進頁面；下載時帶該站 Referer（不帶會被擋）。"""
        sent = self._found_online(app_sandbox, mocker, jpeg())

        data, img = self._generate(client, embed_covers=True)

        assert (data['embedded_count'], data['embed_failed_count']) == (1, 0)
        assert img == 'data:image/jpeg;base64,' + base64.b64encode(jpeg()).decode('ascii')
        assert sent[-1].headers['Referer'] == 'https://www.javbus.com/'

    def test_embed_covers_false(self, client, app_sandbox, mocker):
        """不勾嵌入 → 不下載任何圖，頁面留原網址。"""
        sent = self._found_online(app_sandbox, mocker, jpeg())

        data, img = self._generate(client, embed_covers=False)

        assert sent == []
        assert img == self.COVER_URL
        assert 'embedded_count' not in data

    def test_embed_cover_failure_graceful(self, client, app_sandbox, mocker):
        """圖床逾時 → 頁面照樣產生，封面留原網址。"""
        self._found_online(app_sandbox, mocker, None)

        data, img = self._generate(client)

        assert img == self.COVER_URL
        assert (data['embedded_count'], data['embed_failed_count']) == (0, 1)

    @pytest.mark.parametrize('mapped', [False, True], ids=['本機封面', 'WSL 對應的 NAS 封面'])
    def test_embed_local_cover(self, client, app_sandbox, tmp_path, monkeypatch, mapped):
        """庫裡的片，封面從磁碟讀；NAS 路徑要反解回本機才讀得到（TASK-91-T2b #14）。"""
        import core.path_utils as path_utils

        cover = tmp_path / "nas" / "cover.jpg"
        cover.parent.mkdir()
        cover.write_bytes(jpeg('blue'))
        cover_uri = to_file_uri(str(cover))
        if mapped:
            monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")
            app_sandbox.write_config(gallery={'path_mappings': {str(cover.parent): "//NAS/share"}})
            cover_uri = "file://///NAS/share/cover.jpg"
        app_sandbox.repo().upsert(Video(path=to_file_uri('/movies/SONE-205.mp4'), number='SONE-205', cover_path=cover_uri))

        _data, img = self._generate(client)

        assert img == 'data:image/jpeg;base64,' + base64.b64encode(cover.read_bytes()).decode('ascii')
