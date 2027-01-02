"""
Organizer 模組 - 檔案整理功能（重命名、資料夾、封面、NFO）
從 jav_scraper.py 簡化而來，只處理檔案操作，不含搜尋功能
"""

import errno
import os
import re
import sys
import shutil
import tempfile
import threading
import time
import requests
import html
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from typing import Optional, Dict, Any, Callable, List, Tuple
from urllib.parse import urlparse

from core.atomic_write import atomic_move
from core.write_failure import ArtifactWriteError, artifact_write, landing_is_strict
from core.config import STEM_IMAGE_MODES, load_config
from core.database import VideoRepository
from core.folder_card import check_disk_folder, disk_sample_uris, sync_sample_images
from core.cover_attributes import effective_tags, existing_marker_kinds, filename_marker_kinds, filename_marker_spans, marker_kinds_in_text
from core.nfo_read import nfo_merged_tags
from core.nfo_utils import sanitize_nfo_bytes, strip_illegal_xml_chars
from core.plot_nfo import resolve_plot_pair
from core.video_extensions import DEFAULT_VIDEO_EXTENSIONS, get_video_extensions
from core import cover_prefetch
from core.cover_layout import resolve_cover_target, same_target_verdict
from core.image_codec import decode_image_payload, looks_like_image
from core.image_host_policy import codec_for_host
from core.organize_shared import adopt_cover, find_shared, nfo_image_args
from core.multipart_tokens import (  # noqa: F401 — 舊 import 路徑轉手
    _VR_AMBIGUOUS,
    _VR_UNIQUE,
    _detect_multipart_token,
    _strip_part_token,
)
from core.organize_parts import borrowed_dir, borrowed_title, extra_label_bytes, plan_part, remember_part, suffix_keywords_for
from core.path_utils import normalize_path, is_fs_path_under_dir
from core.scrapers.utils import has_chinese, check_subtitle, strip_subtitle_markers, normalize_number_impl
from core.ai_services.image_prep import read_exif_orientation, upright_focal_to_raw
from core.focal import device_state, requires_face_detection
from core.focal.subprocess_runner import run_detection
from core.logger import get_logger
from core.platform_info import is_synology, is_headless_server, DSM_PERMISSION_HINT, LINUX_PERMISSION_HINT
from core.proxy_policy import proxy_kwargs

logger = get_logger(__name__)


# HTTP 請求設定
REQUEST_TIMEOUT = 30
CONNECT_TIMEOUT = 5  # CD-126-5c：只縮 connect；可達 host 的 handshake ≪ 5s
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
}

# Process-level failed-host memory (CD-126-5 / 5b / 5c). Key = (scheme, hostname, port).
_HOST_FAILURE_TTL = 300
_failed_hosts: Dict[Tuple[str, str, int], float] = {}
_failed_hosts_lock = threading.Lock()
_now = time.monotonic  # injectable clock for TTL tests (no sleep)


