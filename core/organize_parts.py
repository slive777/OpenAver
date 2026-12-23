"""分段檔判斷與剝除：寫明段號（T1a）與含糊寫法／第 1 段沒標（T1b，CD-227c-2/4/5/6/10）。"""

from collections import OrderedDict, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
import os
import re
import threading
from typing import Optional, Tuple

from core.logger import get_logger
from core.media_probe import probe_file, resolution_tier
from core.multipart_group import _claim_phase, _media_ok, _number_key, _squeeze
from core.multipart_tokens import MULTIPART_TOKENS, _is_multipart_kw, strip_vr_tokens, vr_token_set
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
class PartBorrow:
    target_dir: str
    title: str
    head: str
    tail: str


@dataclass
class _PartGroup:
    target_dir: str
    title: str
    head: str
    tail: str
    prev_path: str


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
    group: Optional[object] = None
    borrow: Optional[PartBorrow] = None


@dataclass(frozen=True)
class _Ticket:
    size: int
    mtime: float
    number: str
    part: PartInfo
    group: _PartGroup


_TICKET_MAX = 2000
_TICKETS: OrderedDict = OrderedDict()
_TICKET_LOCK = threading.Lock()


def _ticket_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _split_at_label(filename_base: str, label: str) -> Optional[Tuple[str, str]]:
    i = filename_base.rfind(label)
    if i < 0:
        return None
    return (filename_base[:i], filename_base[i + len(label):])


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


def _neighbours(file_path: str, basename: str, number: str, config: dict):
    letter_m = re.search(r'[A-Za-z]+', number)
    letter_prefix = letter_m.group(0).lower() if letter_m else None
    last_num_re = re.compile(rf'(?<!\d)0*{int(re.findall(r"\d+", number)[-1])}(?!\d)')

    my_ext = os.path.splitext(basename)[1].lower()
    exts = get_video_extensions({'scraper': config}) | {my_ext}
    folder = os.path.dirname(file_path) or '.'
    out = []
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
            if not _same_number(number, extract_number(strip_explicit_part(name))):
                continue
            if not entry.is_file():
                continue
            out.append((name, entry.path, entry.stat()))
    return out


def _infer_part(file_path: str, basename: str, number: str, duration, config: dict) -> Optional[PartInfo]:
    if not number or not re.search(r'\d', number) or not _number_key(number):
        return None
    my_stat = os.stat(file_path)
    dur = duration if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0 else None
    self_row = _InferRow(file_path, my_stat.st_size, my_stat.st_mtime, dur)
    items = [(self_row, file_path, os.path.splitext(basename)[0])]
    for name, path, st in _neighbours(file_path, basename, number, config):
        row = _InferRow(path, st.st_size, st.st_mtime, dur)
        items.append((row, path, os.path.splitext(name)[0]))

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


def _part_from_name(basename: str, match) -> PartInfo:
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


def _match_explicit_peers(own: PartInfo, mine: str, explicit) -> list:
    for key_fn in (lambda s: s, _squeeze, lambda s: _squeeze(strip_vr_tokens(s))):
        mine_key = key_fn(mine)
        matched = [(info, stem, path, st) for info, stem, path, st in explicit if key_fn(stem) == mine_key]
        if not any(info.part_no != own.part_no for info, _stem, _path, _st in matched):
            continue
        stems_by_part = defaultdict(set)
        stems_by_part[own.part_no].add(mine)
        for info, stem, _path, _st in matched:
            stems_by_part[info.part_no].add(stem)
        if any(len(stems) > 1 for stems in stems_by_part.values()):
            return []
        vr_sets = {v for v in (vr_token_set(s) for s in (mine, *(stem for _, stem, _, _ in matched))) if v}
        if len(vr_sets) > 1:
            return []
        return [
            PartPeer(path=path, part_no=info.part_no, span=info.span, size=st.st_size, mtime=st.st_mtime)
            for info, _stem, path, st in matched
            if info.part_no != own.part_no
        ]
    return []


def _explicit_peers(file_path: str, basename: str, own: PartInfo, number: str, duration, config: dict) -> Tuple[PartPeer, ...]:
    if not number or not re.search(r'\d', number) or not _number_key(number):
        return ()
    mine = os.path.splitext(own.clean_name)[0]
    explicit = []
    plain = []

    for name, path, st in _neighbours(file_path, basename, number, config):
        match = _match_explicit_part(name)
        if match is not None:
            info = _part_from_name(name, match)
            explicit.append((info, os.path.splitext(info.clean_name)[0], path, st))
        else:
            plain.append((name, os.path.splitext(name)[0], path, st))

    peers = _match_explicit_peers(own, mine, explicit)

    for name, _stem, path, st in plain:
        inferred = _infer_part(path, name, number, duration, config)
        if (
            inferred is not None
            and inferred.part_no != own.part_no
            and os.path.splitext(inferred.clean_name)[0] == mine
            and any(p.path == file_path for p in inferred.peers)
            and not any(p.part_no == inferred.part_no for p in peers)
        ):
            peers.append(PartPeer(path=path, part_no=inferred.part_no, span=inferred.span, size=st.st_size, mtime=st.st_mtime))

    peers.sort(key=lambda p: (p.part_no, p.path))
    return tuple(peers)


