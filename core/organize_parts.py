"""寫明段號的純字串判斷與剝除（TASK-227c-T1a，CD-227c-2/3/5/6）。"""

from dataclasses import dataclass
import os
import re
from typing import Optional, Tuple

from core.multipart_tokens import MULTIPART_TOKENS, _is_multipart_kw

_EXPLICIT_PART_RE = re.compile(
    r'(?<![A-Za-z0-9])(?:(cd|dvd|part|pt|disc|disk|r)(0?[1-9])|(part)([A-I]))(?=[-_.\s\[\]()]|$)',
    re.IGNORECASE,
)

_EXPLICIT_PART_KW_RE = re.compile(
    r'(?:cd|dvd|part|pt|disc|disk|r)0?[1-9]|part[a-i]',
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PartInfo:
    label: str              # 'cd1' / 'part2'，不含分隔符
    part_no: int            # 第幾段 1–9
    span: Tuple[int, int]   # 段號字樣在原檔名（basename）裡的 [start, end)，不含分隔符與括號
    verbatim: bool          # label 是否照原字樣
    clean_name: str         # 拿掉段號後的檔名（含副檔名）
    suffix_name: str        # 後綴偵測的輸入；寫明段號＝原檔名
    peers: Tuple[str, ...] = ()   # T1a 恆空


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
    """純字串判斷寫明段號；T1a 不用 number/duration/config。None＝非分段。"""
    del number, duration, config
    basename = os.path.basename(file_path)
    match = _match_explicit_part(basename)
    if match is None:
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
