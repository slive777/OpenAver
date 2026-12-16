"""
Japanese Wikipedia (ja.wikipedia.org) 女優 scraper

Phase 42b T2 — C1 secondary text source + C3 photo (raw URL only, no download)

Public API:
    scrape_wiki_ja(name)          → live fetch + parse
    _parse_wiki_ja_html(html, name) → pure HTML parse, used by tests
    _commons_thumb_to_raw(thumb_url) → pure string transformation, no HTTP
"""

import re
import urllib.parse
from typing import Optional, Dict

import requests
from bs4 import BeautifulSoup

from core.logger import get_logger
from core.proxy_policy import proxy_kwargs
from core.scrapers.actress.fetch_outcome import note as note_outcome

logger = get_logger(__name__)

HEADERS = {
    "User-Agent": "OpenAver-research/1.0 (https://github.com/; research)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en;q=0.8",
}

_THUMB_RE = re.compile(
    r"(https?:)?//(?:upload|thumb)\.wikimedia\.org/wikipedia/commons/thumb/([^/]+/[^/]+/[^/]+)/\d+px-.*"
)


def _commons_thumb_to_raw(thumb_url: str) -> str:
    """
    Pure string transformation: Commons thumbnail URL → original full-res URL.

    Thumb pattern:
        //upload.wikimedia.org/wikipedia/commons/thumb/{h}/{hh}/{file}/{N}px-{file}
    Original:
        https://upload.wikimedia.org/wikipedia/commons/{h}/{hh}/{file}

    No HTTP calls made.
    """
    m = _THUMB_RE.match(thumb_url)
    if not m:
        return thumb_url
    path = m.group(2)          # e.g. "8/85/Fresh_Fes_2024_shooting_Tsumugi_Akari.jpg"
    return f"https://upload.wikimedia.org/wikipedia/commons/{path}"


def _flatten(value_text: str) -> str:
    """Join all text with simple space, strip | separators from get_text."""
    return re.sub(r"\s*\|\s*", " ", value_text).strip()


_FOOTNOTE_RE = re.compile(r"\[\s*(?:注\s*)?\d+\s*\]")


def _cell_text(td) -> str:
    """infobox 欄位值文字，註腳標記（[2]、[注 3]）一律剔除。

    所有文字欄位共用此處：先刪 <sup class="reference"> 節點，
    再以正則收掉殘留的純文字標記，最後收斂空白。
    """
    for sup in td.select("sup.reference"):
        sup.decompose()
    text = _flatten(td.get_text(" | ", strip=True))
    return re.sub(r"\s{2,}", " ", _FOOTNOTE_RE.sub("", text)).strip()


_ALIAS_BRACKET_RE = re.compile(r"\[[^\]]*\]")


def _split_alias_text(value: str) -> list:
    """別名欄文字 → 一元素一個名字的 list。

    先剝掉所有 [ … ] 括號段（[2]、[注 3]、[ 要出典 ]），再以 、，, 切分。
    不清洗 (中華圏名) 括號說明 — Phase 43 alias pipeline 責任。
    """
    value = _ALIAS_BRACKET_RE.sub("", value)
    return [s.strip() for s in re.split(r"[\u3001\uFF0C,]", value) if s.strip()]


def _alias_cell_names(td) -> list:
    """別名格 → 名字 list。

    別名格以 <br> 分行、尾巴可能帶 <sup>（含「要出典」）：
    先移除所有 sup，再把 <br> 換成「、」，重算文字後交 _split_alias_text。
    """
    for sup in td.select("sup"):
        sup.decompose()
    for br in td.find_all("br"):
        br.replace_with("、")
    return _split_alias_text(_flatten(td.get_text(" | ", strip=True)))


def _is_av_page(soup) -> bool:
    """頁面文字含「AV女優」或「アダルトビデオ」才算 AV 女優頁（同名他業者頁 → 查無）。"""
    text = soup.get_text()
    for note in soup.select(".hatnote"):  # 頁首「同名のAV女優については…」不算（不改 soup）
        text = text.replace(note.get_text(), "")
    return "AV女優" in text or "アダルトビデオ" in text