def sanitize_filename(name: str) -> str:
    """清理檔名中的非法字元"""
    illegal_chars = ['<', '>', ':', '"', '/', '\\', '|', '?', '*']
    for char in illegal_chars:
        name = name.replace(char, ' ')
    if sys.platform == 'win32':  # 控制字元只在 Windows 清（CD-181-2）
        name = re.sub(r'[\x00-\x08\x0e-\x1b]', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name


def _strip_windows_trailing(name: str) -> str:
    # Win32 directory creation silently strips trailing dots/spaces, so target
    # path string and on-disk name diverge → shutil.move WinError 3. See #31.
    if sys.platform == 'win32':
        return name.rstrip('. ')
    return name


def truncate_title(title: str, max_len: int = 50) -> str:
    """截斷標題長度"""
    if not title:
        return ''
    if len(title) <= max_len:
        return title
    return _strip_windows_trailing(title[:max_len - 3] + '...')


def truncate_to_chars(text: str, max_chars: int = 60) -> str:
    """按字符截斷，確保不超過指定長度"""
    if max_chars <= 0:
        return ''
    if max_chars <= 3:
        return text[:max_chars]
    if len(text) <= max_chars:
        return text
    return _strip_windows_trailing(text[:max_chars - 3] + '...')


def _fit_utf8_bytes(text: str, max_bytes: int) -> str:
    """UTF-8 位元組上限（Linux／NAS 單一名稱 255 bytes）；放得下原樣回傳，否則往前截到連 '...' 放得下，不切半個字"""
    if len(text.encode('utf-8')) <= max_bytes:
        return text
    head = text
    while head and len(head.encode('utf-8')) + 3 > max_bytes:
        head = head[:-1]
    return head + '...'


def clean_source_suffix(text: str) -> str:
    """清除無意義的來源後綴"""
    patterns = [
        r'\s*-\s*Jable\s*TV.*$',
        r'\s*-\s*Jable.*$',
        r'\s*-\s*Hayav\s*AV.*$',
        r'\s*-\s*Hayav.*$',
        r'\s*-\s*MissAV.*$',
        r'\s*-\s*J片.*$',
        r'\s*-\s*免費.*$',
        r'\s*-\s*Netflav.*$',
        r'\s*-\s*AV看到飽.*$',
        r'\s*-\s*Free\s*Japan.*$',
        r'\s*-\s*Streaming.*$',
        r'\s*-\s*[A-Za-z]{1,3}\.?$',
        r'\s*-\s*$',
        r'\s+-\d+$',
    ]
    for p in patterns:
        text = re.sub(p, '', text, flags=re.IGNORECASE)
    return text.strip()


_TITLE_TOKEN_RE = re.compile(r'[^\s\-_,，、&＆·・+\[\]【】()（）「」]+')


def _is_known_actor_run(text, actors):
    reachable = {0}
    for start in range(len(text)):
        if start in reachable:
            reachable.update(start + len(actor) for actor in actors if actor and text.startswith(actor, start))
    rest = text if len(text) not in reachable else ''
    return not rest


def _title_bracket_pairs(name):
    opens, closes = '[【(（「', ']】)）」'
    stack, pairs = [], []
    for index, char in enumerate(name):
        if char in opens:
            stack.append(index)
        elif char in closes and stack and opens.index(name[stack[-1]]) == closes.index(char):
            pairs.append((stack.pop(), index))
    return pairs


def _title_render_indices(tokens, lo, hi, pairs):
    keep = set(range(tokens[lo][0], tokens[hi][1]))
    for start, end in pairs:
        if any(start < tokens[k][0] < end for k in range(lo, hi + 1)):
            keep.update((start, end))
    return sorted(keep)


def _strip_title_actor_tokens(name, actors):
    tokens = [match.span() for match in _TITLE_TOKEN_RE.finditer(name)]
    actors = [actor for actor in actors if actor]

    def text(start, end):
        return name[tokens[start][0]:tokens[end][1]]

    lo, hi = 0, len(tokens) - 1
    while lo <= hi:
        match = next((j for j in range(lo, hi + 1) if _is_known_actor_run(text(lo, j), actors)), None)
        if match is None:
            break
        lo = match + 1
    while hi >= lo:
        match = next((j for j in range(hi, lo - 1, -1) if _is_known_actor_run(text(j, hi), actors)), None)
        if match is None:
            break
        hi = match - 1
    if lo > hi:
        return ''
    kept = [text(k, k) for k in range(lo, hi + 1)]
    if not any(has_chinese(t) and not re.fullmatch(r'[\u4e00-\u9fff]{1,5}', t) and not _is_known_actor_run(t, actors) for t in kept):
        return ''
    pairs = _title_bracket_pairs(name)
    indices = _title_render_indices(tokens, lo, hi, pairs)
    if (hi > lo and re.fullmatch(r'[\u4e00-\u9fff]{2,4}', kept[-1]) and indices[-1] == tokens[hi][1] - 1
            and name[tokens[hi][0] - 1].isspace()):
        hi -= 1
        indices = _title_render_indices(tokens, lo, hi, pairs)
    return ''.join(name[i] for i in indices).strip()


def extract_chinese_title(filename: str, number: str, actors: List[str] = None) -> Optional[str]:
    """
    從檔名提取原始中文片名

    Args:
        filename: 檔案名稱（不含路徑）
        number: 番號
        actors: 演員名單（用於移除）

    Returns:
        提取的中文片名，如果沒有則返回 None
    """
    if not filename:
        return None

    # 移除副檔名
    name = os.path.splitext(filename)[0]
    name = re.sub(r'[\ufeff\u0085\x1c-\x1f]', ' ', name)

    # 移除番號（各種格式）
    if number:
        name = re.sub(rf'\[?{re.escape(number)}\]?', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\[?[A-Za-z]{2,7}-?\d{3,5}\]?', '', name)

    # 清除來源後綴
    name = clean_source_suffix(name)

    # 清理多餘空格
    name = re.sub(r'\s+', ' ', name).strip()

    # 剝除字幕標記（bracket / 純文字 / -C 後綴）
    name = strip_subtitle_markers(name)

    name = _strip_title_actor_tokens(name, actors or [])

    # 只有包含中文且不含假名才返回
    if name and has_chinese(name) and not re.search(r'[\u3040-\u309F\u30A0-\u30FF]', name):
        return name

    return None


def pick_filename_title(original_filename: str, number: str, actors, metadata: dict, config: dict) -> Optional[str]:
    vr_cluster = _detect_vr_cluster(original_filename)
    extracted_title = extract_chinese_title(original_filename, number, actors)
    # 剝除 extracted_title 尾端的 VR cluster（含可選 bracket/paren 包裝，Codex P2 二次修正）
    # _detect_vr_cluster 把 []() 當分隔符 → cluster 不含 bracket，但 extracted_title 保留 bracket，
    # 故需匹配可選的開/閉 bracket/paren 包裝；否則 _[180_LR] 不被剝 → 與尾端 vr_tail 雙寫。
    if vr_cluster and extracted_title:
        _vr_tail_re = re.compile(r'[\[(]?' + re.escape(vr_cluster) + r'[\])]?[\s_.\-]*$')
        _m = _vr_tail_re.search(extracted_title)
        if _m:
            _trimmed = extracted_title[:_m.start()].rstrip('_-. ')
            extracted_title = _trimmed or extracted_title
    # FIX A：B2 junk-validation（CD-c5/c6）
    # 若提取結果殘留 organize 模板 artifact（日期/maker/suffix），丟棄改用翻譯/刮削源
    if extracted_title and _extracted_has_organize_junk(extracted_title, number, metadata, config):
        extracted_title = None   # fall through 到翻譯/刮削源（CD-c6）
    return extracted_title


def _detect_suffixes(filename: str, keywords: list) -> str:
    """
    從原始檔名偵測版本標記關鍵字。
    邊界正則避免 -cd1 匹配 -cd10。
    """
    lower = filename.lower()
    matched = []
    for kw in keywords:
        kw_lower = kw.lower().strip()
        if not kw_lower:
            continue
        if re.search(re.escape(kw_lower) + r'(?=[-_.\s]|$)', lower):
            matched.append(kw_lower)
    return ''.join(matched)


# ---------------------------------------------------------------------------
# B2：標題 junk-validation + 前綴剝除 helpers（plan-72c FIX A / FIX B）
# ---------------------------------------------------------------------------

def _extracted_has_organize_junk(
    extracted: str,
    number: str,
    metadata: dict,
    config: dict,
) -> bool:
    """
    判斷 extract_chinese_title 的結果是否殘留 organize 模板 artifact。
    回 True（= 應丟棄 extracted）IFF 以下任一命中：
      (i)  日期 token：YYYY[-.]MM[-.]DD 格式
      (ii) 刮削 maker 殘留：maker 非空且出現在提取結果中（大小寫不敏感）
      (iii) suffix token 殘留：config['suffix_keywords'] 中帶前導 '-' 的 token
            以整段帶 dash 比對（不去 dash），尾端加 boundary——
            避免誤殺生檔 standalone '4K'（B-1）。
    mode-agnostic：不讀 external_manager。
    """
    if not extracted:
        return False

    # (i) 日期 token
    if re.search(r'\d{4}[-.]\d{2}[-.]\d{2}', extracted):
        return True

    # (ii) maker 殘留（非空才比對）
    maker = (metadata.get('maker') or '').strip()
    if maker and maker.lower() in extracted.lower():
        return True

    # (iii) suffix token 殘留（保留前導 '-'，帶 boundary）
    for kw in config.get('suffix_keywords', []):
        kw_l = kw.lower().strip()
        if not kw_l:
            continue
        if re.search(re.escape(kw_l) + r'(?=[-_.\s]|$)', extracted.lower()):
            return True

    return False


def _strip_num_prefixes(s: str, number: str) -> str:
    """
    迴圈剝除字串開頭的番號前綴層，直到 fixpoint。
    支援 bracket 形式 [number] 及裸 number（後接非英數邊界）。
    使用 re.escape(number) 防特殊番號（如 FC2-PPV-123）。
    邊界 guard 保證不 over-strip 真標題、不誤命中 ABC-1234 開頭的 ABC-123。
    """
    if not s or not number:
        return s
    first = s[0]
    nfirst = number[0]
    # '[' 開頭可能是 [number] 前綴；U+2FFF 以前的非 ASCII（如 ſ、K 符號）在 re.IGNORECASE 下等於英文字母 s、k，跳過會讓番號剝不掉。
    if first != '[' and (first.isascii() or ord(first) > 0x2FFF) and nfirst.isascii() and first.lower() != nfirst.lower():
        return s
    _re = re.compile(
        r'^(?:\[' + re.escape(number) + r'\]|' + re.escape(number) + r'(?![0-9A-Za-z]))[\s\-_]*',
        re.IGNORECASE,
    )
    while s:
        nxt = _re.sub('', s, count=1)
        if nxt == s:
            break
        s = nxt
    return s


def _detect_vr_cluster(filename: str) -> Optional[str]:
    """
    偵測檔名中的 VR 投影 token cluster，回傳首個~末個 confirmed run 的 raw 子字串。
    無 VR token 或不滿足共現條件時回傳 None（守零變化）。

    演算法（CD-68-1/2/3，Codex P2 修正）：
    1. 去副檔名取 stem
    2. 以 [_.-空格[]()] 為分隔符切詞，取 (token, start, end) 序列
    3. 逐 token 分類：unique / ambiguous / none
    4. 將連續的 VR token（unique 或 ambiguous，中間無 none token）聚成 maximal run。
       遇到 none token 立即斷開當前 run。
    5. 每個 run 的「confirmed」條件：含 ≥1 unique 或 ≥2 ambiguous。
       單一孤立 ambiguous 自成一 run，不 confirmed。
    6. 無任何 confirmed run → return None。
    7. 有 confirmed run → 回傳「第一個 confirmed run 的首 token start」到
       「最後一個 confirmed run 的末 token end」之間的 raw 子字串（stem[start:end]）。

    共現限定在連續 run 內（high-precision「same cluster」契約），
    取代原 whole-stem min/max（Codex P2 修正）。
    """
    stem = os.path.splitext(filename)[0]
    tokens = [(m.group(), m.start(), m.end()) for m in re.finditer(r'[^_.\-\s\[\]()]+', stem)]

    # 建立每個 token 的 VR 類別
    classified = []  # (tok, s, e, kind)  kind: 'unique' | 'ambiguous' | 'none'
    for tok, s, e in tokens:
        low = tok.lower()
        if low in _VR_UNIQUE:
            classified.append((tok, s, e, 'unique'))
        elif low in _VR_AMBIGUOUS:
            classified.append((tok, s, e, 'ambiguous'))
        else:
            classified.append((tok, s, e, 'none'))

    # 聚成 maximal 連續 VR run（none token 斷開）
    runs = []  # list of [(tok, s, e, kind), ...]
    current_run = []
    for entry in classified:
        _, _, _, kind = entry
        if kind != 'none':
            current_run.append(entry)
        else:
            if current_run:
                runs.append(current_run)
                current_run = []
    if current_run:
        runs.append(current_run)

    # 判斷每個 run 是否 confirmed
    confirmed_runs = []
    for run in runs:
        has_unique = any(kind == 'unique' for _, _, _, kind in run)
        ambiguous_count = sum(1 for _, _, _, kind in run if kind == 'ambiguous')
        if has_unique or ambiguous_count >= 2:
            confirmed_runs.append(run)

    if not confirmed_runs:
        return None

    # 只取第一個 confirmed run（避免兩個被 non-VR token 隔開的 confirmed run
    # 被 span 在一起、把中間非 VR 文字包進 cluster，Codex P3）。
    # 真實 VR 命名 cluster 為單一連續 run；多 confirmed run 屬非常規命名。
    first_run = confirmed_runs[0]
    start = first_run[0][1]    # 首 token start
    end = first_run[-1][2]     # 末 token end
    return stem[start:end]


FALLBACKS = {
    'actor':  '未知女優',
    'actors': '未知女優',
    'maker':  '未知片商',
    'title':  '未知標題',
    'date':   '未知日期',
    'year':   '未知年份',
    'month':  '未知月份',
    'day':    '未知日',
}


def format_string(template: str, data: Dict[str, Any], use_fallback: bool = False) -> str:
    """
    根據模板格式化字串

    支援變數:
    - {num}: 番號
    - {title}: 標題
    - {actor}: 第一位演員
    - {actors}: 所有演員
    - {maker}: 片商
    - {date}: 發行日期
    - {year}: 年份
    - {month}: 月份（2位）
    - {day}: 日（2位）
    - {suffix}: 版本後綴（Fix-1）

    Args:
        use_fallback: True 時空值使用 FALLBACKS（僅資料夾層級傳 True）。
                      False 時空值保持空字串（檔名格式用，避免 [未知片商] 等雜訊）。
    """
    result = template
    fb = FALLBACKS if use_fallback else {}

    # 番號（保證非空，不需 fallback）
    result = result.replace('{num}', data.get('number', ''))

    # 標題
    title = data.get('title', '') or fb.get('title', '')
    result = result.replace('{title}', title)

    # 演員
    actors = data.get('actors', [])
    if actors:
        result = result.replace('{actor}', actors[0])
        result = result.replace('{actors}', ', '.join(actors))
    else:
        result = result.replace('{actor}', fb.get('actor', ''))
        result = result.replace('{actors}', fb.get('actors', ''))

    # 片商
    maker = data.get('maker', '') or fb.get('maker', '')
    result = result.replace('{maker}', maker)

    # 日期
    date = data.get('date', '')
    result = result.replace('{date}', date or fb.get('date', ''))
    result = result.replace('{year}', date[:4] if date else fb.get('year', ''))
    result = result.replace('{month}', date[5:7] if len(date) >= 7 else fb.get('month', ''))
    result = result.replace('{day}',   date[8:10] if len(date) >= 10 else fb.get('day', ''))

    # 後綴（Fix-1，空值就是空字串，不需 fallback）
    result = result.replace('{suffix}', data.get('suffix', ''))

    return sanitize_filename(result.strip())


POSTER_ALREADY_PORTRAIT_RATIO = 1.4


def _poster_window_ratio(w: int, h: int) -> Optional[float]:
    """算出 crop_to_poster 分支2/3 的裁切窗比例（餵給 detect_focal / crop_image_position 用）。

    分支1（h/w >= 1.4，已直向、不裁）回 None。
    分支2（1.0 <= h/w < 1.4，方形/無碼）：置中窗寬 int(h/1.5)，比例化為 int(h/1.5)/h。
    分支3（h/w < 1.0，標準橫向/有碼）：右裁起點 int(w/1.9)，窗比例化為 (w-int(w/1.9))/h。

    只負責算「要餵給偵測/平移的比例」，不參與退化路（gate False／無臉）實際裁切算式
    ——那條路徑維持既有原碼一字不動，避免 float round-trip 造成 byte-for-byte 位移。
    """
    ratio = h / w
    if ratio >= POSTER_ALREADY_PORTRAIT_RATIO:
        return None
    elif ratio >= 1.0:
        return int(h / 1.5) / h
    else:
        return (w - int(w / 1.9)) / h


_DETECT_TIMEOUT_S = 5.0  # CD-152b-4 / D2: unattended batch path④ hard-cap


def crop_to_poster(src_path: str, dst_path: str, number: str = '', maker: str = '') -> bool:
    """
    從橫向封面裁切直向海報（Jellyfin poster）。

    裁切模式（純比例自動判斷）：
    - h/w >= 1.4 → 已是直向，直接複製
    - h/w >= 1.0 → 方形（FC2/無碼），裁中間（寬度 = h/1.5，置中）
    - h/w <  1.0 → 標準橫向（有碼），裁右側（起點 = w/1.9 ≈ 右47%）

    無碼片（gate 命中）會 inline 跑一次 pigo 人臉偵測，把上述裁切窗平移到臉的位置
    （CD-5：只平移既有窗，不改窗寬）；有碼／偵測不到臉／未傳 number 三條退化路
    完全落回既有裁法，poster 位元級不變（spec-101 §3.2 stateless：不讀寫 DB 焦點）。
    """
    try:
        with Image.open(src_path) as img:
            w, h = img.size
            ratio = h / w

            if ratio >= POSTER_ALREADY_PORTRAIT_RATIO:
                shutil.copy2(src_path, dst_path)
                return True

            r_window = _poster_window_ratio(w, h)

            focal = None
            if requires_face_detection(normalize_number_impl(number), maker):
                outcome = run_detection(
                    src_path, r_window, job_key=src_path, timeout_s=_DETECT_TIMEOUT_S,
                    pre_spawn_check=device_state.is_disabled, on_outcome=device_state.record_outcome,
                    external_profile="sync",
                )
                if outcome.kind == "FOUND":
                    focal = outcome.focal
                    if outcome.model:
                        # 端點臉心是轉正後座標；下面裁的是原始像素，換回原始座標系（本機焦點 model 為 None 不換）
                        focal = upright_focal_to_raw(focal, read_exif_orientation(src_path))

            rgb = img.convert("RGB")
            if ratio >= 1.0:
                crop_w = int(h / 1.5)
                default_x0 = (w - crop_w) // 2
            else:
                crop_w = w - int(w / 1.9)
                default_x0 = int(w / 1.9)

            if focal is not None:
                # CD-5「只平移既有窗，不改窗寬」：用與退化路完全相同的整數 crop_w，只把 x0 平移到臉，
                # 不經 crop_image_position 的 float ratio→px round-trip（會 ±1px 改窗寬/比例，Codex PR#110 P2）。
                x0 = max(min(int(w * focal[0]) - crop_w // 2, w - crop_w), 0)
            else:
                x0 = default_x0

            cropped = rgb.crop((x0, 0, x0 + crop_w, h))

            cropped.save(dst_path, 'JPEG', quality=95, subsampling=0)
            return True
    except Exception as e:
        logger.warning(f"[!] crop_to_poster 失敗: {e}")
        return False


def have_image(stem: str) -> Optional[str]:
    """`stem`（不含副檔名）已經有圖就回那個路徑，否則 None。"""
    from core.gallery_scanner import IMAGE_EXTENSIONS  # 頂層匯入會循環

    return next((stem + ext for ext in IMAGE_EXTENSIONS if os.path.isfile(stem + ext)), None)


def _name_too_long(path: str) -> bool:
    try:
        os.stat(path)
    except OSError as e:
        return e.errno == errno.ENAMETOOLONG
    return False


def _drop_half_written(path: str, existed: bool) -> None:
    """這次寫失敗留下的半張圖要拿掉，不然下次會被當成「已經有」。原本就在的檔不碰。"""
    if existed:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def generate_jellyfin_images(cover_path: str, base_stem: str, number: str = '', maker: str = '',
                             only_missing: bool = False) -> dict:
    """為單部影片產生 Jellyfin poster + fanart（供批次補齊用）。

    Args:
        cover_path: 封面圖片的完整檔案系統路徑
        base_stem: 目標檔名 stem（不含副檔名，已移除 -poster/-fanart 後綴）
        only_missing: 該格已有任一格式的圖就不寫、算成功，`*_path` 指原有檔

    有一格因檔名太長失敗時，回傳值多 `too_long: True`。

    同檔情境（CD-112-8 / feature/112 T2c；Codex PR review 三輪 P1 逐步收斂而成）
    ——**兩個 slot 都必須先用 `cover_layout.same_target_verdict()` preflight，
    絕不可只靠底層函式自己的同檔偵測**：

    - **共同的 preflight（`same_target_verdict`）**：字串相等 **或**
      `os.path.samefile`；回傳 `(is_same, certain)` 雙訊號（Stage 2 review P1，
      2026-08-04，推翻前身 `is_same_target` 單一布林設計）——`is_same` 決定
      要不要跳過寫入，`certain` 決定能不能把這格宣稱成功。**未知 `OSError`
      （權限被拒／網路磁碟逾時／短暫 I/O 錯誤）時 `is_same=True, certain=False`**：
      寧可少產一張衍生圖也不冒毀損原檔的險，但同時**不得謊報成功**——`result[...]`
      必須落在 `certain`，不能不分青紅皂白地落在 `is_same`（理由見該函式
      docstring：混成同一個布林時，未知錯誤會被 `readonly_producer.py` 轉成
      `generate_nfo(has_poster=True, ...)`，NFO 寫出指向不存在檔案的懸空 tag；
      既有檔案由原路徑保留。

    - **fanart（`copy2`）**：preflight 判定「不同檔」之後**另加**
      `except shutil.SameFileError`，承接「preflight 通過之後、`copy2` 執行之前
      才變成同檔」的 race。
      ⚠️ **`SameFileError` 不能取代 preflight**（Codex PR review 第三輪 P1，已實測
      重現）：`shutil.copyfile` 靠 `shutil._samefile()` 判同檔，而後者
      （`/usr/lib/python3.12/shutil.py:214`）把 `os.path.samefile` 的**任何
      `OSError` 吞掉並回傳 `False`** → `copyfile` 照常往下走、以 `'wb'` 開啟 dst
      → **截斷共用的 inode**。實測：hardlink 別名 + `samefile` 拋 `PermissionError`
      → 封面 **7427 bytes → 0 bytes**，而回傳值仍是 `fanart: True`。
      也就是說 `SameFileError` 只保護「`samefile()` 成功辨識出同檔」那一種情況，
      未知錯誤下它完全不會被觸發。

    - **poster（`crop_to_poster`）**：只有 preflight，**沒有** race backstop——
      `crop_to_poster` 不是單純複製，是**讀了就地裁切存檔**，不會拋「動作前失敗」
      的訊號；src/dst 同檔時它會直接把裁切結果寫回同一個檔案（實測
      800×538 → 379×538、md5 改變），沒有事後補救的可能，直接違反 prd.md
      技術決策 #6 承重牆「衍生產物不回寫原檔」。
      可達路徑：外部庫某片只有 `<stem>-poster.jpg` → `find_cover_image` L1 miss、
      L1.5 命中 `-poster`（`core/gallery_scanner.py:499`）→ DB `cover_path` 指向該檔；
      或外部庫工具（MDCX/Javinizer 等）把 `<stem>-poster.jpg` 建成 `<stem>.jpg` 的
      hardlink／symlink，DB `cover_path` 仍指向 `<stem>.jpg`，字串因此不相等。

    **兩側的差別只在 race backstop，不在 preflight**：`copy2` 有「動作前失敗」的
    訊號可以補接，`crop_to_poster` 沒有。**不要把任一側的 preflight 拿掉**——
    本函式在 review 過程中曾經把 fanart 的 preflight 拔掉、只留 `SameFileError`，
    當場被上面那條 0-byte 毀損打回。
    """
    result = {'fanart': False, 'poster': False}

    fanart_path = base_stem + '-fanart.jpg'
    poster_path = base_stem + '-poster.jpg'

    # fanart = 原圖複製。preflight（same_target_verdict）不可省——shutil 內部的
    # _samefile() 會把 os.path.samefile 的未知 OSError 吞成 False 並照常寫入，
    # 對同 inode 別名會截斷原檔（見上方 docstring「同檔情境」段落的實測）。
    # SameFileError 只是 preflight 之後才變成同檔的 race backstop，不是替代品；
    # 它繼承 OSError/Exception，必須排在 except Exception 之前才不會被吃掉。
    existing = have_image(base_stem + '-fanart') if only_missing else None
    is_same, certain = same_target_verdict(cover_path, fanart_path)
    if existing:
        result['fanart'] = True
        result['fanart_path'] = existing
    elif is_same:
        # 只有確定同檔（certain=True）才敢宣稱成功；未知 OSError 之下 is_same
        # 仍是 True（跳過寫入），但 certain=False，result['fanart'] 老實回 False。
        result['fanart'] = certain
        if certain:
            result['fanart_path'] = fanart_path
    else:
        existed = os.path.lexists(fanart_path)
        try:
            shutil.copy2(cover_path, fanart_path)
            result['fanart'] = True
            result['fanart_path'] = fanart_path
        except shutil.SameFileError:
            result['fanart'] = True
            result['fanart_path'] = fanart_path
        except Exception as e:
            logger.warning(f"[!] generate_jellyfin_images fanart 複製失敗: {e}")
            _drop_half_written(fanart_path, existed)

    # poster = 裁切；src/dst 同檔（字串相等或 inode 別名）代表這張本來就是 poster，
    # 不該再裁一次（絕不可就地寫）
    existing = have_image(base_stem + '-poster') if only_missing else None
    is_same, certain = same_target_verdict(cover_path, poster_path)
    if existing:
        result['poster'] = True
        result['poster_path'] = existing
    elif is_same:
        result['poster'] = certain
        if certain:
            result['poster_path'] = poster_path
    else:
        existed = os.path.lexists(poster_path)
        if crop_to_poster(cover_path, poster_path, number=number, maker=maker):
            result['poster'] = True
            result['poster_path'] = poster_path
        else:
            _drop_half_written(poster_path, existed)

    # 太長的目標名在 preflight 就被當「無法判定」跳過、不會拋到寫入那步，這裡另外認
    if any(not result[slot] and _name_too_long(path)
           for slot, path in (('fanart', fanart_path), ('poster', poster_path))):
        result['too_long'] = True

    return result


def _host_key(url: str) -> Optional[Tuple[str, str, int]]:
    """Failure-memory key: (scheme, hostname, effective_port)。組不出就回 None。

    Stage 2 review P3-1：`urlparse(...).port` 對非數字 port（`http://h:abc/x.jpg`）
    **拋 ValueError**，而唯一的呼叫點 `download_image()` 的 `skip_primary = ...`
    那行不在任何 try 內——例外會一路穿出 `organize_file()`，而那時
    `shutil.move()`（:1219）**已經把影片檔搬到新資料夾了**，NFO 卻還沒寫。
    使用者看到「整理失敗」，但檔案在新位置、資料夾是半成品，得自己收拾。
    改動前這種髒網址只會讓封面抓不到，整理照樣完成——所以這是本 branch 引入的回歸。
    回 None 即代表「這個網址沒有可記憶的 host」，兩個消費端都已經吃 None。
    """
    try:
        parsed = urlparse(url)
        scheme = (parsed.scheme or "").lower()
        hostname = (parsed.hostname or "").lower()
        if not scheme or not hostname:
            return None
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError:
        return None
    return (scheme, hostname, port)


def _host_recently_failed(key: Optional[Tuple[str, str, int]]) -> bool:
    if key is None:
        return False
    now = _now()
    with _failed_hosts_lock:
        expiry = _failed_hosts.get(key)
        if expiry is None:
            return False
        if now >= expiry:
            _failed_hosts.pop(key, None)
            return False
        return True


def _record_host_failure(key: Optional[Tuple[str, str, int]]) -> None:
    if key is None:
        return
    expiry = _now() + _HOST_FAILURE_TTL
    with _failed_hosts_lock:
        _failed_hosts[key] = expiry
    logger.debug("image host connect failure recorded: %s (ttl=%ss)", key, _HOST_FAILURE_TTL)


def build_download_headers(url: str, referer: str = "") -> dict:
    headers = HEADERS.copy()
    effective_referer = referer
    if not effective_referer:
        if "javbus.com" in url:
            effective_referer = "https://www.javbus.com/"
        elif "dmm.co.jp" in url:
            effective_referer = "https://www.dmm.co.jp/"
        elif "jav321.com" in url:
            effective_referer = "https://www.jav321.com/"
    if effective_referer:
        headers["Referer"] = effective_referer
    return headers


def _land_image(save_path, payload):
    """先寫暫存檔再換上去：寫到一半磁碟滿、斷線，原本那張完整留著；舊檔是別的檔的硬連結時，那個檔也不會被改到。

    Windows 上舊圖剛好被開著（瀏覽器正在載）就換不上去：稍等再試，還是不行就留著舊的、照實回報。
    """
    for wait in ((0.05, 0.1, 0.2, None) if os.name == "nt" else (None,)):
        try:
            with artifact_write(save_path, "cover", mode="wb") as f:
                f.write(payload)
            return True
        except ArtifactWriteError as e:
            if wait is None or not isinstance(e.__cause__, PermissionError):
                if landing_is_strict():
                    raise
                raise e.__cause__ from None
        time.sleep(wait)


def _attempt_download_image(
    url: str, save_path: str, referer: str = "", *, short_connect: bool = False,
    record_failure: bool = True,
) -> bool:
    """Try one URL. Record host only on connect-stage failures.

    `short_connect` 只在「這次嘗試有代理可退」時為 True（CD-126-6 ＋ Codex PR review P2）。

    **為什麼不無條件縮**：AC-5 要求非 metatube 來源「逐字元相同」。沒有 fallback 的
    呼叫端（自家 9 源）縮成 5 秒 connect **等於改變結果**——連線慢但 TCP 接得起來的
    使用者會從「30 秒後成功」變成「5 秒失敗」，而且**沒有代理可以救**。
    短逾時的收益只存在於「失敗了還有第二條路」的情境，成本卻落在沒有第二條路的人身上。
    """
    headers = build_download_headers(url, referer)
    timeout = (CONNECT_TIMEOUT, REQUEST_TIMEOUT) if short_connect else REQUEST_TIMEOUT
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, **proxy_kwargs('image', url=url))
        if resp.status_code == 200 and len(resp.content) > 1000:
            # 解碼用的 host 走 urlparse——與 proxy 端（web/routers/search.py）同一種取法。
            # **刻意不重用 `_host_key()`**：那支對畸形 port 回 None（理由見它自己的
            # docstring），而「畸形 port」不該讓「解碼 → 驗魔數」整組被跳過——那會讓
            # registry 標了 codec 的 host 靜默寫出一個打不開的檔，正是 CD-132b-16
            # 承諾不存在的那個狀態。（pre-merge branch review P3 實測到的不對稱。）
            try:
                url_host = (urlparse(url).hostname or "").lower()
            except Exception:
                url_host = ""
            # 只有 registry 標了 payload_codec 的 host 才走「解碼 → 驗魔數」。
            # 既有 28 筆條目的 payload_codec 都是 None ⇒ 它們**結構上走不進這裡**，
            # 寫進磁碟的位元組與改動前逐位元相同。
            #
            # 為什麼不對全部 host 一視同仁（plan §T4 的爆炸半徑限制）：魔數表只認
            # JPEG/PNG/GIF/WebP。哪天某個既有圖床改用 AVIF 之類的新格式，全站閘一開
            # 就是「那個來源整排破圖」——那會是本 branch 引進的**新**回歸，而它要修的
            # 「明文 CDN 回 200 錯誤頁」是本來就存在的曝險。後者列 backlog，不在本 branch 做。
            payload = resp.content
            if codec_for_host(url_host) is not None:
                payload = decode_image_payload(url_host, payload)
                if not looks_like_image(payload):
                    logger.warning("[!] 下載圖片失敗：解碼後不是圖片 host=%s", url_host)
                    return False
            return _land_image(save_path, payload)
    except ArtifactWriteError:
        raise
    except requests.exceptions.ConnectionError as e:
        # ConnectTimeout is a ConnectionError subclass; ReadTimeout is not.
        if record_failure:
            _record_host_failure(_host_key(url))
        logger.warning(f"[!] 下載圖片失敗: {e}")
    except Exception as e:
        logger.warning(f"[!] 下載圖片失敗: {e}")
    return False


def fetch_cover_for_prefetch(url: str, fallback_url: str = "") -> Optional[bytes]:
    if fallback_url and _host_recently_failed(_host_key(url)):
        return None
    with tempfile.TemporaryDirectory(prefix="oa-cover-", ignore_cleanup_errors=True) as tmp_dir:
        tmp_path = os.path.join(tmp_dir, "cover")
        # 預抓失敗不寫共用失敗記憶，否則同圖床下一部會跳過原圖改拿代理重編碼圖
        if _attempt_download_image(
            url, tmp_path, short_connect=bool(fallback_url), record_failure=False
        ):
            with open(tmp_path, "rb") as f:
                return f.read()
    return None


def download_image(
    url: str, save_path: str, referer: str = "", fallback_url: str = ""
) -> bool:
    """下載圖片。

    metatube 的 `/v1/images/` 會重新編碼 JPEG（實測 +3% 體積、尺寸不變），所以先試原址，取不到才用代理副本。
    """
    if not url:
        return False

    # CD-126-8: original-first; proxy is a re-encoded JPEG rescue copy.
    skip_primary = bool(fallback_url) and _host_recently_failed(_host_key(url))

    if not skip_primary:
        # 只有「有代理可退」的那一次原址嘗試才用短 connect（見 _attempt_download_image
        # 的 docstring）。沒有 fallback 時逐字元維持改動前的 timeout=REQUEST_TIMEOUT。
        if _attempt_download_image(
            url, save_path, referer, short_connect=bool(fallback_url)
        ):
            return True
        if not fallback_url:
            return False
        # 代理那一次用正常 timeout（plan §2.3）——它通常在區網內，且已經是最後一條路。
        return _attempt_download_image(fallback_url, save_path, referer)

    return _attempt_download_image(fallback_url, save_path, referer)


_strip_illegal_xml_chars = strip_illegal_xml_chars


def _clean_xml_str_list(value):
    """把「應該是字串清單」的參數收斂成乾淨的 list[str]，非清單一律回 `[]`。

    與 `_strip_illegal_xml_chars()` 同一條理由（BE-GUARD-01：閘門寫在 sink），
    但守的是**容器型別**而不是元素內容：`POST /api/scrape-single` 對 `metadata`
    零驗證，送 `{"user_tags": 123}` 進來時 `core/organizer.py` 是在
    **`atomic_move()` 之後**才取出 user_tags 交給 `generate_nfo()`，而
    `user_tags or []` 會原樣保留非零整數 ⇒ 迭代整數拋 `TypeError`
    ⇒ 又是「畫面說整理失敗、但影片檔已經搬走」。
    bare `str` 也會被擋掉（否則會被逐字元迭代成一堆單字元 tag）。
    """
    if not isinstance(value, (list, tuple)):
        return []
    return [_strip_illegal_xml_chars(v) for v in value]


def _plot_block(summary, original_summary) -> str:
    plot_xml = f"<plot>{html.escape(_strip_illegal_xml_chars(summary))}</plot>"
    original_text = _strip_illegal_xml_chars(original_summary)
    if not original_text.strip():
        return plot_xml
    return f"{plot_xml}\n  <originalplot>{html.escape(original_text)}</originalplot>"


def generate_nfo(
    number: str,
    title: str,
    original_title: str = '',
    actors: List[str] = None,
    tags: List[str] = None,
    date: str = '',
    maker: str = '',
    url: str = '',
    has_subtitle: bool = False,
    has_vr: bool = False,
    output_path: str = '',
    has_poster: bool = False,
    has_fanart: bool = False,
    director: str = '',
    duration: Optional[int] = None,
    series: str = '',
    label: str = '',
    user_tags: List[str] = None,
    summary: str = '',
    rating: Optional[float] = None,
    mpaa: str = 'JP-18+',
    external_manager: str = 'off',
    nfo_title_format: str = '[{num}]{title}',
    original_summary: str = '',
    strict: bool = False,
    write_poster: bool = True, write_fanart: bool = True,  # False＝不寫那種圖片標籤
) -> bool:
    """
    生成 NFO 檔案

    Args:
        number: 番號
        title: 標題（中文）
        original_title: 原始標題（日文）
        actors: 演員列表
        tags: 標籤列表
        date: 發行日期（YYYY-MM-DD）
        maker: 片商
        url: 來源 URL
        has_subtitle: 是否有字幕
        output_path: NFO 輸出路徑
        external_manager: 外部媒體管理器模式（"off" / "jellyfin" / "emby" / "kodi"）
            - "off"（預設）：最小輸出，無 F3 欄位
            - "jellyfin" / "emby"：附加 F3 五欄位，poster/fanart 使用 stem 長格式命名
            - "kodi"：附加 F3 五欄位；poster/fanart 與 jellyfin/emby 相同（stem 長格式），
              Kodi 在所有資料夾 layout 下均識別 {basename}-poster.jpg/{basename}-fanart.jpg
    """
    if not output_path:
        return False

    actors = actors or []
    tags = tags or []
    user_tags = user_tags or []

    # NFO-CTRL-01：sink 端統一剝除 XML 不合法控制字元（見上方模組層註解），
    # 涵蓋所有會被寫進本份 NFO 的字串欄位；非字串（如 None）原樣通過。
    number = _strip_illegal_xml_chars(number)
    title = _strip_illegal_xml_chars(title)
    original_title = _strip_illegal_xml_chars(original_title)
    date = _strip_illegal_xml_chars(date)
    maker = _strip_illegal_xml_chars(maker)
    url = _strip_illegal_xml_chars(url)
    director = _strip_illegal_xml_chars(director)
    series = _strip_illegal_xml_chars(series)
    label = _strip_illegal_xml_chars(label)
    actors = _clean_xml_str_list(actors)
    tags = _clean_xml_str_list(tags)
    user_tags = _clean_xml_str_list(user_tags)

    year = date[:4] if date else ''

    # 封面檔名（不含副檔名）
    # NFO-CTRL-01b：basename 衍生自 output_path，而 sanitize_filename()（:47）只移除
    # Windows 禁用符號，BEL/ESC 之類控制字元穿得過去 ⇒ 帶控制字元的 title 會讓影片被搬到
    # 帶控制字元的檔名，再由 basename 把同一個字元寫回 <poster>/<thumb>/<fanart>。
    # title 那一格淨化了也沒用，整份 XML 還是壞的，所以這裡要再過一次。
    basename = _strip_illegal_xml_chars(
        os.path.splitext(os.path.basename(output_path))[0]
    )

    # 顯示標題（belt-and-suspenders：剝除前置番號前綴後組 display_title，B2 FIX B CD-c7）
    from core.nfo_title_format import build_display_title  # 延遲：反向模組層 import 會循環
    display_title, _t = build_display_title(
        number, title, original_title, actors, maker, date, nfo_title_format,
    )

    poster_suffix = '-poster' if has_poster else ''
    fanart_suffix = '-fanart' if has_fanart else ''

    # poster/fanart tag：所有模式（off / jellyfin / emby / kodi）均使用 stem 長格式。
    # off → poster_suffix='' → {basename}.jpg；jellyfin/emby/kodi → {basename}-poster.jpg。
    poster_tag = f'{html.escape(basename)}{poster_suffix}.jpg'
    fanart_tag = f'{html.escape(basename)}{fanart_suffix}.jpg'

    set_tag = (
        f"<set><name>{html.escape(series)}</name></set>" if series else "<set></set>"
    )
    # NFO-CTRL-01c：<runtime> 是全函式唯一的裸插值（見 TestGenerateNfoNoUnescapedInterpolation
    # 的窮舉守衛）。`duration: Optional[int]` 只是宣告——`POST /api/scrape-single` 對
    # metadata 零驗證（`web/routers/scraper.py:222`），送 {"duration": "1&2"} 進來會在
    # **atomic_move() 之後**（`core/organizer.py:1423` 取值）寫出 `<runtime>1&2</runtime>`：
    # 函式回 True，但整份 NFO 解析失敗。契約逐字比照 enrich_single 的 duration 驗證
    # （`web/routers/scraper.py:515-517`：整數或 null），非整數一律當成「沒有」。
    _duration = duration if (isinstance(duration, int) and not isinstance(duration, bool)) else None
    runtime_tag = f"<runtime>{_duration}</runtime>" if _duration is not None else "<runtime></runtime>"
    director_tag = f"<director>{html.escape(director)}</director>" if director else "<director></director>"
    label_tag = f"<label>{html.escape(label)}</label>"
    # 63c-5（CD-63c-10）：metatube summary→<plot>，rating×2→<rating>（0-10 Jellyfin scale，
    # 僅有值才寫），<mpaa>JP-18+ 無條件寫（所有 JAV 共通）。rating_line 含 \n + 2-space 縮排，
    # 空時不留空行（embedded 在 <plot> 之前）。
    rating_line = f"  <rating>{rating * 2:.1f}</rating>\n" if (isinstance(rating, (int, float)) and not isinstance(rating, bool) and rating > 0) else ""

    plot_block = _plot_block(summary, original_summary)
    nfo_content = f'''<?xml version="1.0" encoding="utf-8"?>
<movie>
  <title>{html.escape(display_title)}</title>
  <originaltitle>{html.escape(original_title)}</originaltitle>
  {set_tag}
  <studio>{html.escape(maker)}</studio>
  {label_tag}
  <year>{html.escape(year)}</year>
  <premiered>{html.escape(date)}</premiered>
{rating_line}  {plot_block}
  <mpaa>{html.escape(mpaa)}</mpaa>
  {runtime_tag}
  {director_tag}
  <poster>{poster_tag}</poster>
  <thumb>{fanart_tag}</thumb>
  <fanart>{fanart_tag}</fanart>
'''
    if not write_poster:
        nfo_content = nfo_content.replace('  <poster>' + poster_tag + '</poster>\n', '')
    if not write_fanart:
        nfo_content = nfo_content.replace('  <thumb>' + fanart_tag + '</thumb>\n  <fanart>' + fanart_tag + '</fanart>\n', '')

    # 演員
    for actor in actors:
        nfo_content += f'''  <actor>
    <name>{html.escape(actor)}</name>
    <role></role>
  </actor>
'''

    # 標籤
    for tag in tags:
        nfo_content += f'  <tag>{html.escape(tag)}</tag>\n'

    if has_subtitle and not any(t.strip() == '中文字幕' for t in tags):
        nfo_content += '  <tag>中文字幕</tag>\n'

    if has_vr and not any(t.strip().lower() == 'vr' for t in tags):
        nfo_content += '  <tag>VR</tag>\n'

    # 用戶自訂標籤（獨立於 scraper tags，其他平台忽略）
    for ut in user_tags:
        nfo_content += f'  <user_tag>{html.escape(ut)}</user_tag>\n'

    # Genre
    for tag in tags:
        nfo_content += f'  <genre>{html.escape(tag)}</genre>\n'

    if has_subtitle and not any(t.strip() == '中文字幕' for t in tags):
        nfo_content += '  <genre>中文字幕</genre>\n'

    if has_vr and not any(t.strip().lower() == 'vr' for t in tags):
        nfo_content += '  <genre>VR</genre>\n'

    # T3：F3 五欄位區塊（僅 external_manager != "off" 時輸出）
    # 注意：這會造成 NFO 內同時有兩個 default="true" 的 uniqueid（home + num）。
    # POC 實證 Jellyfin 容忍（兩個 ProviderId 都正確讀到），故意保留 home 行不動。
    if external_manager != 'off':
        external_block = (
            f'  <lockdata>true</lockdata>\n'
            f'  <uniqueid type="num" default="true">{html.escape(number)}</uniqueid>\n'
            f'  <sorttitle>{html.escape(display_title)}</sorttitle>\n'
            f'  <country>Japan</country>\n'
            f'  <language>ja</language>\n'
        )
    else:
        external_block = ''

    title_record_block = ''
    if nfo_title_format != '[{num}]{title}':
        title_record_block = (
            f'  <openaver_title_record>\n'
            f'    <written>{html.escape(display_title)}</written>\n'
            f'    <body>{html.escape(_t)}</body>\n'
            f'  </openaver_title_record>\n'
        )

    nfo_content += f'''  <num>{html.escape(number)}</num>
  <release>{html.escape(date)}</release>
  <cover></cover>
  <website>{html.escape(url)}</website>
{external_block}  <uniqueid type="home" default="true">{html.escape(number)}</uniqueid>
{title_record_block}</movie>'''

    return _land_nfo(output_path, nfo_content, strict)


def _land_nfo(path, content, strict):
    if strict:
        with artifact_write(path, "nfo", mode="w", encoding="utf-8") as f:
            f.write(content)
        return True
    output_path, nfo_content = path, content
    try:
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(nfo_content)
        return True
    except Exception as e:
        logger.error(f"[!] 生成 NFO 失敗: {e}")
        return False


def find_subtitle_files(video_path: str) -> List[str]:
    """
    找出與影片同名的字幕檔（.srt/.ass/.ssa）。

    匹配規則：
    - {stem}.srt / {stem}.ass / {stem}.ssa  （完全同名）
    - {stem}.*.srt / {stem}.*.ass / {stem}.*.ssa  （帶語言後綴，如 .cht.srt）

    不匹配：
    - 不同名字幕（bbb.srt）
    - 底線分隔（aaa_chs.srt）

    Args:
        video_path: 影片完整路徑

    Returns:
        符合規則的字幕路徑列表（影片不存在時回傳空列表）
    """
    p = Path(video_path)
    if not p.parent.exists():
        return []

    stem_dot = p.stem.casefold() + '.'
    names = []
    other_prefixes = []
    try:
        for entry in os.scandir(p.parent):
            names.append(entry.name)
            other_stem, other_ext = os.path.splitext(entry.name)
            if other_ext.lower() in DEFAULT_VIDEO_EXTENSIONS and other_stem.casefold().startswith(stem_dot):
                other_prefixes.append(other_stem.casefold() + '.')
    except OSError:
        return []

    # 副檔名不分大小寫；主幹比對走 normcase（Windows 不分大小寫、其他分）
    stem = os.path.normcase(p.stem)
    results = []
    for name in names:
        root, ext = os.path.splitext(name)
        if ext.lower() not in ('.srt', '.ass', '.ssa'):
            continue
        root = os.path.normcase(root)
        if root != stem:
            # 帶語言後綴（aaa.cht.srt）；較長主幹的影片自己的字幕不搶
            if not root.startswith(stem + '.'):
                continue
            if other_prefixes and name.casefold().startswith(tuple(other_prefixes)):
                continue
        results.append(str(p.parent / name))
    return results


def _move_subtitles(subtitle_paths: List[str], video_stem: str, target_dir: str, filename_base: str) -> None:
    """逐個搬移字幕檔；目標已存在（含搶建）一律不覆蓋，失敗留原處並記 warning。"""
    for sub_path in subtitle_paths:
        sub_target = ''
        claimed = False
        try:
            sub_name = os.path.basename(sub_path)
            sub_suffix = sub_name[len(video_stem):]  # e.g. ".cht.srt" or ".srt"
            sub_target = os.path.join(target_dir, filename_base + sub_suffix)
            fd = os.open(sub_target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            claimed = True
            shutil.move(sub_path, sub_target)
        except FileExistsError:
            logger.warning(f"字幕目標已存在，保留原處 {sub_path} -> {sub_target}")
        except Exception as e:
            if claimed:
                _reclaim_placeholder(sub_path, sub_target)
                # 來源已被同時進行的另一次整理搬走時上面不會收回；空佔位檔留著會擋住之後的字幕
                try:
                    if not os.path.exists(sub_path) and os.path.getsize(sub_target) == 0:
                        os.unlink(sub_target)
                except OSError:
                    pass
            logger.warning(f"字幕搬移失敗 {sub_path}: {e}")


def _permission_error_message() -> str:
    """`os.makedirs` 因權限被拒時的錯誤訊息；Synology 版附加 DSM 操作指引（CD-159-11）。"""
    msg = '無法建立資料夾，請確認目標路徑的寫入權限'
    if is_synology():
        msg += '（' + DSM_PERMISSION_HINT + '）'
    elif is_headless_server():
        msg += '（' + LINUX_PERMISSION_HINT + '）'
    return msg


def _containment_error(candidate_fs_path: str, root_fs_path: str) -> Optional[str]:
    """
    整理流程的寫入錨點防線（CD-110b-8 抽出的小函式，供 organize_file 呼叫兩次）。

    包住 T3 的 is_fs_path_under_dir：candidate_fs_path／root_fs_path 原樣傳入，
    不得先 normalize_path()（正規化疊加，BE-PATH-01 #1）。

    Args:
        candidate_fs_path: 待檢查的寫入目標（target_dir 或 target_path），原生 FS path。
        root_fs_path: 允許範圍的根目錄（organize_file 的 original_dir），原生 FS path。

    Returns:
        None 表示在範圍內（放行）；否則回傳硬編碼繁中錯誤訊息，
        比照 organize_file 既有錯誤分支（result['error'] + return result，不 raise）。
    """
    if is_fs_path_under_dir(candidate_fs_path, root_fs_path):
        return None
    return '目標路徑超出允許範圍，請確認命名格式設定'


def _reclaim_placeholder(file_path: str, target_path: str) -> None:
    """
    搬移失敗時收回這次自己用 O_CREAT|O_EXCL 佔下的 0 KB 佔位檔（CD-181-3）。

    條件（兩個都成立才 unlink，寧可留空檔也不能刪錯）：來源影片仍在原路徑
    （還在 ＝ 沒搬走，target 不可能是唯一一份）、且 target 現為 0 bytes。
    回收自己的失敗一律吞掉，呼叫端會原樣重拋原本的搬移例外。
    """
    try:
        if os.path.exists(file_path):
            if os.path.getsize(target_path) == 0:
                os.unlink(target_path)
    except OSError:
        pass


def _borrowed_base(borrow, label: str, version_tail: str, original_ext: str) -> str:
    """照票的檔名：head＋自己的段號＋tail；只套 255 bytes，保住段號。"""
    sep = borrow.head[-1:] if borrow.head[-1:] in ('-', '_', '.', ' ') else ''
    head = borrow.head[:len(borrow.head) - len(sep)]
    protect = version_tail + sep + label + borrow.tail
    return _fit_utf8_bytes(head, 255 - len(original_ext.encode('utf-8')) - len(protect.encode('utf-8'))) + protect


def _assemble_filename_base(format_data: Dict[str, Any], filename_template: str, max_chars: int, original_ext: str, vr_tail: str, part_tail: str, version_tail: str = '', suffix_has_part: bool = False, part=None) -> str:
    """檔名組裝（含 vr／版本標記／part tail 與長度預算）。"""
    if part is not None and part.borrow is not None:
        return _borrowed_base(part.borrow, part.label, version_tail, original_ext)
    suffix = format_data.get('suffix', '')
    protect = ''  # 撞名重試補上的版本標記（連同其後的尾巴）：超長右截斷時不得被砍掉
    if suffix and '{suffix}' in filename_template:
        no_suffix_data = dict(format_data, suffix='')
        base_without_suffix = format_string(filename_template, no_suffix_data)
        reserve = len(vr_tail) + len(version_tail) + len(part_tail)
        base_budget = max(0, max_chars - len(suffix) - reserve)
        if base_budget == 0:
            filename_base = truncate_to_chars(suffix, max(0, max_chars - reserve))
        else:
            base_without_suffix = truncate_to_chars(base_without_suffix, base_budget)
            filename_base = base_without_suffix + version_tail + suffix
            if version_tail:
                protect = version_tail + suffix + vr_tail + part_tail
            version_tail = ''
    else:
        if version_tail:
            protect = version_tail + part_tail
        reserve = len(vr_tail) + len(version_tail) + len(part_tail)
        filename_base = format_string(filename_template, format_data)
        filename_base = truncate_to_chars(filename_base, max(0, max_chars - reserve))
    filename_base = filename_base + vr_tail
    filename_base = filename_base + version_tail + part_tail
    filename_base = truncate_to_chars(filename_base, max_chars)
    byte_budget = 255 - len(original_ext.encode('utf-8')) - extra_label_bytes(part)
    if not protect and part_tail:
        protect = part_tail
    elif not protect and suffix_has_part:
        protect = suffix + vr_tail
    protect_bytes = len(protect.encode('utf-8'))
    if protect and protect_bytes < byte_budget and filename_base.endswith(protect):
        head = _fit_utf8_bytes(filename_base[:-len(protect)], byte_budget - protect_bytes)
        return head + protect
    return _fit_utf8_bytes(filename_base, byte_budget)


def _version_tail(original_filename: str, filename_base: str) -> str:
    """原檔名命中標記但主幹沒有同 kind 的段，轉成版本尾。"""
    covered = set(marker_kinds_in_text(filename_base))
    out: List[str] = []
    for span in filename_marker_spans(original_filename):
        if span[:1] in "_.":
            piece = "-" + span[1:]
        elif span[:1] == "-":
            piece = span
        else:
            piece = "-" + span
        piece_kinds = marker_kinds_in_text(piece)
        if piece_kinds and piece_kinds <= covered:
            continue
        covered |= piece_kinds
        out.append(piece)
    return "".join(out)


def _read_nfo_tags(nfo_path: str) -> List[str]:
    """讀既有 NFO 的 genre／tag；不存在或解析失敗回空。"""
    try:
        return nfo_merged_tags(ET.fromstring(sanitize_nfo_bytes(Path(nfo_path).read_bytes())))
    except (OSError, ET.ParseError):
        return []


_UNREADABLE = "<unreadable>"


def _same_stem_others(target_dir: str, stem: str, file_path: str) -> List[str]:
    """同主幹的其他檔名（扣掉來源檔自身）。"""
    others: List[str] = []
    folded_stem = stem.casefold()
    try:
        for entry in os.scandir(target_dir):
            if os.path.join(target_dir, entry.name) == file_path:
                continue
            folded_name = entry.name.casefold()
            if os.path.splitext(folded_name)[0] == folded_stem or folded_name.startswith(folded_stem + '-') or folded_name.startswith(folded_stem + '.'):
                others.append(entry.name)
    except OSError:
        return [_UNREADABLE]
    return others


def _claim_target(file_path: str, target_dir: str, target_path: str, original_filename: str, original_ext: str, assemble: Callable[[str], str], extensions=DEFAULT_VIDEO_EXTENSIONS) -> Tuple[str, str, str]:
    """佔位＋撞名重試；回 (state, filename_base, target_path)。"""
    filename_base = os.path.splitext(os.path.basename(target_path))[0]
    try:
        fd = os.open(target_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        pass
    else:
        os.close(fd)
        return ('claimed', filename_base, target_path)
    new_kinds = filename_marker_kinds(original_filename)
    nfo_tags = _read_nfo_tags(os.path.splitext(target_path)[0] + '.nfo')
    existing_kinds = existing_marker_kinds(os.path.basename(target_path), nfo_tags)
    if new_kinds == existing_kinds:
        return ('duplicate', filename_base, target_path)
    version_tail = _version_tail(original_filename, filename_base)
    if not version_tail:
        return ('duplicate', filename_base, target_path)
    new_base = assemble(version_tail)
    new_target = os.path.join(target_dir, new_base + original_ext)
    others = _same_stem_others(target_dir, new_base, file_path)
    if new_target == file_path:
        # 列不出內容＝不知道有沒有別部共用，當成有
        if others == [_UNREADABLE] or [name for name in others if os.path.splitext(name)[1].lower() in extensions]:
            return ('duplicate', new_base, new_target)
        return ('in_place', new_base, new_target)
    if others:
        return ('duplicate', new_base, new_target)
    try:
        fd = os.open(new_target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return ('duplicate', new_base, new_target)
    os.close(fd)
    return ('claimed', new_base, new_target)


def _acquire_cover(base_stem: str, ext_mode: str, metadata: Dict[str, Any],
                   uploaded_cover: Optional[str]) -> Optional[str]:
    """
    取得封面並落地到影片旁（檔名跟隨影片命名）；回封面實際路徑，沒有封面或失敗回 None。

    uploaded_cover 是伺服器端暫存檔路徑（由 router 層驗過 token 後解析出來，不經 client
    可控的 metadata）；有值就複製、不下載。複製失敗與下載失敗同形：回 None，整理仍成功。
    """
    if uploaded_cover:
        cover_path = resolve_cover_target(base_stem, ext_mode)
        try:
            with open(uploaded_cover, "rb") as f:
                _land_image(cover_path, f.read())
        except Exception:
            logger.warning("上傳封面複製失敗 %s", uploaded_cover, exc_info=True)
            return None
        return cover_path
    # 下載封面（檔名跟隨影片命名）
    img_url = metadata.get('cover', '')
    if not img_url:
        return None
    cover_path = resolve_cover_target(base_stem, ext_mode)
    data = cover_prefetch.take(img_url, REQUEST_TIMEOUT)
    if data is not None:
        try:
            _land_image(cover_path, data)
            logger.info("[cover-prefetch] hit")
            return cover_path
        except OSError as e:
            # 影片已搬走，寫入失敗要往下走現場下載，避免整理失敗且沒有 NFO
            logger.warning("[!] 預抓封面寫入失敗，改走現場下載: %s", e)
    # CD-126-3（owner 2026-08-23 裁決納入）：原址優先，取不到才退 metatube 代理。
    # 後端重刮與前端整理（`buildOrganizeMetadata()`）**兩條都有值**——Codex PR
    # review P2-1 之後前端不再剝除 preview 欄位。113c-T3b 的不變式是「代理網址
    # 不落磁碟」，剝除只是當時採用的手段；改由 TestT6PreviewNotPersisted 直接
    # 斷言 NFO／new_folder 下所有文字檔都不含代理 URL 來守。
    # 讀不到（非 metatube 來源）就跟今天完全一樣，不需要 if-else 去分辨來源。
    preview_cover = metadata.get('preview_cover_url') or ''
    cover_ok = (
        download_image(img_url, cover_path, fallback_url=preview_cover)
        if preview_cover
        else download_image(img_url, cover_path)
    )
    return cover_path if cover_ok else None


def _download_organize_samples(target_path: str, metadata: Dict[str, Any], config: dict) -> None:
    if not (config.get('download_sample_images') and config.get('create_folder')):
        return
    sample_images = metadata.get('sample_images', [])
    if not sample_images:
        return

    try:
        app_config = load_config()
        path_mappings = app_config.get('gallery', {}).get('path_mappings', {})
        extensions = set(DEFAULT_VIDEO_EXTENSIONS) | get_video_extensions(app_config)
        repo = VideoRepository()
        check = check_disk_folder(repo, target_path, extensions, path_mappings)
        if not check.ok:
            logger.info("資料夾非單卡（含別部片或認不出番號），跳過劇照下載: %s", target_path)
            return

        extrafanart_dir = os.path.join(os.path.dirname(target_path), 'extrafanart')
        os.makedirs(extrafanart_dir, exist_ok=True)
        # 逐張 index 配對（不用裸 zip，長度不等不得截斷下載張數）
        sample_previews = metadata.get('preview_sample_images') or []
        for i, url in enumerate(sample_images, 1):
            try:
                still_path = os.path.join(extrafanart_dir, f'fanart{i}.jpg')
                if os.path.exists(still_path):
                    continue
                pv = sample_previews[i - 1] if i - 1 < len(sample_previews) else ''
                if pv:
                    download_image(url, still_path, fallback_url=pv)
                else:
                    download_image(url, still_path)
            except Exception as e:
                logger.warning(f"extrafanart {i} 下載失敗: {e}")
        sync_sample_images(repo, check.rows, disk_sample_uris(extrafanart_dir, path_mappings))
    except Exception as e:
        logger.warning("整理劇照處理失敗，跳過下載 (%s): %s", target_path, e)


def organize_file(  # noqa: C901 — 整理主流程；Phase 2（110b）會在其中加 containment 防線，加的是「呼叫一個新的小函式」，不得讓本函式本身更複雜（見 plan-110b）
    file_path: str,
    metadata: Dict[str, Any],
    config: Dict[str, Any],
    uploaded_cover: Optional[str] = None
) -> Dict[str, Any]:
    """
    整理單個檔案

    Args:
        file_path: 原始檔案路徑
        metadata: 影片元數據 {number, title, actors, tags, date, maker, img, url}
        config: 設定 {create_folder, folder_format, filename_format, download_cover,
                      cover_filename, create_nfo, max_title_length, max_filename_length}

    Returns:
        {success, original_path, new_folder, new_filename, cover_path, nfo_path, error}
    """
    result = {
        'success': False,
        'original_path': file_path,
        'new_folder': None,
        'new_filename': None,
        'cover_path': None,
        'nfo_path': None,
        'error': None,
        'used_fallbacks': [],
        'reused_existing': False,
        'nfo_failed': False,
        'tags_not_saved': False,
    }

    # 轉換路徑為當前環境格式
    try:
        file_path = normalize_path(file_path)
    except ValueError:
        logger.exception("normalize_path 失敗")
        result['error'] = '路徑格式不支援，請確認路徑設定'
        return result

    if not os.path.exists(file_path):
        result['error'] = '檔案不存在'
        return result

    # 提取必要資訊
    number = metadata.get('number', '')
    if not number:
        result['error'] = '缺少番號'
        return result

    # 原始檔案資訊
    original_dir = os.path.dirname(file_path)
    original_ext = os.path.splitext(file_path)[1]
    original_filename = os.path.basename(file_path)

    # 外部管理器模式（單一來源，早偵測層；CD-72b-T5）
    ext_mode = config.get('external_manager', 'off')

    # 分段判斷（寫明段號、含糊寫法、第 1 段沒標，或照前段發的票）：要在 VR cluster 偵測之前，之後都用剝掉段號的 parse_name
    part = plan_part(file_path, number, metadata.get('duration'), config)
    parse_name = part.clean_name if part else original_filename

    # 偵測 VR cluster：供檔名組裝段與 NFO 呼叫使用，標題三段規則見 pick_filename_title
    vr_cluster = _detect_vr_cluster(parse_name)
    vr_tail = f'_{vr_cluster}' if vr_cluster else ''

    # 準備格式化資料
    actors = metadata.get('actors', [])

    # 標題優先順序：翻譯 > 檔名提取 > 日文原始
    original_title = metadata.get('title', '')  # 日文原始標題
    translated_title = metadata.get('translated_title', '')  # LLM 翻譯/優化的標題
    extracted_title = None if metadata.get('manual_entry') else pick_filename_title(parse_name, number, actors, metadata, config)

    # 決定最終使用的標題
    if translated_title:
        title = translated_title
        result['title_source'] = 'translated'
    elif extracted_title:
        title = extracted_title
        result['title_source'] = 'extracted'
        result['extracted_title'] = extracted_title
    else:
        title = original_title
        result['title_source'] = 'original'

    # FIX B：B2 標題決定段去前綴（CD-c7）
    # 勝出 title 若帶 [{number}]/{number} 前綴，迴圈剝盡至本體
    # → 檔名（format_data['title']）、NFO <title>、<sorttitle> 同時受惠
    # → 迴圈剝盡可修復舊 bug 寫進磁碟/DB 的 [ABC-123][ABC-123]Title 雙重堆疊
    if title:
        title = _strip_num_prefixes(title, number)
    title = borrowed_title(part, title)

    format_data = {
        'number': number,
        'title': truncate_title(title, config.get('max_title_length', 50)),
        'actors': actors,
        'maker': metadata.get('maker', ''),
        'date': metadata.get('date', ''),
    }

    # 偵測版本後綴；絕不 mutate config['suffix_keywords']
    suffix_keywords = config.get('suffix_keywords', [])
    detect_keywords = suffix_keywords_for(part, suffix_keywords, ext_mode)
    suffix = _detect_suffixes(part.suffix_name if part else original_filename, detect_keywords)
    format_data['suffix'] = suffix

    # 記錄哪些欄位實際用了 fallback（僅資料夾層級會觸發 fallback）
    used_fallbacks = []
    if config.get('create_folder', True):
        # 解析資料夾層級中實際使用的 placeholder
        layers = config.get('folder_layers', [])
        if not layers:
            old_format = config.get('folder_format', '{num}')
            layers = [p.strip() for p in old_format.replace('\\', '/').split('/') if p.strip()]
        folder_template = ' '.join(layers)  # 合併所有層級一次檢查

        if ('{actor}' in folder_template or '{actors}' in folder_template) and not format_data.get('actors'):
            used_fallbacks.append('女優')
        if '{maker}' in folder_template and not format_data.get('maker'):
            used_fallbacks.append('片商')
        date_val = format_data.get('date', '') or ''
        date_missing = (
            ('{date}' in folder_template and not date_val) or
            ('{year}' in folder_template and len(date_val) < 4) or
            ('{month}' in folder_template and len(date_val) < 7) or
            ('{day}' in folder_template and len(date_val) < 10)
        )
        if date_missing:
            used_fallbacks.append('日期')
        if '{title}' in folder_template and not format_data.get('title'):
            used_fallbacks.append('標題')

    # 字幕偵測：先看 metadata，再補檔案系統級偵測
    has_subtitle = metadata.get('has_subtitle')
    subtitle_files = find_subtitle_files(file_path)
    if has_subtitle is None:
        has_subtitle = check_subtitle(parse_name) or bool(subtitle_files)
    elif subtitle_files:
        has_subtitle = True  # sidecar 字幕存在 → 覆寫上游 False

    _base_tags = list(metadata.get('tags', []) or [])
    if has_subtitle:
        _base_tags.append('中文字幕')
    if vr_cluster is not None:
        _base_tags.append('VR')
    metadata['tags'] = effective_tags(parse_name, _base_tags)

    # 計算目標路徑
    if config.get('create_folder', True):
        # 優先使用新格式 folder_layers
        layers = config.get('folder_layers', [])
        if not layers:
            # 相容舊格式：folder_format 可能含 / 分隔
            old_format = config.get('folder_format', '{num}')
            layers = [p.strip() for p in old_format.replace('\\', '/').split('/') if p.strip()]

        # 過濾空值，分別格式化每層
        # 讀取設定，但上限 120 字符
        max_folder_chars = min(config.get('max_filename_length', 60), 120)
        path_parts = []
        for layer in layers[:3]:  # 限制最多 3 層
            if layer:
                folder_part = _strip_windows_trailing(_fit_utf8_bytes(truncate_to_chars(format_string(layer, format_data, use_fallback=True), max_folder_chars), 255))
                if folder_part:
                    path_parts.append(folder_part)

        target_dir = os.path.join(original_dir, *path_parts) if path_parts else original_dir
    else:
        target_dir = original_dir
    target_dir = borrowed_dir(part, target_dir, config.get('create_folder', True))

    # 計算新檔名（suffix 保護：先截斷 base，再接回 suffix）
    filename_template = config.get('filename_format', '{num} {title}')
    suffix_has_part = part is not None and '{suffix}' in filename_template and part.label in suffix
    part_tail = f'-{part.label}' if part and not suffix_has_part else ''
    max_filename_chars = min(config.get('max_filename_length', 60), 120)
    max_chars = max_filename_chars - len(original_ext)

    filename_base = _assemble_filename_base(format_data, filename_template, max_chars, original_ext, vr_tail, part_tail, suffix_has_part=suffix_has_part, part=part)

    new_filename = filename_base + original_ext
    target_path = os.path.join(target_dir, new_filename)

    try:
        # 建立資料夾
        if config.get('create_folder', True):
            containment_error = _containment_error(target_dir, original_dir)
            if containment_error:
                result['error'] = containment_error
                return result
            try:
                os.makedirs(target_dir, exist_ok=True)
            except PermissionError:
                result['error'] = _permission_error_message()
                return result
            result['new_folder'] = target_dir

        # 移動並重命名檔案
        moved_video = False
        if file_path != target_path:
            containment_error = _containment_error(target_path, original_dir)
            if containment_error:
                result['error'] = containment_error
                return result
        # 目的夾同主檔名的另一部（235d）：已有的檔一個都不蓋；原地整理也要問
        extensions = (set(DEFAULT_VIDEO_EXTENSIONS) | get_video_extensions({'scraper': config})) - {'.nfo'}
        try:
            shared = find_shared(file_path, target_path, extensions, number)
        except OSError:
            logger.warning("organize_file: 讀不到目的資料夾 %s", target_dir, exc_info=True)
            result['error'] = '讀不到目的資料夾的內容，影片沒有搬動。請確認權限或硬碟連線後再試'
            return result
        if shared and not shared.same_film:
            state = 'duplicate'  # 番號不同只是剛好同名：不佔位、不搬、不寫
        elif file_path == target_path:
            state = 'in_place'
        else:
            state, filename_base, target_path = _claim_target(
                file_path, target_dir, target_path, parse_name, original_ext,
                lambda version_tail: _assemble_filename_base(format_data, filename_template, max_chars, original_ext, vr_tail, part_tail, version_tail, suffix_has_part=suffix_has_part, part=part), extensions)
        if state == 'duplicate':
            result['success'] = False
            result['duplicate'] = True
            result['duplicate_target'] = os.path.basename(target_path)
            return result
        if state == 'claimed':
            try:
                atomic_move(file_path, target_path)
            except Exception:
                _reclaim_placeholder(file_path, target_path)
                raise
            moved_video = True

        # 撞名後改掛版本標記的不算共用
        shared = shared if shared and shared.stem == filename_base else None
        if shared:
            result['shared_with'] = shared  # 呼叫端收尾用，回應前要 pop 掉

        # 搬移字幕檔（影片有搬移時才執行）
        if moved_video:
            _move_subtitles(subtitle_files, Path(file_path).stem, target_dir, filename_base)

        result['new_filename'] = target_path
        remember_part(part, file_path, target_path, target_dir, title, filename_base, number)

        base_stem = os.path.join(target_dir, filename_base)
        kept_cover = adopt_cover(shared, base_stem, ext_mode) if shared else None
        cover_path = kept_cover or _acquire_cover(base_stem, ext_mode, metadata, uploaded_cover)
        if cover_path:
            result['cover_path'] = cover_path
            result['cover_new'] = not kept_cover  # 沿用別部的那張不算這次寫的

        # 外部管理器模式：依 ext_mode 決定 poster/fanart 命名規則（ext_mode 已在早偵測層定義）
        # jellyfin/emby 與 kodi 均使用 stem 長格式（{stem}-poster.jpg / {stem}-fanart.jpg），
        # Kodi 在所有資料夾 layout 下均識別此命名，無需 per-folder 偵測。
        # 沿用既有封面時不產圖：補出的 -fanart 排在舊圖前面，之後更新片庫會換檔、重設裁切
        if ext_mode in STEM_IMAGE_MODES and result.get('cover_path') and not kept_cover:
            cover_jpg = result['cover_path']
            imgs = generate_jellyfin_images(
                cover_jpg, os.path.join(target_dir, filename_base),
                number=number, maker=metadata.get('maker', ''), only_missing=bool(shared),
            )
            if imgs.get('fanart_path'):
                result['fanart_path'] = imgs['fanart_path']
            if imgs.get('poster_path'):
                result['poster_path'] = imgs['poster_path']

        # 生成 NFO（檔名跟隨影片命名）
        nfo_path = os.path.join(target_dir, filename_base + '.nfo')
        tags = metadata.get('tags', [])
        user_tags = metadata.get('user_tags', [])
        if nfo_path != os.path.splitext(file_path)[0] + '.nfo':  # 目的地本來就有一份（影片移走、資料夾留著）
            from core.user_tags_write import read_sidecar_user_tags  # 頂層匯入會循環
            left = read_sidecar_user_tags(nfo_path)
            if left:
                user_tags = list(dict.fromkeys([*(user_tags if isinstance(user_tags, list) else []), *left]))
        plot, original_plot = resolve_plot_pair(metadata.get('_summary'), metadata.get('translated_summary'))
        image_args = nfo_image_args(base_stem) if shared else {
            'has_poster': bool(result.get('poster_path')), 'has_fanart': bool(result.get('fanart_path'))}
        keep_nfo = bool(shared) and os.path.lexists(nfo_path)  # 讀不出也不重寫
        result['reused_existing'] = keep_nfo or bool(kept_cover)
        if keep_nfo:
            shared.kept_nfo = True
            result['nfo_path'] = nfo_path
        elif generate_nfo(
            number=number,
            title=title,
            original_title=original_title,  # 日文原始標題
            actors=actors,
            tags=tags,
            user_tags=user_tags,
            date=metadata.get('date', ''),
            maker=metadata.get('maker', ''),
            url=metadata.get('url', ''),
            has_subtitle=has_subtitle,
            has_vr=(vr_cluster is not None),
            output_path=nfo_path,
            **image_args,
            director=metadata.get('director', ''),
            duration=metadata.get('duration'),
            series=metadata.get('series', ''),
            label=metadata.get('label', ''),
            # 63c-5：metadata 是 raw search_jav 結果 dict，summary/rating 走 _ 前綴 carrier
            # （兩條路徑現在都帶值；該剝除機制已於 0.15.16 退場）
            summary=plot, original_summary=original_plot, rating=metadata.get('_rating'),
            external_manager=ext_mode,
            nfo_title_format=config.get('nfo_title_format', '[{num}]{title}'),
        ):
            result['nfo_path'] = nfo_path
            if original_plot:
                logger.info(
                    "[organize] 簡介已寫入譯文 number=%s nfo=%s", number, nfo_path,
                )
            from core.actor_avatars import on_nfo_written
            on_nfo_written(nfo_path, config)
        else:
            result['nfo_failed'] = True

        _download_organize_samples(target_path, metadata, config)
        result['used_fallbacks'] = used_fallbacks
        result['success'] = True

    except Exception:
        logger.exception("organize_file 失敗: %s → %s", file_path, target_dir)
        result['error'] = '檔案整理失敗，請查看日誌'

    return result
