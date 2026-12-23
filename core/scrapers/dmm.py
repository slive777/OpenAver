"""DMM 爬蟲（官方 GraphQL API）"""
import json
import re
import requests
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

from core.logger import get_logger
from core.name_match import split_paren_name
from core import dmm_prefetched

logger = get_logger(__name__)
from .base import BaseScraper
from .errors import SourceBlocked, SourceUnreachable
from .models import Video, Actress, ScraperConfig
from .utils import rate_limit, br_to_newline
from . import site_gate
from core.source_probe import ProbePlan, ProbeTarget


# 出貨前綴表路徑（專案根目錄，依片商分組）
PROJECT_ROOT = Path(__file__).parent.parent.parent
SHIPPED_TABLE_FILE = PROJECT_ROOT / "dmm_prefix_table.json"

# module-level capability cache（三態）
# None = 未知（首次或暫時性失敗），True = schema 支援，False = schema 不支援
_genres_supported: Optional[bool] = None
_sample_images_supported: Optional[bool] = None
_review_supported: Optional[bool] = None

# 出貨表快取（None = 尚未讀）
_shipped_table_cache: Optional[dict] = None


def _actress_main_name(name):
    """DMM 女優名只留主名：去掉結尾一段全形括號（舊名）；去完為空則回原名。"""
    return split_paren_name(name)[0]


# ── GraphQL 傳輸層（175c-T6）──────────────────────────────────────────────
_MAX_OFFSET = 10000  # 站方上限：offset > 10000 回 200＋validation error，本地擋下不發請求
_MAX_LIMIT = 100     # 單頁上限
_MAX_FACTS = 100     # fetch_facts 單次 alias 批次的 id 上限（呼叫端視窗上限即 _MAX_LIMIT）
_MAX_DETAILS = 50
_BLOCKED_STATUS = frozenset({403, 429, 503})
_BATCH_CORE_FIELDS = (
    "id title description packageImage { largeUrl } makerReleasedAt duration "
    "actresses { name } directors { id name } series { id name } label { id name } "
    "maker { name } makerContentId"
)
_BATCH_FIELD_GROUPS = {
    'genres': 'genres',
    'sampleImages': 'sample_images',
    'imageUrl': 'sample_images',
    'reviewSummary': 'review',
    'average': 'review',
}
_ALL_BATCH_GROUPS = frozenset({'genres', 'sample_images', 'review'})


def _batch_groups_to_drop(resp) -> frozenset[str]:
    """讀 422 的 errors[].message，只取第一個雙引號內欄位名完全相等比對；任一條對不上就三組全拿掉。"""
    try:
        body = resp.json()
    except ValueError:
        return _ALL_BATCH_GROUPS
    if not isinstance(body, dict):
        return _ALL_BATCH_GROUPS
    errors = body.get('errors')
    if not isinstance(errors, list) or not errors:
        return _ALL_BATCH_GROUPS
    drop: set[str] = set()
    for err in errors:
        if not isinstance(err, dict):
            return _ALL_BATCH_GROUPS
        msg = err.get('message')
        if not isinstance(msg, str):
            return _ALL_BATCH_GROUPS
        match = re.search(r'"([^"]+)"', msg)
        if not match:
            return _ALL_BATCH_GROUPS
        group = _BATCH_FIELD_GROUPS.get(match.group(1))
        if group is None:
            return _ALL_BATCH_GROUPS
        drop.add(group)
    return frozenset(drop)


class Named(NamedTuple):
    """站方給的 (id, 名稱) 對：系列／label／導演。"""
    id: str
    name: str


class Facts(NamedTuple):
    """fetch_facts 對單一 content_id 的事實：官方番號與系列／label／導演。"""
    maker_content_id: Optional[str]
    series: Optional[Named]
    label: Optional[Named]
    directors: list[Named]


class ListResult(NamedTuple):
    """list_contents 的回傳：rows 為站方原始 dict；total／has_next 來自 pageInfo（缺則 None／False）。"""
    rows: list[dict]
    total: Optional[int]
    has_next: bool


def _http_error(status: int) -> Exception:
    """非 200 的分類：403／429／503＝連得上但被擋；其他＝連不上（BE-PY-03：不得當成查無）。"""
    if status in _BLOCKED_STATUS:
        return SourceBlocked(f"DMM: HTTP {status}")
    return SourceUnreachable(f"DMM: HTTP {status}")


def _named(raw) -> Optional[Named]:
    if isinstance(raw, dict) and raw.get('id') and isinstance(raw.get('name'), str) and raw['name']:
        return Named(str(raw['id']), raw['name'])
    return None


def _flatten_shipped_table(raw: dict) -> dict[str, dict]:
    """展平出貨表 makers → {prefix: entry}；跨片商撞名時 raise。"""
    flat: dict[str, dict] = {}
    for maker, prefixes in raw.get("makers", {}).items():
        for prefix, entry in prefixes.items():
            if prefix in flat:
                raise ValueError(
                    f"dmm_prefix_table.json 撞名：前綴 '{prefix}' 同時出現在片商 "
                    f"'{flat[prefix]['_maker']}' 與 '{maker}' 底下"
                )
            flat[prefix] = {**entry, "_maker": maker}
    return flat


