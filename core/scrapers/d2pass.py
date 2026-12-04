"""D2Pass 聯合爬蟲（1Pondo / Caribbeancom / 10musume）"""
import html
import re
import requests
from typing import Optional

from core.logger import get_logger

logger = get_logger(__name__)
from .base import BaseScraper
from .models import Video, Actress, ScraperConfig
from . import site_gate
from core.source_probe import ProbePlan, ProbeTarget


def _extract_spec_block(html_text: str, label: str) -> Optional[str]:
    """精確錨定 <span class="spec-title">{label}</span> 到下一個 </li> 之間的內容。

    取代裸子字串 re.search(label...) 的錯誤做法——裸字串會撈到頁面別處（meta description／
    導覽選單）第一個同名子字串，見 CD-155c-2。找不到錨點回 None。
    """
    m = re.search(
        r'<span class="spec-title">' + re.escape(label) + r'</span>(.*?)</li>',
        html_text, re.DOTALL
    )
    return m.group(1) if m else None


def _extract_actress_names(block: str) -> list[str]:
    """從 spec block 抓 itemprop="name" 包裝的女優名字（支援多位）。"""
    names = re.findall(r'<span itemprop="name">([^<]+)</span>', block)
    return [n.strip() for n in names if n.strip()]


def is_d2pass_number(movie_id: str) -> bool:
    """判定是否為 d2pass 日期式番號（6 位日期＋分隔符＋2 位以上尾碼）。"""
    return re.fullmatch(r'\d{6}[-_]\d{2,}', movie_id) is not None


