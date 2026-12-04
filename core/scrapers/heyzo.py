"""HEYZO 日文影片頁爬蟲。"""
import re
from typing import Optional
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from lxml import etree

from core.logger import get_logger
from core.source_probe import ProbePlan, ProbeTarget
from .base import BaseScraper
from .models import Video, Actress, ScraperConfig
from . import site_gate

logger = get_logger(__name__)


def _text(node):
    return ' '.join(node.xpath('string(.)').split())


def _item(html, label):
    nodes = html.xpath('//div[starts-with(@class, "Movie_item")][span[normalize-space(.)=$label]]', label=label)
    return nodes[0] if nodes else None


def _links(node):
    return [value for a in node.xpath('.//a') if (value := _text(a))] if node is not None else []


def _date(node):
    value = _text(node) if node is not None else ''
    match = re.search(r'(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日', value)
    return f'{match[1]}-{int(match[2]):02d}-{int(match[3]):02d}' if match else ''


def _rating(node):
    value = _text(node) if node is not None else ''
    score = re.search(r'(\d+(?:\.\d+)?)', value)
    votes = re.search(r'コメント\s*(\d+)\s*件', value)
    return (float(score[1]) if score else None, int(votes[1]) if votes else None)


def _sample_images(html, base_url):
    images = []
    for src in html.xpath('//main//img/@src'):
        parsed = urlsplit(src)
        src = parse_qs(parsed.query).get('url', [src])[0]
        src = urljoin(base_url, src)
        if re.search(r'/gallery/thumbnail_\d+\.jpg(?:\?.*)?$', src):
            src = src.replace('/gallery/thumbnail_', '/gallery/')
            if src not in images:
                images.append(src)
    return images


def _parse_page(content, number, url, source):
    html = etree.fromstring(content, etree.HTMLParser())
    titles = html.xpath('//h1')
    title = _text(titles[0]) if titles else ''
    if not title:
        logger.warning('HEYZO: page format changed for %s — title missing', number)
        return None
    memo = html.xpath('//p[starts-with(@class, "Movie_memo")]')
    covers = html.xpath('//meta[@property="og:image"]/@content')
    series = _links(_item(html, 'シリーズ'))
    rating, votes = _rating(_item(html, '評価'))
    return Video(
        number=f'HEYZO-{number}', title=title,
        actresses=[Actress(name=name) for name in _links(_item(html, '出演'))],
        date=_date(_item(html, '配信日')), maker='HEYZO',
        cover_url=urljoin(url, covers[0]) if covers else '',
        tags=_links(_item(html, 'タグ')), source=source, detail_url=url,
        rating=rating, votes=votes, summary=_text(memo[0]) if memo else '',
        series=series[0] if series and series[0].strip('-—― ') else '',
        duration=None, sample_images=_sample_images(html, url),
    )


class HEYZOScraper(BaseScraper):
    """從 HEYZO 日文頁取得影片資料。"""

    BASE_URL = 'https://www.heyzo.com/movie/{num}'
    SAMPLE_NUM = '0783'

    def __init__(self, config: Optional[ScraperConfig] = None):
        super().__init__(config)
        self._session = self._new_session()
        self._session.headers.update({
            'User-Agent': self.config.user_agent,
            # 缺少 Accept 時站方會回傳 404。
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'en-US,en;q=0.9,ja;q=0.8',
        })

    def _get_source_name(self) -> str:
        return 'heyzo'

    def probe_plan(self, timeout):
        """測試連線使用與搜尋相同的日文樣本頁。"""
        url = self.BASE_URL.format(num=self.SAMPLE_NUM)

        def send():
            return self._session.get(url, timeout=timeout, stream=True)
        return ProbePlan([ProbeTarget('www.heyzo.com', send, ok_404=True)])

    def _extract_heyzo_num(self, number: str) -> Optional[str]:
        number = number.strip().upper()
        match = re.match(r'^HEYZO-(\d+)$', number)
        if match:
            return match.group(1)
        if re.match(r'^\d+$', number):
            return number
        return None

    def search(self, number: str) -> Optional[Video]:
        heyzo_num = self._extract_heyzo_num(number)
        if not heyzo_num:
            logger.debug('HEYZO: invalid number format: %s', number)
            return None
        heyzo_num = heyzo_num.zfill(4)
        url = self.BASE_URL.format(num=heyzo_num)
        site_gate.wait_turn(self.source_name, self.config.delay)
        try:
            resp = self._session.get(url, timeout=self.config.timeout)
            if resp.status_code == 404:
                return None
            if resp.status_code != 200:
                logger.debug('HEYZO page: HTTP %s for %s', resp.status_code, heyzo_num)
                return None
            video = _parse_page(resp.content, heyzo_num, url, self.source_name)
            if video:
                site_gate.mark_done(self.source_name)
            return video
        except requests.Timeout as e:
            raise TimeoutError(f'HEYZO request timeout for {number}') from e
        except Exception as e:
            logger.warning('HEYZO search failed for %s: %s', number, e)
            return None

    def search_by_keyword(self, keyword: str, limit: int = 20) -> list[Video]:
        """HEYZO 無公開搜尋 API，將關鍵字當番號處理。"""
        result = self.search(keyword)
        return [result] if result else []