class DMMScraper(BaseScraper):
    """
    DMM 爬蟲（使用官方 GraphQL API）

    優點：
    - 官方資料來源，資料最準確
    - 封面無浮水印、高畫質
    - 有完整簡介、導演資訊

    特點：
    - 隨版本出貨的番號前綴對照表（dmm_prefix_table.json，見 spec-134 F1）
      ⚠️ 該檔是出貨產物，build.py / build_macos.py 的 COPY_ITEMS 必須帶上；
         拿掉它冷啟動命中率會從 320/335 掉回 175/335。

    注意：
    - 需要日本 IP（VPN）
    - API 可能隨時變動（非公開 API）
    """

    API_URL = "https://api.video.dmm.co.jp/graphql"

    DETAIL_QUERY = """
        query ContentPageData($id: ID!) {
            ppvContent(id: $id) {
                id
                title
                description
                packageImage { largeUrl }
                makerReleasedAt
                duration
                actresses { name }
                directors { name }
                series { name }
                maker { name }
                makerContentId
            }
        }
    """

    SEARCH_QUERY = """
        query AvSearch($limit: Int!, $sort: ContentSearchPPVSort!, $queryWord: String) {
            legacySearchPPV(limit: $limit, sort: $sort, queryWord: $queryWord) {
                result { contents { id } }
            }
        }
    """

    SEARCH_LIST_QUERY = """
        query AvSearch($limit: Int!, $offset: Int!, $sort: ContentSearchPPVSort!, $queryWord: String, $filter: ContentSearchPPVFilterInput) {
            legacySearchPPV(limit: $limit, offset: $offset, sort: $sort, queryWord: $queryWord, filter: $filter) {
                result {
                    pageInfo { totalCount hasNext }
                    contents {
                        id
                        title
                        packageImage { largeUrl }
                        deliveryStartAt
                        releaseStatus
                        actresses { id name }
                        maker { id name }
                    }
                }
            }
        }
    """

    # 獨立 probe query — 與 DETAIL_QUERY 分離，失敗不影響主流程
    GENRES_PROBE_QUERY = """
        query ProbeGenres($id: ID!) {
            ppvContent(id: $id) {
                genres { name }
                label { name }
            }
        }
    """

    SAMPLE_IMAGES_PROBE_QUERY = """
        query ProbeSampleImages($id: ID!) {
            ppvContent(id: $id) {
                sampleImages { imageUrl }
            }
        }
    """

    # 評分 probe — root field reviewSummary（arg 名 contentId，非 id）
    REVIEW_PROBE_QUERY = """
        query ProbeReview($contentId: ID!) {
            reviewSummary(contentId: $contentId) { average }
        }
    """

    # GraphQL schema error patterns — 不同實作回傳的訊息格式不同
    SCHEMA_ERROR_PATTERNS = ('Unknown field', 'Cannot query field')

    # fetch_details 選填群組片段（經 self. 讀取，實例可覆寫）
    BATCH_GENRES_FRAGMENT = "genres { name }"
    BATCH_SAMPLE_IMAGES_FRAGMENT = "sampleImages { imageUrl }"
    BATCH_REVIEW_FRAGMENT = "{ average }"

    @staticmethod
    def _facts_from_item(item: dict) -> Facts:
        maker_content_id = item.get('makerContentId')
        directors = item.get('directors')
        return Facts(
            maker_content_id=maker_content_id if isinstance(maker_content_id, str) and maker_content_id else None,
            series=_named(item.get('series')),
            label=_named(item.get('label')),
            directors=[n for n in map(_named, directors if isinstance(directors, list) else []) if n is not None],
        )

    @staticmethod
    def _genre_names(raw) -> list[str]:
        return [g['name'] for g in (raw or []) if g.get('name')]

    @staticmethod
    def _sample_urls(raw) -> list[str]:
        return [re.sub(r'(?<!jp)-(\d+)\.jpg$', r'jp-\1.jpg', s['imageUrl']) for s in (raw or []) if s.get('imageUrl')]

    @staticmethod
    def _rating_value(summary) -> Optional[float]:
        if summary is None:
            return None
        average = summary.get('average')
        if average is None:
            return None
        return float(average)

    def _video_from_item(self, content_id: str, item: dict, *, tags: list[str], label: str,
                         sample_images: list[str], rating: Optional[float]) -> Video:
        actresses = [
            Actress(name=_actress_main_name(a['name']))
            for a in item.get('actresses', [])
        ]

        release_date = item.get('makerReleasedAt') or ''
        if release_date and 'T' in release_date:
            release_date = release_date.split('T')[0]

        # 新欄位提取
        directors_list = item.get('directors') or []
        director = directors_list[0]['name'] if directors_list else ''

        raw_duration = item.get('duration')
        duration = raw_duration // 60 if raw_duration is not None else None

        series = (item.get('series') or {}).get('name', '')

        # null 防護：amateur 等內容的 largeUrl/makerReleasedAt 可能為 null，
        # 直接傳 None 給 pydantic str 欄位會 ValidationError（被 except 吞掉→整片失敗）。
        # 統一 or '' 歸一為空串；title 不加防護（內容標識保險絲，為空寧可失敗）。
        cover_url = (item.get('packageImage') or {}).get('largeUrl') or ''
        # amateur 封面兜底：老式無前綴 cid（如 erk116）無 largeUrl，
        # 但 DMM 封面有規律 {cid}jp.jpg（digital/amateur 目錄，1458×1458 方形）。
        # 帶前綴新 cid（hpet/hoip/herk 等）走 digital/video 目錄、largeUrl 有值，不觸發。
        if not cover_url and re.match(r'^[a-z]+\d+$', content_id):
            cover_url = (f"https://awsimgsrc.dmm.co.jp/pics_dig/digital/amateur/"
                         f"{content_id}/{content_id}jp.jpg")

        return Video(
            number=item.get('makerContentId', ''),
            title=item.get('title', ''),
            actresses=actresses,
            date=release_date,
            maker=item.get('maker', {}).get('name', ''),
            cover_url=cover_url,
            tags=tags,
            source=self.source_name,
            detail_url=f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={content_id}/",
            director=director,
            duration=duration,
            label=label,
            series=series,
            sample_images=sample_images,
            summary=br_to_newline(item.get('description') or ''),
            rating=rating,
        )

    def __init__(self, config: Optional[ScraperConfig] = None):
        super().__init__(config)
        self._session = self._new_session()
        self._session.headers.update({
            'User-Agent': self.config.user_agent,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        })

    def probe_plan(self, timeout):
        """測試連線：打查資料實際走的 graphql 端點（帶 session 的代理與 header）。"""
        def send():
            return self._session.post(self.API_URL, json={'query': '{ __typename }'}, timeout=timeout, stream=True)
        return ProbePlan([ProbeTarget('api.video.dmm.co.jp', send)])

    def _get_source_name(self) -> str:
        return "dmm"

    def _probe_genres(self, content_id: str) -> tuple[list[str], str]:
        """
        探測 ppvContent 是否支援 genres/label 欄位。

        三態 cache 控制：
        - _genres_supported is False → 立即回傳空（永久跳過）
        - _genres_supported is True  → 仍查詢（該片可能有 tags）
        - _genres_supported is None  → 首次查詢，依結果更新 cache

        Returns:
            (tags, label) — 探測失敗時回傳 ([], '')
        """
        global _genres_supported

        # 已確認 schema 不支援 → 永久跳過
        if _genres_supported is False:
            return [], ''

        try:
            payload = {
                'query': self.GENRES_PROBE_QUERY,
                'variables': {'id': content_id}
            }
            resp = self._session.post(self.API_URL, json=payload, timeout=5)

            if resp.status_code != 200:
                # HTTP 錯誤 → 暫時性失敗，維持 None
                return [], ''

            resp_json = resp.json()
            errors = resp_json.get('errors', [])

            # 判定 1：schema error（unknown field / validation error）→ 確認不支援
            if any(
                any(pat in (e.get('message', '') or '') for pat in self.SCHEMA_ERROR_PATTERNS)
                for e in errors
            ):
                _genres_supported = False
                logger.info("[DMM] GraphQL schema 不支援 genres，已永久停用 probe")
                return [], ''

            # 判定 2：GraphQL 錯誤但非 schema error → 暫時性，維持 None
            data = resp_json.get('data') or {}
            item = data.get('ppvContent')

            if item is None:
                # content_id 不存在或其他 null，無法判定 → 維持 None
                return [], ''

            # 判定 3：正常回應 → schema 支援（即使此片 tags 為空）
            _genres_supported = True
            tags = self._genre_names(item.get('genres'))
            label = (item.get('label') or {}).get('name', '')
            return tags, label

        except Exception:
            # 網路錯誤、timeout → 暫時性失敗，維持 None（不設 False）
            return [], ''

    def _probe_sample_images(self, content_id: str) -> list[str]:
        """
        探測 ppvContent 是否支援 sampleImages 欄位。

        獨立於 genres/label probe，避免互相干擾。
        三態 cache 控制同 _probe_genres()。
        """
        global _sample_images_supported

        if _sample_images_supported is False:
            return []

        try:
            payload = {
                'query': self.SAMPLE_IMAGES_PROBE_QUERY,
                'variables': {'id': content_id}
            }
            resp = self._session.post(self.API_URL, json=payload, timeout=5)

            if resp.status_code != 200:
                return []

            resp_json = resp.json()
            errors = resp_json.get('errors', [])

            if any(
                any(pat in (e.get('message', '') or '') for pat in self.SCHEMA_ERROR_PATTERNS)
                for e in errors
            ):
                _sample_images_supported = False
                logger.info("[DMM] GraphQL schema 不支援 sampleImages，已永久停用 probe")
                return []

            data = resp_json.get('data') or {}
            item = data.get('ppvContent')

            if item is None:
                return []

            _sample_images_supported = True
            return self._sample_urls(item.get('sampleImages'))

        except Exception:
            return []

    def _probe_review(self, content_id: str) -> Optional[float]:
        """
        探測 root field reviewSummary 是否被 schema 支援，並取回評分。

        三態 cache 控制同 _probe_genres()，但注意一處差異：
        reviewSummary 為 root field，主 query 已成功代表 content 存在，
        故 reviewSummary is None 代表「此片無評分」→ 判定 True + 回傳 None
        （非「無法判定」）。

        Returns:
            average（0–5）；此片無評分或探測失敗時回傳 None。
        """
        global _review_supported

        # 已確認 schema 不支援 → 永久跳過（不再發 POST）
        if _review_supported is False:
            return None

        try:
            payload = {
                'query': self.REVIEW_PROBE_QUERY,
                'variables': {'contentId': content_id}
            }
            resp = self._session.post(self.API_URL, json=payload, timeout=5)

            if resp.status_code != 200:
                # HTTP 錯誤 → 暫時性失敗，維持 None（不設 False）
                return None

            resp_json = resp.json()
            errors = resp_json.get('errors', [])

            # 判定 1：schema error → 確認不支援，永久停用
            if any(
                any(pat in (e.get('message', '') or '') for pat in self.SCHEMA_ERROR_PATTERNS)
                for e in errors
            ):
                _review_supported = False
                logger.info("[DMM] GraphQL schema 不支援 reviewSummary，已永久停用 probe")
                return None

            # 判定 2：正常回應 → schema 支援
            data = resp_json.get('data') or {}
            summary = data.get('reviewSummary')

            # content 一定存在（主 query 已成功），summary is None 代表此片無評分
            _review_supported = True

            return self._rating_value(summary)

        except Exception:
            # 網路錯誤、timeout → 暫時性失敗，維持 None（不設 False）
            return None

    def _fetch_tags_from_html(self, content_id: str) -> list[str]:
        """
        從 DMM 商品頁 HTML 抓取 genres（ジャンル）。
        使用同一 session（代理由 proxy policy 決定），傳 age_check_done=1 cookie 繞過年齡驗證。

        兩種解析策略：
        1. JSON-LD VideoObject.genre（較快）
        2. XPath ジャンル 欄（備援）

        Returns:
            tags list（失敗時回傳 []，不 raise）
        """
        url = f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={content_id}/"
        try:
            resp = self._session.get(
                url,
                timeout=self.config.timeout,
                cookies={"age_check_done": "1"}
            )
            if resp.status_code != 200:
                return []

            from lxml import etree
            import json as _json

            html = etree.fromstring(resp.content, etree.HTMLParser())

            # 方法 1: JSON-LD VideoObject.genre
            for script in html.xpath('//script[@type="application/ld+json"]/text()'):
                try:
                    ld = _json.loads(script)
                    if isinstance(ld, dict) and ld.get('@type') == 'VideoObject':
                        genre = ld.get('genre')
                        if genre and isinstance(genre, list):
                            return [g for g in genre if isinstance(g, str)]
                except _json.JSONDecodeError:
                    continue

            # 方法 2: XPath ジャンル 表格欄
            tags = html.xpath(
                '//th[contains(.//text(),"ジャンル")]/following-sibling::td//a/text()'
            )
            return [t.strip() for t in tags if t.strip()]

        except Exception:
            return []

    # ========== 前綴映射 ==========

    def _prefix_map(self) -> dict:
        """讀出貨前綴表（只讀、不寫）。"""
        global _shipped_table_cache

        # 出貨表：process 內讀一次；缺席／壞 JSON／缺 makers → 空表（D1）
        if _shipped_table_cache is None:
            try:
                if not SHIPPED_TABLE_FILE.exists():
                    logger.warning(
                        "dmm_prefix_table.json 不存在，視為空表繼續"
                    )
                    _shipped_table_cache = {}
                else:
                    raw = json.loads(
                        SHIPPED_TABLE_FILE.read_text(encoding="utf-8")
                    )
                    if "makers" not in raw:
                        logger.warning(
                            "dmm_prefix_table.json 缺少 makers 鍵，視為空表繼續"
                        )
                        _shipped_table_cache = {}
                    else:
                        # 撞名 ValueError 不得在此吞掉（D2）
                        _shipped_table_cache = _flatten_shipped_table(raw)
            except (json.JSONDecodeError, OSError, AttributeError, TypeError) as e:
                # AttributeError/TypeError：JSON 語法合法但形狀不對（makers 是
                # null/list、片商底下不是 dict、entry 不是 mapping…）。這些同樣屬
                # D1「出貨表是加分項不是必要條件」的範圍——出貨表壞掉只該讓它失效，
                # 不該讓整支 DMM 來源在每次搜尋時噴例外（search() 步驟 1 沒有接例外）。
                # ⚠️ 不含 ValueError：撞名必須逃出去（D2），且 JSONDecodeError 是
                # ValueError 的子類、已單獨列在前面，順序不可調換。
                logger.warning(
                    "dmm_prefix_table.json 讀取失敗，視為空表繼續：%s", e
                )
                _shipped_table_cache = {}

        shipped = _shipped_table_cache

        # 只取 dmm_prefix 字串（sample 不得外洩）
        # 非字串值一律丟棄（不是改成 ""）——丟掉之後 .get(prefix, "") 自然
        # 退回「預設規則」。出貨表那半另有 test_hit_rate 守著。
        merged = {
            p: e["dmm_prefix"]
            for p, e in shipped.items()
            if isinstance(e.get("dmm_prefix"), str)
        }
        return merged

    # ========== content_id 轉換 ==========

    def _parse_number(self, number: str) -> tuple[str, str]:
        """
        解析番號，返回 (前綴, 數字)

        Examples:
            SONE-205 → ("sone", "205")
            STARS-804 → ("stars", "804")
        """
        number = number.upper().strip()
        match = re.match(r'^([A-Z]+)-?(\d+)$', number)
        if match:
            return match.group(1).lower(), match.group(2)
        return "", ""

    def _convert_with_hints(self, number: str, zfill: bool = True) -> str:
        """
        用前綴映射轉換番號

        Examples:
            SONE-205 + hints={} → sone00205
            STARS-804 + hints={"stars": "1"} → 1stars00804
            MIDD-357 + zfill=False → midd357
        """
        prefix, num = self._parse_number(number)
        if not prefix or not num:
            return ""

        # 數字補零到 5 位（zfill=False 時保留原樣，供步驟 1 的第二試）
        num_padded = num.zfill(5) if zfill else num

        # 查前綴映射
        hints = self._prefix_map()
        dmm_prefix = hints.get(prefix, "")

        return f"{dmm_prefix}{prefix}{num_padded}"

    def _number_matches(self, video_number: str, input_number: str) -> bool:
        """比對 Video.number（makerContentId）與輸入番號是否為同一片。

        兩邊都丟進 _parse_number()，比較 (prefix, num.lstrip("0") or "0")。
        任一側解析不出來即視同不符。
        """
        vp, vn = self._parse_number(video_number)
        ip, in_ = self._parse_number(input_number)
        if not vp or not vn or not ip or not in_:
            return False
        return (vp, vn.lstrip("0") or "0") == (ip, in_.lstrip("0") or "0")

    def _number_conflicts(self, video_number: str, input_number: str) -> bool:
        """**不對稱**版本：只有「兩邊都解析得出來、而且不同」才算衝突。

        與 `_number_matches` 的差別就在解析不出來的那一半：
        `_number_matches` 回 False（＝不採用），這支回 False（＝不拒絕）。

        Why 要兩支：DMM 的 `makerContentId` 常常是分片番號（`MCSR-042-01`）
        或異形（`OLM-343M`），解析不出來是常態、不是異常。步驟 1 若用嚴格版，
        那批全部會被誤擋；若完全不驗，`OTHER-999` 這種明顯是別部片的也會被
        寫進 NFO（`core/enricher.py` 那一層不比對番號）。不對稱版兩邊都要。
        """
        vp, vn = self._parse_number(video_number)
        ip, in_ = self._parse_number(input_number)
        if not vp or not vn or not ip or not in_:
            return False  # 解析不出來 → 不拒絕（這就是「不對稱」）
        return (vp, vn.lstrip("0") or "0") != (ip, in_.lstrip("0") or "0")

    def _content_id_to_number(self, content_id: str) -> str:
        """
        從 content_id 推導標準番號格式。

        DMM content_id 固定 5 位數字零補位（zfill(5)）。
        反向推導時 strip leading zeros 但保留至少 3 位數字。

        Examples:
            sone00205   → SONE-205
            1stars00804 → STARS-804
            ssni00001   → SSNI-001
            ofje00709   → OFJE-709
            abp01234    → ABP-1234
        """
        m = re.match(r'^(\d*)([a-z]+)(\d+)$', content_id.lower())
        if m:
            alpha = m.group(2).upper()
            num = m.group(3)
            # Strip leading zeros but keep at least 3 digits
            stripped = num.lstrip('0') or '0'
            if len(stripped) < 3 and len(num) >= 3:
                stripped = num[-3:]
            return f"{alpha}-{stripped}"
        return content_id

    @staticmethod
    def _search_query_word(prefix: str, num: str) -> str:
        return f"{prefix.upper()} {num}"

    @staticmethod
    def _pick_content_id(contents: list, prefix: str) -> Optional[str]:
        # 找系列段精確匹配番號前綴的結果（防誤學：搜 ERK-116 不應命中 gerk116，
        # 搜 ID-xxx 不應命中 midv 系）。結構 {dmm_prefix}{series}{num}，series 段
        # 必須 == prefix；找不到精確匹配 → 返回 None（不盲取第一個，避免誤刮）。
        for content in contents:
            if not isinstance(content, dict):
                continue
            cid = content.get('id')
            if not isinstance(cid, str):
                continue
            m = re.match(
                r'^((?:h_\d+)|(?:\d+))?([a-z]+)(\d+)$',
                cid.lower()
            )
            if m and m.group(2) == prefix:
                return cid
        return None

    def _search_content_id(self, number: str) -> Optional[str]:
        """
        用搜索 API 查找正確的 content_id（MDCX 方法）
        """
        prefix, num = self._parse_number(number)

        if not prefix:
            return None

        query_word = self._search_query_word(prefix, num)

        try:
            payload = {
                'query': self.SEARCH_QUERY,
                'variables': {
                    'limit': 5,
                    'sort': 'RELEASE_DATE',
                    'queryWord': query_word
                }
            }
            resp = self._session.post(self.API_URL, json=payload, timeout=10)

            if resp.status_code != 200:
                raise SourceBlocked(f"DMM: HTTP {resp.status_code}")

            data = resp.json()
            if not data.get('data') or not data['data'].get('legacySearchPPV'):
                return None

            contents = data['data']['legacySearchPPV']['result']['contents']
            if not contents:
                return None

            return self._pick_content_id(contents, prefix)

        except (SourceBlocked, SourceUnreachable):
            raise
        except requests.exceptions.JSONDecodeError:
            return None  # 200 但 body 非 JSON：查無，不是連不到
        except requests.RequestException as e:
            raise SourceUnreachable(f"DMM: {type(e).__name__}") from e
        except Exception:
            return None

    def _fetch_by_id(self, content_id: str) -> Optional[Video]:
        """用 content_id 取得影片詳細資訊"""
        if not content_id:
            return None

        try:
            payload = {
                'query': self.DETAIL_QUERY,
                'variables': {'id': content_id}
            }

            response = self._session.post(
                self.API_URL,
                json=payload,
                timeout=self.config.timeout
            )

            if response.status_code != 200:
                raise SourceBlocked(f"DMM: HTTP {response.status_code}")

            data = response.json()

            if not data.get('data') or not data['data'].get('ppvContent'):
                return None

            item = data['data']['ppvContent']

            # T5a: GraphQL probe → T5b: HTML fallback
            tags, label = self._probe_genres(content_id)
            if not tags:
                tags = self._fetch_tags_from_html(content_id)

            sample_images = self._probe_sample_images(content_id)

            rating = self._probe_review(content_id)

            return self._video_from_item(
                content_id,
                item,
                tags=tags,
                label=label,
                sample_images=sample_images,
                rating=rating,
            )

        except (SourceBlocked, SourceUnreachable):
            raise
        except requests.exceptions.JSONDecodeError:
            return None  # 200 但 body 非 JSON：查無，不是連不到
        except requests.RequestException as e:
            raise SourceUnreachable(f"DMM: {type(e).__name__} (detail)") from e
        except Exception:
            return None

    # ========== 主要搜尋方法 ==========

    def search(self, number: str) -> Optional[Video]:
        """
        搜尋影片資訊

        流程：
        1. 用前綴映射轉換 → 嘗試查詢（快）
        2. 搜索 API 發現 → 嘗試查詢（慢）
        3. 使用者直接提供完整 cid 兜底
        4. 都失敗 → 返回 None

        Args:
            number: 番號（如 SONE-205）

        Returns:
            Video 物件，找不到返回 None
        """
        # 正規化番號（保留原始輸入，供第 3 步 cid 直拉兜底使用）
        raw_input = number.strip()
        number = self.normalize_number(number)
        number_upper = number.upper()

        # 不支援 FC2
        if 'FC2' in number_upper:
            return None

        found, prefetched = dmm_prefetched.lookup(number_upper)
        if found:
            if isinstance(prefetched, type) and issubclass(prefetched, (SourceBlocked, SourceUnreachable)):
                raise prefetched("DMM: batch lookup failed")
            return prefetched

        site_gate.wait_turn(self.source_name, self.config.delay)
        # 1. 用前綴映射轉換（快）
        converted_cid = self._convert_with_hints(number)
        if converted_cid:
            result = self._fetch_by_id(converted_cid)
            if result and not self._number_conflicts(result.number, number):
                # 不對稱守衛（2026-08-29 branch review P3）：只擋「解析得出來且不符」，
                # 解析不出來照舊接受。CD-134-11 的 320 命中是**離線算式**、不經過
                # 這條路，所以不受影響；實測 24 筆真連線裡 0 筆會被這條擋掉。
                site_gate.mark_done(self.source_name)
                return result

            # 第一試失敗才試不補零第二試；兩式相同就不重複發請求
            unpadded_cid = self._convert_with_hints(number, zfill=False)
            if unpadded_cid and unpadded_cid != converted_cid:
                second_result = self._fetch_by_id(unpadded_cid)
                if second_result and self._number_matches(second_result.number, number):
                    site_gate.mark_done(self.source_name)
                    return second_result
                # 驗證失敗或未命中 → 不回傳、不加 log，靜靜落到步驟 2

        # 2. 搜索 API 發現（慢）
        discovered_cid = self._search_content_id(number)
        if discovered_cid:
            result = self._fetch_by_id(discovered_cid)
            if result and self._number_matches(result.number, number):
                site_gate.mark_done(self.source_name)
                return result
            # 驗證失敗仍屬 discovered_cid 有值分支，不會落到 elif，F5 不會被誤觸
        elif self._parse_number(number)[0]:
            # 只在「番號可解析 ⇒ _search_content_id 真的發了 API」時留痕。
            # 輸入是完整 cid（h_113id00057）時它在發請求前就 return None，
            # 此時印「可能是地區限制」是假話——那條路接著會被步驟 3 救回來。
            #
            # legacySearchPPV 在非日本 IP 下回 HTTP 200 + 空陣列 + 無 errors，
            # 「DMM 沒收這片」與「被地區封鎖」在 log 裡長得一模一樣 → 只留痕，不宣稱能分辨。
            logger.debug(
                "[DMM] 搜尋 API 查無結果，番號=%s（可能是 DMM 未收錄，也可能是地區限制——見 spec-134 F5）",
                number_upper,
            )

        # 3. 使用者直接提供完整 cid 兜底（如 h_113id00057）
        #    - 觸發條件：輸入無法解析為標準番號（非 ABC-123 格式）
        #    - GraphQL 對 cid 大小寫敏感且僅認小寫 → 統一轉小寫
        prefix, _ = self._parse_number(raw_input)
        if not prefix:
            result = self._fetch_by_id(raw_input.lower())
            if result:
                site_gate.mark_done(self.source_name)
                return result

        # 4. 完全失敗
        return None

    def _batch_round(self, cids: dict[str, str], strict: bool) -> dict[str, Video]:
        if not cids:
            return {}
        site_gate.wait_turn(self.source_name, self.config.delay)
        try:
            details = self.fetch_details(list(dict.fromkeys(cids.values())))
        finally:
            site_gate.mark_done(self.source_name)
        hits: dict[str, Video] = {}
        for key, cid in cids.items():
            entry = details.get(cid)
            video = entry[1] if entry is not None else None
            if video is None:
                continue
            ok = self._number_matches(video.number, key) if strict else not self._number_conflicts(video.number, key)
            if ok:
                hits[key] = video
        return hits

    def _search_content_ids(self, keys: list[str]) -> dict[str, Optional[str]]:
        if not keys:
            return {}
        parts = []
        valid_entries: list[tuple[str, str, str]] = []
        for i, key in enumerate(keys):
            prefix, num = self._parse_number(key)
            if not prefix or not num:
                continue
            alias = f"a{i}"
            query_word = json.dumps(self._search_query_word(prefix, num))
            parts.append(
                f"{alias}: legacySearchPPV(limit: 5, sort: RELEASE_DATE, queryWord: {query_word}) "
                f"{{ result {{ contents {{ id }} }} }}"
            )
            valid_entries.append((alias, key, prefix))
        if not parts:
            return {}
        site_gate.wait_turn(self.source_name, self.config.delay)
        try:
            data = self._graphql({'query': f"query BatchSearch {{ {' '.join(parts)} }}"}).get('data')
        finally:
            site_gate.mark_done(self.source_name)
        if not isinstance(data, dict):
            raise SourceUnreachable("DMM: unexpected batch search response shape")
        out: dict[str, Optional[str]] = {}
        for alias, key, prefix in valid_entries:
            search = data.get(alias)
            result = search.get('result') if isinstance(search, dict) else None
            contents = result.get('contents') if isinstance(result, dict) else None
            if isinstance(contents, list):
                out[key] = self._pick_content_id(contents, prefix)
        return out

    def search_many(self, numbers: Iterable[str]) -> dict[str, object]:
        keys: list[str] = []
        seen: set[str] = set()
        for raw in numbers:
            key = self.normalize_number(raw.strip()).upper()
            if 'FC2' in key or not self._parse_number(key)[0] or key in seen:
                continue
            seen.add(key)
            keys.append(key)

        results: dict[str, object] = {}
        unregistered: set[str] = set()
        for start in range(0, len(keys), _MAX_DETAILS):
            chunk = keys[start:start + _MAX_DETAILS]
            try:
                padded: dict[str, str] = {}
                for key in chunk:
                    cid = self._convert_with_hints(key)
                    if cid:
                        padded[key] = cid
                if padded:
                    hits = self._batch_round(padded, strict=False)
                    results.update(hits)

                unpadded: dict[str, str] = {}
                for key in chunk:
                    if key in results:
                        continue
                    cid = self._convert_with_hints(key, zfill=False)
                    if cid and cid != padded.get(key):
                        unpadded[key] = cid
                if unpadded:
                    results.update(self._batch_round(unpadded, strict=True))

                missing = [key for key in chunk if key not in results]
                if not missing:
                    continue
                searched = self._search_content_ids(missing)
                discovered: dict[str, str] = {}
                for key in missing:
                    if key not in searched:
                        unregistered.add(key)
                        continue
                    cid = searched[key]
                    if cid is None:
                        results[key] = None
                    else:
                        discovered[key] = cid

                if discovered:
                    hits = self._batch_round(discovered, strict=True)
                    results.update(hits)
                    for key in discovered:
                        if key not in results:
                            results[key] = None
            except (SourceBlocked, SourceUnreachable) as exc:
                for key in keys[start:]:
                    if key not in results and key not in unregistered:
                        results[key] = type(exc)
                break
            except Exception as exc:
                logger.warning("[DMM] search_many 失敗: %s", exc)
                break
        return results

    def _graphql(self, payload: dict) -> dict:
        """POST 一次 GraphQL 並解析 body；失敗必須長得像失敗（BE-PY-03），不吞例外。

        403／429／503 → SourceBlocked；其他非 200、requests 例外、200 但非 JSON／非物件／帶非空 errors
        → SourceUnreachable。回傳解析後的 body（dict），結構細節由呼叫端判斷。
        """
        try:
            resp = self._session.post(self.API_URL, json=payload, timeout=self.config.timeout)
        except requests.RequestException as e:
            raise SourceUnreachable(f"DMM: {type(e).__name__}") from e
        if resp.status_code != 200:
            raise _http_error(resp.status_code)
        try:
            body = resp.json()
        except ValueError as e:  # requests.exceptions.JSONDecodeError 亦為其子類
            raise SourceUnreachable("DMM: non-JSON response") from e
        if not isinstance(body, dict):
            raise SourceUnreachable("DMM: unexpected response body")
        if body.get('errors'):
            raise SourceUnreachable("DMM: GraphQL errors")
        return body

    def list_contents(self, query_word: Optional[str] = None, filter: Optional[dict] = None, *,
                      limit: int, offset: int) -> ListResult:
        """
        列表查詢（關鍵字或 filter），回傳 ListResult(rows, total, has_next)。

        rows 是站方原始 dict（轉成卡片是 provider 的事）；total／has_next 取自 pageInfo。
        offset 超過站方上限（10000）時不發請求，直接回「已到底」；limit 夾在 100 以內。
        variables 只放有值的鍵，sort 固定 RELEASE_DATE；filter 原樣傳入。
        失敗一律拋例外（見 _graphql），contents 為空陣列才是「確定沒有」。
        """
        if offset > _MAX_OFFSET:
            return ListResult([], None, False)
        variables = {'limit': min(limit, _MAX_LIMIT), 'offset': offset, 'sort': 'RELEASE_DATE'}
        if query_word is not None:
            variables['queryWord'] = query_word
        if filter is not None:
            variables['filter'] = filter
        body = self._graphql({'query': self.SEARCH_LIST_QUERY, 'variables': variables})

        data = body.get('data')
        search = data.get('legacySearchPPV') if isinstance(data, dict) else None
        result = search.get('result') if isinstance(search, dict) else None
        contents = result.get('contents') if isinstance(result, dict) else None
        if not isinstance(contents, list):
            raise SourceUnreachable("DMM: unexpected list response shape")
        page_info = result.get('pageInfo')
        if not isinstance(page_info, dict):
            page_info = {}
        total = page_info.get('totalCount')
        return ListResult(
            [row for row in contents if isinstance(row, dict)],
            total if isinstance(total, int) else None,
            bool(page_info.get('hasNext')),
        )

    def fetch_facts(self, content_ids) -> dict[str, Facts]:
        """
        一個 alias 批次請求取回多部作品的官方番號與系列／label／導演。

        空輸入不發請求；超過 100 個 id 拋 ValueError（不靜默分批、不截斷）。
        缺或 null 的 alias 不入回傳 dict。id 以 json.dumps 轉義後嵌入 query 字串。
        """
        ids = list(content_ids)
        if not ids:
            return {}
        if len(ids) > _MAX_FACTS:
            raise ValueError(f"fetch_facts: at most {_MAX_FACTS} ids per request, got {len(ids)}")
        fields = "makerContentId series { id name } label { id name } directors { id name }"
        aliases = " ".join(
            f"a{i}: ppvContent(id: {json.dumps(cid)}) {{ {fields} }}" for i, cid in enumerate(ids)
        )
        data = self._graphql({'query': f"query {{ {aliases} }}"}).get('data')
        if not isinstance(data, dict):
            raise SourceUnreachable("DMM: unexpected facts response shape")

        facts: dict[str, Facts] = {}
        for i, cid in enumerate(ids):
            item = data.get(f"a{i}")
            if not isinstance(item, dict):
                continue
            facts[cid] = self._facts_from_item(item)
        return facts

    def _build_batch_query(self, chunk: list[str], drop: frozenset[str]) -> str:
        fields = [_BATCH_CORE_FIELDS]
        if 'genres' not in drop:
            fields.append(self.BATCH_GENRES_FRAGMENT)
        if 'sample_images' not in drop:
            fields.append(self.BATCH_SAMPLE_IMAGES_FRAGMENT)
        item_fields = " ".join(fields)
        include_review = 'review' not in drop
        parts = []
        for i, cid in enumerate(chunk):
            cid_json = json.dumps(cid)
            parts.append(f"a{i}: ppvContent(id: {cid_json}) {{ {item_fields} }}")
            if include_review:
                parts.append(f"r{i}: reviewSummary(contentId: {cid_json}) {self.BATCH_REVIEW_FRAGMENT}")
        return f"query BatchDetails {{ {' '.join(parts)} }}"

    def _post_batch_chunk(self, chunk: list[str]) -> tuple[dict, frozenset[str]]:
        drop: frozenset[str] = frozenset()
        for attempt in range(2):
            payload = {'query': self._build_batch_query(chunk, drop)}
            try:
                resp = self._session.post(self.API_URL, json=payload, timeout=self.config.timeout)
            except requests.RequestException as e:
                raise SourceUnreachable(f"DMM: {type(e).__name__}") from e
            if resp.status_code == 422 and attempt == 0:
                drop = _batch_groups_to_drop(resp)
                logger.warning(
                    "[DMM] BatchDetails HTTP 422，拿掉群組=%s 後重送一次",
                    sorted(drop),
                )
                continue
            if resp.status_code != 200:
                raise _http_error(resp.status_code)
            try:
                body = resp.json()
            except ValueError as e:
                raise SourceUnreachable("DMM: non-JSON response") from e
            if not isinstance(body, dict):
                raise SourceUnreachable("DMM: unexpected response body")
            data = body.get('data')
            if not isinstance(data, dict):
                raise SourceUnreachable("DMM: unexpected details response shape")
            if body.get('errors'):
                item_count = sum(1 for i in range(len(chunk)) if isinstance(data.get(f"a{i}"), dict))
                if item_count == 0:
                    raise SourceUnreachable("DMM: GraphQL errors")
                logger.warning(
                    "[DMM] BatchDetails 回應含部分 errors，保留已取得的 %d/%d 部",
                    item_count, len(chunk),
                )
            return data, drop
        raise SourceUnreachable("DMM: HTTP 422")

    def _parse_batch_chunk(self, chunk: list[str], data: dict, drop: frozenset[str]) -> dict[str, tuple[Facts, Optional[Video]]]:
        out: dict[str, tuple[Facts, Optional[Video]]] = {}
        for i, cid in enumerate(chunk):
            item = data.get(f"a{i}")
            if not isinstance(item, dict):
                continue
            facts = self._facts_from_item(item)
            try:
                tags = [] if 'genres' in drop else self._genre_names(item.get('genres'))
                label = (item.get('label') or {}).get('name', '')
                sample_images = [] if 'sample_images' in drop else self._sample_urls(item.get('sampleImages'))
                rating = None if 'review' in drop else self._rating_value(data.get(f"r{i}"))
                video = self._video_from_item(
                    cid,
                    item,
                    tags=tags,
                    label=label,
                    sample_images=sample_images,
                    rating=rating,
                )
            except Exception as e:
                logger.warning("[DMM] BatchDetails 單部解析失敗 cid=%s: %s", cid, e)
                video = None
            out[cid] = (facts, video)
        return out

    def fetch_details(self, content_ids) -> dict[str, tuple[Facts, Optional[Video]]]:
        """以 alias 批次請求取回多部作品的 Facts 與完整 Video。

        輸入保序去重；空輸入不發請求回 {}；超過 _MAX_DETAILS 時逐批依序送。
        任一批失敗直接往外丟 SourceBlocked / SourceUnreachable。
        """
        ids = list(dict.fromkeys(content_ids))
        if not ids:
            return {}
        results: dict[str, tuple[Facts, Optional[Video]]] = {}
        for start in range(0, len(ids), _MAX_DETAILS):
            chunk = ids[start:start + _MAX_DETAILS]
            data, drop = self._post_batch_chunk(chunk)
            results.update(self._parse_batch_chunk(chunk, data, drop))
        return results

    def search_by_keyword(self, keyword: str, limit: int = 20, offset: int = 0) -> list[Video]:
        """關鍵字搜尋（女優名、片商名等日文關鍵字）"""
        try:
            payload = {
                'query': self.SEARCH_LIST_QUERY,
                'variables': {
                    'limit': limit,
                    'offset': offset,
                    'sort': 'RELEASE_DATE',
                    'queryWord': keyword,
                }
            }
            response = self._session.post(
                self.API_URL,
                json=payload,
                timeout=self.config.timeout,
            )

            if response.status_code != 200:
                return []

            data = response.json()
            if not data.get('data') or not data['data'].get('legacySearchPPV'):
                return []

            contents = data['data']['legacySearchPPV']['result']['contents']
            if not contents:
                return []

            results = []
            for item in contents:
                content_id = item.get('id', '')
                if not content_id:
                    continue

                # Enrichment: 逐筆 _fetch_by_id 取得完整 Video
                try:
                    video = self._fetch_by_id(content_id)
                except Exception:
                    video = None
                if video is None:
                    # Fallback: 從搜尋結果建構 shallow Video
                    actresses = [
                        Actress(name=_actress_main_name(a['name']))
                        for a in (item.get('actresses') or [])
                        if a.get('name')
                    ]
                    video = Video(
                        number=self._content_id_to_number(content_id),
                        title=item.get('title', ''),
                        actresses=actresses,
                        maker=(item.get('maker') or {}).get('name', ''),
                        cover_url=(item.get('packageImage') or {}).get('largeUrl', ''),
                        source=self.source_name,
                        detail_url=f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={content_id}/",
                    )
                results.append(video)
                rate_limit(self.config.delay)

            return results

        except Exception:
            return []
