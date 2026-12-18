"""從 mp4／mov／m4v 的 moov 讀出影片軌關鍵影格播放秒數（TASK-223-T3a）。

只掃頂層 box 標頭找 ``moov``（不讀 ``mdat``）；時間＝
(DTS + ctts 位移 − elst 第一個非空 edit 的 media_time)／mdhd timescale。
失敗一律回 ``None``（前端退回一般跳轉），不丟例外。
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

from core.logger import get_logger

logger = get_logger(__name__)

MOOV_MAX = 64 * 1024 * 1024


def read_keyframes(path) -> list[float] | None:
    """回傳第一條 vide 軌關鍵影格秒數（遞增、毫秒精度）；無法解析則 ``None``。"""
    try:
        return _read_keyframes(path)
    except Exception:
        logger.debug("mp4 keyframes parse failed: %s", path, exc_info=True)
        return None


def _read_keyframes(path) -> list[float] | None:
    path = Path(path)
    moov = _load_moov(path)
    if moov is None:
        return None

    root = next(_boxes(moov, 0, len(moov)))[1:]
    for _t, a, z in _boxes(moov, *root):
        if _t != b"trak":
            continue
        hd = _find(moov, (a, z), b"mdia", b"hdlr")
        if not hd or moov[hd[0] + 8 : hd[0] + 12] != b"vide":
            continue

        md = _find(moov, (a, z), b"mdia", b"mdhd")
        if not md:
            return None
        scale = _u32(moov, md[0] + (20 if moov[md[0]] else 12))
        if scale == 0:
            return None

        stbl = _find(moov, (a, z), b"mdia", b"minf", b"stbl")
        if not stbl:
            return None
        ss = _find(moov, stbl, b"stss")
        tt = _find(moov, stbl, b"stts")
        ct = _find(moov, stbl, b"ctts")
        if not ss or not tt:
            return None

        want = _read_stss(moov, ss)
        if want is None or not want:
            return None

        dts = _lookup(moov, tt, want, cumulative=True)
        if dts is None:
            return None
        if ct:
            off = _lookup(moov, ct, want, cumulative=False)
            if off is None:
                return None
        else:
            off = [0] * len(dts)

        start = 0
        el = _find(moov, (a, z), b"edts", b"elst")
        if el:
            version = moov[el[0]]
            entry_count = _u32(moov, el[0] + 4)
            o = el[0] + 8
            entry_size = 20 if version else 12
            if o + entry_size * entry_count > el[1]:
                return None
            for _ in range(entry_count):
                if version:
                    media_time = struct.unpack(">q", moov[o + 8 : o + 16])[0]
                else:
                    media_time = struct.unpack(">i", moov[o + 4 : o + 8])[0]
                if media_time >= 0:
                    start = media_time
                    break
                o += entry_size

        return [round((d + c - start) / scale, 3) for d, c in zip(dts, off, strict=True)]

    return None


def _load_moov(path: Path) -> bytes | None:
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        p = 0
        while p < size:
            f.seek(p)
            hdr = f.read(8)
            if len(hdr) < 8:
                return None
            n, t = struct.unpack(">I4s", hdr)
            h = 8
            if n == 1:
                more = f.read(8)
                if len(more) < 8:
                    return None
                n = struct.unpack(">Q", more)[0]
                h = 16
            if n < h:
                return None
            if t == b"moov":
                if n > MOOV_MAX:
                    return None
                f.seek(p)
                data = f.read(n)
                if len(data) < n:
                    return None
                return data
            p += n
    return None


def _boxes(buf: bytes, start: int, end: int):
    p = start
    while p + 8 <= end:
        n, t = struct.unpack(">I4s", buf[p : p + 8])
        h = 8
        if n == 1:
            if p + 16 > end:
                return
            n = struct.unpack(">Q", buf[p + 8 : p + 16])[0]
            h = 16
        if n < h or p + n > end:
            return
        yield t, p + h, p + n
        p += n


def _find(buf: bytes, rng, *names):
    for name in names:
        rng = next(((a, z) for t, a, z in _boxes(buf, *rng) if t == name), None)
        if rng is None:
            return None
    return rng


def _u32(buf: bytes, off: int) -> int:
    return struct.unpack(">I", buf[off : off + 4])[0]


def _read_stss(buf: bytes, ss) -> list[int] | None:
    count = _u32(buf, ss[0] + 4)
    payload = ss[0] + 8
    if payload + 4 * count > ss[1]:
        return None
    return list(struct.unpack(f">{count}I", buf[payload : payload + 4 * count]))


def _lookup(buf: bytes, box, want: list[int], cumulative: bool) -> list[int] | None:
    """依樣本編號（1 起算、遞增）取 stts 累計時間或 ctts 位移；不展開整表。"""
    count = _u32(buf, box[0] + 4)
    base_off = box[0] + 8
    if base_off + 8 * count > box[1]:
        return None
    if count < 1:
        return None

    out: list[int] = []
    i = 0
    first = 1
    base = 0
    n = _u32(buf, base_off)
    val = _u32(buf, base_off + 4)
    for w in want:
        while w >= first + n:
            base += n * val
            first += n
            i += 1
            if i >= count:
                return None
            n = _u32(buf, base_off + 8 * i)
            val = _u32(buf, base_off + 8 * i + 4)
        if w < first:
            return None
        out.append(base + (w - first) * val if cumulative else val)
    return out