class D2PassScraper(BaseScraper):
    """
    D2Pass 聯合爬蟲 — 共享 JSON API，不同 base URL

    三個站點使用相同 API 路徑格式：
      /dyn/phpauto/movie_details/movie_id/{movie_id}.json

    番號格式偵測：
      DDMMYY-NNN  → Caribbeancom first
      DDMMYY_NNN  → 1Pondo first（3-digit suffix）
      DDMMYY_NN   → 10musume first（2-digit suffix）
    """

    SITES = {
        '1pondo':       'https://www.1pondo.tv/dyn/phpauto/movie_details/movie_id/{id}.json',
        'caribbeancom': 'https://b.caribbeancom.com/dyn/phpauto/movie_details/movie_id/{id}.json',
        '10musume':     'https://www.10musume.com/dyn/phpauto/movie_details/movie_id/{id}.json',
    }

    SITE_DETAIL_URL = {
        '1pondo':       'https://www.1pondo.tv/movies/{id}/',
        'caribbeancom': 'https://www.caribbeancom.com/moviepages/{id}/index.html',
        '10musume':     'https://www.10musume.com/moviepages/{id}/index.html',
    }

    def __init__(self, config: Optional[ScraperConfig] = None):
        super().__init__(config)
        self._session = self._new_session()
        self._session.headers.update({
            'User-Agent': self.config.user_agent,
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'ja-JP,ja;q=0.9',
            'Referer': 'https://www.1pondo.tv/',
        })

    SAMPLE_IDS = {'1pondo': '012523_001', 'caribbeancom': '012523-001', '10musume': '012523_01'}

    def _get_source_name(self) -> str:
        return "d2pass"

    def probe_plan(self, timeout):
        """測試連線：三站各打一個樣本資源（Caribbeancom 打 www. 詳情頁，b. 的 JSON 端點恆 404）。"""
        urls = {
            '1pondo': self.SITES['1pondo'],
            'caribbeancom': self.SITE_DETAIL_URL['caribbeancom'],
            '10musume': self.SITES['10musume'],
        }
        targets = []
        for site, template in urls.items():
            url = template.format(id=self.SAMPLE_IDS[site])

            def send(url=url):
                return self._session.get(url, timeout=timeout, stream=True)
            host = url.split('//', 1)[1].split('/', 1)[0]
            targets.append(ProbeTarget(host, send, ok_404=True))
        return ProbePlan(targets, mode='all')

    def normalize_number(self, number: str) -> str:
        """
        Override：D2Pass 番號不做大寫化或加 hyphen 處理。
        日期型番號 (120415_201, 071409-113) 必須原樣傳入 API URL。
        """
        return number.strip()

    def _detect_site_order(self, number: str) -> list[str]:
        """
        根據番號格式決定 site 嘗試順序。

        Returns:
            site key 列表，按嘗試優先順序排列
        """
        if re.match(r'^\d{6}-\d{2,3}$', number):
            # 071409-113 → Caribbeancom（hyphen）
            return ['caribbeancom', '1pondo', '10musume']
        elif re.match(r'^\d{6}_\d{3}$', number):
            # 120415_201 → 1Pondo（underscore, 3-digit）
            return ['1pondo', 'caribbeancom', '10musume']
        elif re.match(r'^\d{6}_\d{2}$', number):
            # 082912_01 → 10musume（underscore, 2-digit）
            return ['10musume', '1pondo', 'caribbeancom']
        else:
            return ['1pondo', 'caribbeancom', '10musume']

    def _fetch_json(self, site: str, movie_id: str) -> Optional[dict]:
        """
        從指定站點取得 JSON 資料。

        Returns:
            解析後的 dict，失敗返回 None
        """
        url = self.SITES[site].format(id=movie_id)
        try:
            resp = self._session.get(url, timeout=self.config.timeout)
            if resp.status_code == 404:
                logger.debug(f"D2Pass {site}: 404 for {movie_id}")
                return None
            if resp.status_code != 200:
                logger.debug(f"D2Pass {site}: HTTP {resp.status_code} for {movie_id}")
                return None
            return resp.json()
        except requests.Timeout:
            logger.debug(f"D2Pass {site}: timeout for {movie_id}")
            return None
        except Exception as e:
            logger.debug(f"D2Pass {site}: error for {movie_id}: {e}")
            return None

    def _parse_json(self, data: dict, site: str, movie_id: str) -> Optional[Video]:
        """
        將 D2Pass JSON 解析為 Video 物件。

        Args:
            data: 解析後的 JSON dict
            site: 站點 key（'1pondo'/'caribbeancom'/'10musume'）
            movie_id: 原始番號（如 '120415_201'）

        Returns:
            Video 物件，解析失敗返回 None
        """
        if not data.get('Status', False):
            return None

        title = data.get('Title') or data.get('TitleEn') or ''
        if not title:
            return None

        # 女優列表（日文名優先）
        actresses_ja = data.get('ActressesJa') or []
        actresses_en = data.get('ActressesEn') or []
        actress_names = actresses_ja or actresses_en

        # 若 ActressesJa/En 均為空，從 ActressesList 取
        if not actress_names:
            actress_list = data.get('ActressesList') or {}
            actress_names = [
                v.get('NameJa') or v.get('NameEn', '')
                for v in actress_list.values()
                if v.get('NameJa') or v.get('NameEn')
            ]

        actresses = [Actress(name=name) for name in actress_names if name]

        # 封面（ThumbHigh 優先，再 MovieThumb）
        cover_url = data.get('ThumbHigh') or data.get('MovieThumb') or ''
        if not cover_url and site == 'caribbeancom':
            cover_url = f'https://www.caribbeancom.com/moviepages/{movie_id}/images/l_l.jpg'
        if not cover_url and site == '1pondo':
            cover_url = f'https://www.1pondo.tv/assets/sample/{movie_id}/str.jpg'

        # 標籤（日文名優先）
        tags = data.get('UCNAME') or data.get('UCNAMEEn') or []
        # 過濾解析度標籤（如 "720p", "1080p"）
        tags = [t for t in tags if not re.match(r'^\d+p$', t)]

        # 詳情頁 URL
        detail_url = self.SITE_DETAIL_URL[site].format(id=movie_id)

        # AvgRating（Video 選用欄位）— <=5 sanity guard，畸形值 (>5) 丟棄
        avg_rating = data.get('AvgRating')
        rating = None
        if avg_rating is not None:
            avg_f = float(avg_rating)
            rating = avg_f if avg_f <= 5 else None

        # 簡介（日文 Desc）
        summary = data.get('Desc') or ''

        # Series
        series = data.get('Series') or data.get('SeriesJa') or data.get('SeriesEn') or ''

        # Duration（秒 → 分鐘；可能是整數或字串）
        duration_raw = data.get('Duration')
        duration: Optional[int] = None
        if duration_raw is not None:
            try:
                duration = int(duration_raw) // 60
            except (ValueError, TypeError):
                pass

        # SampleImages
        sample_images: list = data.get('SampleImages') or []

        return Video(
            number=movie_id,
            title=title,
            actresses=actresses,
            date=data.get('Release', ''),
            maker='',  # D2Pass JSON 無片商欄位
            cover_url=cover_url,
            tags=tags,
            source=self.source_name,
            detail_url=detail_url,
            rating=rating,
            series=series,
            duration=duration,
            sample_images=sample_images,
            summary=summary,
        )

    def _fetch_gallery_from_html(self, site: str, movie_id: str) -> list[str]:
        """caribbeancom HTML 頁面から gallery 画像 URL を抽出する。

        1pondo / 10musume は SPA のため raw HTML に gallery が含まれず、
        画像 URL も会員限定（404）のため caribbeancom のみ対応。
        """
        html_url = self.SITE_DETAIL_URL[site].format(id=movie_id)
        try:
            resp = self._session.get(html_url, timeout=self.config.timeout)
            if resp.status_code != 200:
                return []
            # Extract images/l/NNN.jpg pattern
            nums = re.findall(r'images/l/(\d{3})\.jpg', resp.text)
            if not nums:
                return []
            base = f'https://www.caribbeancom.com/moviepages/{movie_id}/images/l'
            # Deduplicate while preserving order
            seen = set()
            images = []
            for n in nums:
                if n not in seen:
                    seen.add(n)
                    images.append(f'{base}/{n}.jpg')
            return images
        except Exception as e:
            logger.debug(f"D2Pass gallery fetch failed for {site}/{movie_id}: {e}")
            return []

    def _parse_caribbeancom_html(self, movie_id: str) -> Optional[Video]:
        """caribbeancom JSON API 404 時的 HTML fallback。

        從 HTML 頁面解析完整 Video（含 gallery）。
        用 regex 解析，不引入 BeautifulSoup/lxml 依賴。
        """
        html_url = self.SITE_DETAIL_URL['caribbeancom'].format(id=movie_id)
        try:
            resp = self._session.get(html_url, timeout=self.config.timeout)
            if resp.status_code != 200:
                logger.debug(f"D2Pass caribbeancom HTML fallback: HTTP {resp.status_code} for {movie_id}")
                return None
            html_text = resp.text

            # Title — <h1> 第一個
            title = ''
            m = re.search(r'<h1[^>]*>([^<]+)</h1>', html_text)
            if m:
                title = m.group(1).strip()
            if not title:
                logger.debug(f"D2Pass caribbeancom HTML fallback: no title found for {movie_id}")
                return None

            # Duration — 再生時間 後的 HH:MM:SS → 分鐘
            duration: Optional[int] = None
            m = re.search(r'再生時間.*?(\d{2}):(\d{2}):(\d{2})', html_text, re.DOTALL)
            if m:
                h, mn, _s = int(m.group(1)), int(m.group(2)), int(m.group(3))
                duration = h * 60 + mn

            # Series — 精確錨定 <span class="spec-title">シリーズ</span> 到下一個 </li>（CD-155c-2／3）
            series = ''
            series_block = _extract_spec_block(html_text, 'シリーズ')
            if series_block:
                m = re.search(r'<a[^>]*>([^<]+)</a>', series_block)
                if m:
                    series = m.group(1).strip()

            # Actresses — 精確錨定 <span class="spec-title">出演</span>，抓 itemprop="name"（CD-155c-2／4）
            actresses: list[Actress] = []
            actor_block = _extract_spec_block(html_text, '出演')
            if actor_block:
                actresses = [Actress(name=n) for n in _extract_actress_names(actor_block)]

            # Tags — タグ 後的 </li> 區間內所有 <a> 文字
            tags: list[str] = []
            m = re.search(r'タグ(.*?)</li>', html_text, re.DOTALL)
            if m:
                block = m.group(1)
                tags = [t.strip() for t in re.findall(r'<a[^>]*>([^<]+)</a>', block) if t.strip()]
                # 過濾解析度標籤
                tags = [t for t in tags if not re.match(r'^\d+p$', t)]

            # Gallery — images/l/NNN.jpg pattern（去重保序）
            nums = re.findall(r'images/l/(\d{3})\.jpg', html_text)
            seen: set[str] = set()
            sample_images: list[str] = []
            base = f'https://www.caribbeancom.com/moviepages/{movie_id}/images/l'
            for n in nums:
                if n not in seen:
                    seen.add(n)
                    sample_images.append(f'{base}/{n}.jpg')

            # Summary — <p itemprop="description"> 內文（去內層標籤 + unescape）
            summary = ''
            m = re.search(r'<p[^>]*itemprop="description"[^>]*>(.*?)</p>', html_text, re.DOTALL)
            if m:
                summary = re.sub(r'<[^>]+>', '', m.group(1))
                summary = html.unescape(summary).strip()

            # Rating — meta-rating span 內 filled ★ rune-count（0–5）
            rating: Optional[float] = None
            m = re.search(r'meta-rating[^>]*>([^<]*)</span>', html_text)
            if m:
                stars = m.group(1).count('★')
                if 0 < stars <= 5:
                    rating = float(stars)

            # Cover
            cover_url = f'https://www.caribbeancom.com/moviepages/{movie_id}/images/l_l.jpg'

            # Detail URL
            detail_url = self.SITE_DETAIL_URL['caribbeancom'].format(id=movie_id)

            return Video(
                number=movie_id,
                title=title,
                actresses=actresses,
                date='',
                maker='',
                cover_url=cover_url,
                tags=tags,
                source=self.source_name,
                detail_url=detail_url,
                rating=rating,
                series=series,
                duration=duration,
                sample_images=sample_images,
                summary=summary,
            )
        except Exception as e:
            logger.debug(f"D2Pass caribbeancom HTML fallback failed: {e}")
            return None

    def search(self, number: str) -> Optional[Video]:
        """
        搜尋影片資訊。

        Args:
            number: 番號（如 120415_201, 071409-113, 082912_01）

        Returns:
            Video 物件，找不到返回 None
        """
        movie_id = self.normalize_number(number)
        if not is_d2pass_number(movie_id):
            logger.debug("D2Pass: 番號格式不符，略過 %s", movie_id)
            return None
        site_order = self._detect_site_order(movie_id)

        site_gate.wait_turn(self.source_name, self.config.delay)
        for site in site_order:
            try:
                data = self._fetch_json(site, movie_id)
                if data is None:
                    # caribbeancom JSON API 全面 404，嘗試 HTML fallback
                    if site == 'caribbeancom':
                        video = self._parse_caribbeancom_html(movie_id)
                        if video is not None:
                            site_gate.mark_done(self.source_name)
                            return video
                    continue

                video = self._parse_json(data, site, movie_id)
                if video is not None:
                    # caribbeancom HTML has gallery images; 1pondo/10musume are member-only
                    if not video.sample_images and site == 'caribbeancom':
                        gallery = self._fetch_gallery_from_html(site, movie_id)
                        if gallery:
                            video = video.model_copy(update={'sample_images': gallery})
                    site_gate.mark_done(self.source_name)
                    return video

            except requests.Timeout as e:
                raise TimeoutError(f"D2Pass request timeout for {number}") from e
            except Exception as e:
                logger.warning(f"D2Pass search failed for {number} on {site}: {e}")
                continue

        return None

    def search_by_keyword(self, keyword: str, limit: int = 20) -> list[Video]:
        """
        關鍵字搜尋。D2Pass 無關鍵字搜尋 API，直接當番號處理。

        Args:
            keyword: 搜尋關鍵字（會被當作番號處理）
            limit: 最大結果數（D2Pass 只返回 1 筆）

        Returns:
            Video 列表（最多 1 筆）
        """
        result = self.search(keyword)
        return [result] if result else []
