"""多段（multi-part）與 VR 投影 token 純字串原語（由 core/organizer.py 搬入，CD-227c-1）。

依賴方向：`core.organizer → core.organize_parts → core.multipart_tokens`；
`core.multipart_group` 直接從本模組 import，不再依賴 `core.organizer`。
"""

import os
import re
from typing import Optional, Tuple

# ---------------------------------------------------------------------------
# 多段（multi-part）token 偵測與剝除（CD-8 / plan-72b §1.4）
# ---------------------------------------------------------------------------

#: 支援的多段 token 前綴集合（全小寫）
MULTIPART_TOKENS: frozenset = frozenset({'cd', 'dvd', 'part', 'pt', 'disc'})

# 共用編譯正則：前後邊界皆檢查，數字限 1-9 且後不可再接數字
# - 前緣 (?<![A-Za-z0-9])：避免 apartment1 誤命中 part1
# - 後緣 (?=[-_.\s\[\]()]|$)：token 後須為分隔符 / bracket / 字串終點
_MULTIPART_RE = re.compile(
    r'(?<![A-Za-z0-9])(cd|dvd|part|pt|disc)([1-9])(?![0-9])(?=[-_.\s\[\]()]|$)',
    re.IGNORECASE,
)


def _detect_multipart_token(filename: str) -> Optional[Tuple[str, int]]:
    """
    偵測原始檔名中的多段 token（cd/dvd/part/pt/disc 後接 1-9）。

    Args:
        filename: 原始檔名（含副檔名，如 ``MIRD-151-cd1.mkv``）。

    Returns:
        ``(raw_token_lower, part_number)`` — 如 ``("cd1", 1)``；無匹配回 ``None``。
        多個匹配時取 stem 中位置最靠後者（避免標題中段巧合字串蓋過尾端 token）。
    """
    if not filename:
        return None
    stem = os.path.splitext(filename)[0]
    lower_stem = stem.lower()
    matches = list(_MULTIPART_RE.finditer(lower_stem))
    if not matches:
        return None
    # 取最靠後（span 最大 start）的匹配
    last = matches[-1]
    prefix = last.group(1).lower()
    digit = int(last.group(2))
    return (f'{prefix}{digit}', digit)


def _strip_part_token(stem: str) -> str:
    """
    從已去副檔名的 stem 剝除最靠後的多段 token（含其前導分隔符）。

    與 ``_detect_multipart_token`` 共用同一套邊界正則，確保契約一致。

    Args:
        stem: 已去副檔名的字串（如 ``MIRD-151-cd1``）。

    Returns:
        剝除多段 token 及其前導分隔符後的 stem；無 token 時原樣回傳（no-op）。
        保留 base 段原始大小寫。
    """
    if not stem:
        return stem
    lower_stem = stem.lower()
    matches = list(_MULTIPART_RE.finditer(lower_stem))
    if not matches:
        return stem
    last = matches[-1]
    token_start = last.start()  # token 本體在 lower_stem 的起始位置
    token_end = last.end()      # 不含後緣 lookahead（lookahead 不消耗）
    # 若 token 前有分隔符，一併剝除（[-_.\s\[(]）
    if token_start > 0 and stem[token_start - 1] in '-_. \t([':
        strip_from = token_start - 1
    else:
        strip_from = token_start
    return stem[:strip_from] + stem[token_end:]


def _is_multipart_kw(kw: str) -> bool:
    """
    判斷一個 suffix keyword 是否為多段 token（cd/dvd/part/pt/disc 後接 1-9）。

    外部模式下用來濾掉 suffix_keywords 中的多段 token，避免與 part_tail 雙寫。
    複用 `_MULTIPART_RE` 與 `MULTIPART_TOKENS`，確保契約與 `_detect_multipart_token` 一致。

    Args:
        kw: suffix keyword，如 ``'-cd1'``、``'_uc'``、``'-4k'``。

    Returns:
        True 若 keyword 是多段 token（strip 前導分隔符後 fullmatch）；否則 False。
        ``'-cd1'`` / ``'-dvd1'`` / ``'part2'`` → True；``'-4k'`` / ``'_uc'`` → False。
    """
    if not kw:
        return False
    # strip 前導分隔符（keyword 慣例帶 -/_/.，也允許無前綴如 'cd1'）
    stripped = kw.lstrip('-_. ')
    if not stripped:
        return False
    # fullmatch：整個 stripped 字串必須是 (prefix)(1-9)，且後不再接數字
    # 與 _MULTIPART_RE 用同一 MULTIPART_TOKENS 集合、同一數字規則（1-9，不含 cd10+）
    m = re.fullmatch(r'(cd|dvd|part|pt|disc)([1-9])', stripped, re.IGNORECASE)
    return m is not None


_VR_UNIQUE: frozenset = frozenset({
    'mkx200', 'mkx220', 'vrca220', 'rf52', 'fisheye190', 'fisheye',
    'f180', '180f', '180x180', 'eac360', '360eac', 'mono180', '180mono',
    'mono360', '360mono', '3dh', '3dv', 'lrf', 'sbsf', 'fsbs', 'hsbs',
    'tbf', 'ftab', 'htab',
})

_VR_AMBIGUOUS: frozenset = frozenset({
    '180', '360', 'sbs', 'lr', 'rl', 'tb', 'bt', 'ou',
})

_VR_ALL_TOKENS: frozenset = _VR_UNIQUE | _VR_AMBIGUOUS


def strip_vr_tokens(stem: str) -> str:
    """移除檔名 stem 中的 VR 投影標記（不要求共現），供分段推斷 Phase B2 比對用（CD-226b-13）。"""
    return re.sub(
        r'[^_.\-\s\[\]()]+',
        lambda m: '' if m.group().lower() in _VR_ALL_TOKENS else m.group(),
        stem,
    )


def vr_token_set(stem: str) -> frozenset:
    """回傳檔名 stem 中命中的 VR 投影標記集合（全小寫，不分大小寫）。"""
    return frozenset(
        m.group().lower()
        for m in re.finditer(r'[^_.\-\s\[\]()]+', stem)
        if m.group().lower() in _VR_ALL_TOKENS
    )