def _parse_wiki_ja_html(html: str, name: str) -> Optional[Dict]:
    """
    Parse Wikipedia JP HTML and extract infobox fields.

    Pure function — no IO, no HTTP.  Used directly by unit tests.

    Returns None if no usable infobox is found.
    """
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception as exc:
        logger.warning(f"[wiki_ja] BeautifulSoup parse error for {name}: {exc}")
        return None

    infobox = soup.find("table", class_=re.compile(r"infobox"))
    if not infobox or not _is_av_page(soup):
        logger.debug(f"[wiki_ja] no infobox / not AV page for {name}")
        return None

    result: Dict = {
        "name_ja": name,
        "nickname": "",
        "other_names": [],
        "birth": "",
        "hometown": "",
        "height": "",
        "bust": "",
        "waist": "",
        "hip": "",
        "cup": "",
        "blood": "",
        "exclusive_makers": "",
        "debut_year": "",
        "photo_url": "",
        "photo_license": "Commons",
    }

    # --- Walk infobox rows ---
    for tr in infobox.find_all("tr"):
        th = tr.find("th")
        td = tr.find("td")
        if not th or not td:
            continue
        label = th.get_text(" ", strip=True)
        value = _cell_text(td)

        if "愛称" in label:
            result["nickname"] = value

        elif "別名" in label:
            result["other_names"] = _alias_cell_names(td)

        elif "生年月日" in label or "誕生" in label:
            m = re.search(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日", value)
            if m:
                y, mo, d = m.groups()
                result["birth"] = f"{y}-{int(mo):02d}-{int(d):02d}"

        elif "出身" in label or "出生" in label:
            # Strip leading "日本 ・"
            v = re.sub(r"^日本\s*[・·]\s*", "", value).strip()
            result["hometown"] = v

        elif "血液" in label:
            m = re.search(r"(AB型|A型|B型|O型)", value)
            if m:
                result["blood"] = m.group(1)

        elif "身長" in label:
            # Handle both "身長 / 体重" combined row AND standalone "身長" row.
            # Prefer metric (cm); imperial (ft/in) is skipped by the cm regex check.
            if re.search(r"\d+(?:\.\d+)?\s*cm", value):
                m = re.search(r"(\d+)(?:\.\d+)?\s*cm", value)
                if m:
                    result["height"] = f"{m.group(1)}cm"

        elif "スリーサイズ" in label:
            # ⚠️ INCH TRAP: infobox has cm row AND in row.
            # Filter to prefer the cm row; if bust already set (cm row was first), skip.
            if "cm" in value and not result["bust"]:
                m = re.search(
                    r"(\d+)(?:\.\d+)?\s*[-‐−–]\s*(\d+)(?:\.\d+)?\s*[-‐−–]\s*(\d+)(?:\.\d+)?\s*cm", value
                )
                if m:
                    result["bust"] = f"{m.group(1)}cm"
                    result["waist"] = f"{m.group(2)}cm"
                    result["hip"] = f"{m.group(3)}cm"

        elif "ブラサイズ" in label or "カップ" in label:
            m = re.search(r"([A-Z])", value)
            if m:
                result["cup"] = m.group(1)

        elif "専属契約" in label:
            result["exclusive_makers"] = value

        elif "出演期間" in label or "活動期間" in label:
            if not result["debut_year"]:
                m = re.search(r"(\d{4})年", value)
                if m:
                    result["debut_year"] = m.group(1)

    # --- Photo: first img with width >= 100 AND non-empty alt ---
    # C3: string-only URL transform, no HTTP.
    # alt guard (Finding B): 簽名圖 alt='' 會被濾掉，避免 Wiki 重排後誤抓
    for img in infobox.find_all("img"):
        try:
            w = int(img.get("width", "0") or "0")
        except (ValueError, TypeError):
            w = 0
        alt = (img.get("alt") or "").strip()
        if w >= 100 and alt:
            src = img.get("src", "")
            if not src:
                continue
            if src.startswith("//"):
                src = "https:" + src
            raw_url = _commons_thumb_to_raw(src)
            result["photo_url"] = raw_url
            break

    # Return None if we couldn't parse anything meaningful.
    # Shell results (name_ja only, maybe photo) are not good enough —
    # they would suppress richer fallback sources in the orchestrator cascade.
    meaningful_fields = ("birth", "height", "bust", "waist", "hip", "cup",
                         "blood", "hometown", "nickname", "exclusive_makers",
                         "debut_year", "other_names")
    if not any(result.get(k) for k in meaningful_fields):
        logger.debug(f"[wiki_ja] infobox found but no usable text fields for {name}")
        return None

    return result


def scrape_wiki_ja(name: str) -> Optional[Dict]:
    """
    Live fetch + parse Wikipedia JP infobox for the given actress name.

    Returns None on HTTP error, 404, or missing infobox.
    C3: photo handling is string-only — no requests.get(photo_url).
    """
    url = f"https://ja.wikipedia.org/wiki/{urllib.parse.quote(name)}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15, **proxy_kwargs('actress'))
    except requests.exceptions.Timeout:
        logger.warning(f"[wiki_ja] Timeout for {name}")
        note_outcome("timeout")
        return None
    except requests.exceptions.RequestException as exc:
        logger.warning(f"[wiki_ja] Request error for {name}: {exc}")
        note_outcome("unreachable")
        return None

    if r.status_code != 200:
        logger.debug(f"[wiki_ja] HTTP {r.status_code} for {name}")
        note_outcome("not_found" if r.status_code == 404 else "unreachable")
        return None

    result = _parse_wiki_ja_html(r.text, name)
    if result is None:
        note_outcome("not_found")
    if result is not None:
        logger.debug(
            f"[wiki_ja] {name}: birth={result.get('birth')} "
            f"height={result.get('height')} photo={'yes' if result.get('photo_url') else 'no'}"
        )
    return result