def _lookup_ticket(file_path: str, number: str) -> Optional[PartInfo]:
    key = _ticket_key(file_path)
    with _TICKET_LOCK:
        ticket = _TICKETS.get(key)
    if ticket is None:
        return None
    st = os.stat(file_path)
    if (st.st_size, st.st_mtime) != (ticket.size, ticket.mtime):
        return None
    if not _same_number(ticket.number, number):
        return None
    with _TICKET_LOCK:
        group = ticket.group
        snap = (group.target_dir, group.title, group.head, group.tail)
        prev_path = group.prev_path
    borrow = PartBorrow(*snap) if os.path.exists(prev_path) else None
    return replace(ticket.part, group=ticket.group, borrow=borrow)


def _peer_part(peer: PartPeer) -> PartInfo:
    basename = os.path.basename(peer.path)
    match = _match_explicit_part(basename)
    if match is not None:
        return _part_from_name(basename, match)
    clean_name = basename if peer.span is None else strip_span(basename, peer.span)
    return PartInfo(
        label=f'part{peer.part_no}',
        part_no=peer.part_no,
        span=peer.span,
        verbatim=False,
        clean_name=clean_name,
        suffix_name=clean_name,
    )


def _write_tickets(
    part: Optional[PartInfo],
    source_path: str,
    target_path: str,
    target_dir: str,
    title: str,
    filename_base: str,
    number: str,
) -> None:
    with _TICKET_LOCK:
        _TICKETS.pop(_ticket_key(source_path), None)
        if part is None:
            return
        split = _split_at_label(filename_base, part.label)
        group = part.group
        if group is not None:
            if part.borrow is None:
                if split is None:
                    return
                group.target_dir, group.title, group.head, group.tail = target_dir, title, *split
            group.prev_path = target_path
            return
        if split is None or not part.peers:
            return
        candidates = []
        for peer in part.peers:
            if peer.part_no == part.part_no:
                continue
            key = _ticket_key(peer.path)
            existing = _TICKETS.get(key)
            prev_path = None
            if existing is not None and (existing.size, existing.mtime) == (peer.size, peer.mtime):
                prev_path = existing.group.prev_path
            candidates.append((peer, key, existing, prev_path))

    keep_keys = {
        key
        for _peer, key, existing, prev_path in candidates
        if existing is not None and prev_path is not None and os.path.exists(prev_path)
    }

    with _TICKET_LOCK:
        new_group = _PartGroup(target_dir=target_dir, title=title, head=split[0], tail=split[1], prev_path=target_path)
        for peer, key, existing, _prev_path in candidates:
            if key in keep_keys and _TICKETS.get(key) is existing:
                continue
            _TICKETS.pop(key, None)
            _TICKETS[key] = _Ticket(
                size=peer.size,
                mtime=peer.mtime,
                number=number,
                part=_peer_part(peer),
                group=new_group,
            )
        while len(_TICKETS) > _TICKET_MAX:
            _TICKETS.popitem(last=False)


def remember_part(
    part: Optional[PartInfo],
    source_path: str,
    target_path: str,
    target_dir: str,
    title: str,
    filename_base: str,
    number: str,
) -> None:
    try:
        _write_tickets(part, source_path, target_path, target_dir, title, filename_base, number)
    except Exception as e:  # I7：發票失敗不得讓整理失敗
        logger.warning("organize_parts: write tickets failed for %s: %s", source_path, e)


def extra_label_bytes(part: Optional[PartInfo]) -> int:
    """第一段組檔名時，為同組較長段號預留的位元組差額；無 peers 或照票時回 0。"""
    if part is None or part.borrow is not None or not part.peers:
        return 0
    own_len = len(part.label.encode('utf-8'))
    return max(0, max(len(_peer_part(p).label.encode('utf-8')) for p in part.peers) - own_len)


def borrowed_dir(part: Optional[PartInfo], target_dir: str, create_folder: bool) -> str:
    if create_folder and part is not None and part.borrow is not None:
        return part.borrow.target_dir
    return target_dir


def borrowed_title(part: Optional[PartInfo], title: str) -> str:
    if part is not None and part.borrow is not None:
        return part.borrow.title
    return title


def plan_part(file_path: str, number: str, duration, config: dict) -> Optional[PartInfo]:
    """判斷寫明段號，否則推斷含糊寫法與第 1 段沒標。None＝非分段。"""
    try:
        hit = _lookup_ticket(file_path, number)
    except Exception as e:
        logger.warning("organize_parts: ticket lookup failed for %s: %s", file_path, e)
        hit = None
    if hit is not None:
        return hit

    basename = os.path.basename(file_path)
    match = _match_explicit_part(basename)
    if match is None:
        try:
            return _infer_part(file_path, basename, number, duration, config)
        except Exception as e:
            logger.warning("organize_parts: infer failed for %s: %s", file_path, e)
            return None

    own = _part_from_name(basename, match)
    try:
        peers = _explicit_peers(file_path, basename, own, number, duration, config)
    except Exception as e:
        logger.warning("organize_parts: explicit peers failed for %s: %s", file_path, e)
        return own
    return replace(own, peers=peers)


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
