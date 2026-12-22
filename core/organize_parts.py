"""分段檔判斷與剝除：寫明段號（T1a）與含糊寫法／第 1 段沒標（T1b，CD-227c-2/4/5/6/10）。"""

from dataclasses import dataclass
from functools import lru_cache
import os
import re
from typing import Optional, Tuple

from core.logger import get_logger
from core.media_probe import probe_file, resolution_tier
from core.multipart_group import _claim_phase, _media_ok, _number_key
from core.multipart_tokens import MULTIPART_TOKENS, _is_multipart_kw, strip_vr_tokens
from core.scrapers.utils import extract_number
from core.video_extensions import get_video_extensions, is_apple_double

logger = get_logger(__name__)

_NO_PROBE_EXTS = frozenset({'.strm', '.iso'})
_DATE_NUMBER_RE = re.compile(r'(\d{6})([-_])(\d{2,3})')

_EXPLICIT_PART_RE = re.compile(
    r'(?<![A-Za-z0-9])(?:(cd|dvd|part|pt|disc|disk|r)(0?[1-9])|(part)([A-I]))(?=[-_.\s\[\]()]|$)',
    re.IGNORECASE,
)

_EXPLICIT_PART_KW_RE = re.compile(
    r'(?:cd|dvd|part|pt|disc|disk|r)0?[1-9]|part[a-i]',
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PartPeer:
    path: str                          # 同組其他檔
    part_no: int
    span: Optional[Tuple[int, int]]    # 在它自己 basename 裡；第 1 段沒標＝None
    size: int                          # 判斷當下
    mtime: float                       # st_mtime，判斷當下


@dataclass(frozen=True)
class PartInfo:
    label: str                          # 'cd1' / 'part2'，不含分隔符
    part_no: int                        # 第幾段 1–9
    span: Optional[Tuple[int, int]]     # 段號字樣在原檔名（basename）裡的 [start, end)，不含分隔符與括號；第 1 段沒標＝None
    verbatim: bool                      # label 是否照原字樣
    clean_name: str                     # 拿掉段號後的檔名（含副檔名）
    suffix_name: str                    # 後綴偵測的輸入；寫明段號＝原檔名
    peers: Tuple[PartPeer, ...] = ()    # 依段號排，不含自己
    first_unmarked: bool = False
    vr_pass: bool = False


class _ProbeUnavailable(Exception):
    """讀影片失敗時丟出，讓 lru_cache 不快取失敗結果。"""


@dataclass(frozen=True)
class _ProbeInfo:
    is_ok_current: bool
    media_width: Optional[int]
    media_height: Optional[int]
    media_duration_ms: Optional[int]


@lru_cache(maxsize=512)
def _probe_cached(path: str, size: int, mtime: float) -> _ProbeInfo:
    del size, mtime
    r = probe_file(path)
    if r is None or r.status != 'ok':
        raise _ProbeUnavailable()
    return _ProbeInfo(
        is_ok_current=True,
        media_width=r.width,
        media_height=r.height,
        media_duration_ms=r.duration_ms,
    )


class _InferRow:
    __slots__ = ('path', 'size', 'mtime', 'duration', '_probe_loaded', '_probe_value')

    def __init__(self, path: str, size: int, mtime: float, duration: Optional[int]):
        self.path = path
        self.size = size
        self.mtime = mtime
        self.duration = duration
        self._probe_loaded = False
        self._probe_value: Optional[_ProbeInfo] = None

    @property
    def probe(self) -> Optional[_ProbeInfo]:
        if self._probe_loaded:
            return self._probe_value
        self._probe_loaded = True
        if os.path.splitext(self.path)[1].lower() in _NO_PROBE_EXTS:
            return None
        try:
            self._probe_value = _probe_cached(self.path, self.size, self.mtime)
        except _ProbeUnavailable:
            self._probe_value = None
        except Exception as e:
            logger.warning("organize_parts: probe failed for %s: %s", self.path, e)
            self._probe_value = None
        return self._probe_value


def _same_number(mine: str, other: Optional[str]) -> bool:
    key = _number_key(mine)
    if not key or _number_key(other) != key:
        return False
    a = _DATE_NUMBER_RE.fullmatch(mine.strip())
    b = _DATE_NUMBER_RE.fullmatch((other or '').strip())
    if a and b and a.group(2) != b.group(2):
        return False
    return True


def _accept_candidate(cand) -> bool:
    tiers, unknown = set(), False
    for row in cand.members:
        probe = row.probe
        tier = resolution_tier(probe.media_width, probe.media_height) if probe else None
        if tier is None:
            unknown = True
        else:
            tiers.add(tier)
    if len(tiers) > 1:
        return False
    if unknown:
        return not cand.first_unmarked
    return _media_ok(cand)


def _find_self_candidate(claimed, self_row):
    for cand in claimed:
        for idx, member in enumerate(cand.members):
            if member is self_row:
                return cand, idx
    return None, -1


def _infer_part(file_path: str, basename: str, number: str, duration, config: dict) -> Optional[PartInfo]:
    if not number or not re.search(r'\d', number) or not _number_key(number):
        return None
    letter_m = re.search(r'[A-Za-z]+', number)
    letter_prefix = letter_m.group(0).lower() if letter_m else None
    last_num_re = re.compile(rf'(?<!\d)0*{int(re.findall(r"\d+", number)[-1])}(?!\d)')

    my_ext = os.path.splitext(basename)[1].lower()
    exts = get_video_extensions({'scraper': config}) | {my_ext}
    folder = os.path.dirname(file_path) or '.'
    my_stat = os.stat(file_path)
    dur = duration if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0 else None
    self_row = _InferRow(file_path, my_stat.st_size, my_stat.st_mtime, dur)
    items = [(self_row, file_path, os.path.splitext(basename)[0])]

    with os.scandir(folder) as entries:
        for entry in entries:
            name = entry.name
            if name == basename or is_apple_double(name):
                continue
            if os.path.splitext(name)[1].lower() not in exts:
                continue
            if letter_prefix is not None and letter_prefix not in name.lower():
                continue
            if last_num_re.search(name) is None:
                continue
            if not _same_number(number, extract_number(name)):
                continue
            if not entry.is_file():
                continue
            st = entry.stat()
            row = _InferRow(entry.path, st.st_size, st.st_mtime, dur)
            items.append((row, entry.path, os.path.splitext(name)[0]))

    if len(items) < 2:
        return None

    claimed, left = _claim_phase(items, lambda s: s, False, _accept_candidate)
    cand, self_idx = _find_self_candidate(claimed, self_row)
    vr_pass = False
    if cand is None and len(left) >= 2:
        claimed2, _ = _claim_phase(left, strip_vr_tokens, True, _accept_candidate)
        cand, self_idx = _find_self_candidate(claimed2, self_row)
        if cand is not None:
            vr_pass = True
    if cand is None:
        return None

    part_no = self_idx + 1
    span = cand.spans[self_idx]
    clean_name = basename if span is None else strip_span(basename, span)
    peers = tuple(
        PartPeer(path=m.path, part_no=i + 1, span=cand.spans[i], size=m.size, mtime=m.mtime)
        for i, m in enumerate(cand.members)
        if i != self_idx
    )
    return PartInfo(
        label=f'part{part_no}',
        part_no=part_no,
        span=span,
        verbatim=False,
        clean_name=clean_name,
        suffix_name=clean_name,
        peers=peers,
        first_unmarked=cand.first_unmarked,
        vr_pass=vr_pass,
    )


def _match_explicit_part(filename: str):
    if not filename:
        return None
    stem = os.path.splitext(filename)[0]
    matches = list(_EXPLICIT_PART_RE.finditer(stem))
    if not matches:
        return None
    return matches[-1]


def strip_span(filename: str, span: Tuple[int, int]) -> str:
    """依序：① 若前後剛好一對 [] 或 () 一併拿掉；② 若前一字元是 -_. 空白/tab 拿掉一個；③ 其餘原樣接回。"""
    start, end = span
    if start > 0 and end < len(filename) and (filename[start - 1], filename[end]) in (('[', ']'), ('(', ')')):
        start -= 1
        end += 1
    if start > 0 and filename[start - 1] in '-_. \t':
        start -= 1
    return filename[:start] + filename[end:]


def strip_explicit_part(filename: str) -> str:
    """拿掉檔名中最後一個寫明段號；沒有寫明段號 → 原樣回傳。"""
    match = _match_explicit_part(filename)
    if match is None:
        return filename
    return strip_span(filename, match.span())


def plan_part(file_path: str, number: str, duration, config: dict) -> Optional[PartInfo]:
    """判斷寫明段號，否則推斷含糊寫法與第 1 段沒標。None＝非分段。"""
    basename = os.path.basename(file_path)
    match = _match_explicit_part(basename)
    if match is None:
        try:
            return _infer_part(file_path, basename, number, duration, config)
        except Exception as e:
            logger.warning("organize_parts: infer failed for %s: %s", file_path, e)
            return None

    span = match.span()
    if match.group(1) is not None:
        prefix = match.group(1).lower()
        num_str = match.group(2)
        part_no = int(num_str)
        verbatim = prefix in MULTIPART_TOKENS and len(num_str) == 1
        label = match.group(0).lower() if verbatim else f'part{part_no}'
    else:
        part_no = ord(match.group(4).upper()) - ord('A') + 1
        verbatim = False
        label = f'part{part_no}'

    clean_name = strip_span(basename, span)
    return PartInfo(
        label=label,
        part_no=part_no,
        span=span,
        verbatim=verbatim,
        clean_name=clean_name,
        suffix_name=basename,
    )


def suffix_keywords_for(part: Optional[PartInfo], keywords: list, ext_mode: str) -> list:
    """依分段狀態與外部管理器模式回傳要傳給 _detect_suffixes 的 keywords（絕不改動傳入的 list）。"""
    if part is None:
        if ext_mode != 'off':
            return [kw for kw in keywords if not _is_multipart_kw(kw)]
        return keywords

    out = []
    for kw in keywords:
        norm = kw.lower().strip().lstrip('-_. ')
        if _EXPLICIT_PART_KW_RE.fullmatch(norm):
            if ext_mode == 'off' and part.verbatim and norm == part.label:
                out.append(kw)
            continue
        out.append(kw)
    return out
