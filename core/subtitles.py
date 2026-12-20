"""字幕來源核心：配對、解碼、SRT→VTT、限量讀檔（TASK-225a-T1，純函式模組）。

設計約束：
- 純函式，無 class（NamedTuple 除外）、不 import web、不 import config。
- 不用 glob，以 os.scandir 掃描影片所在資料夾。
- decode_subtitle_bytes / srt_to_vtt 永遠回 str、不丟例外（INV-A2）。
"""
import os
import re
from typing import NamedTuple

from charset_normalizer import from_bytes

MAX_SUBTITLE_BYTES = 2 * 1024 * 1024

_ENCODING_MAP = {
    "big5": "cp950",
    "big5hkscs": "cp950",
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "gb18030": "gb18030",
    "shift_jis": "cp932",
    "shift_jisx0213": "cp932",
    "shift_jis_2004": "cp932",
    "cp932": "cp932",
    "utf_8": "utf-8",
    "utf_16": "utf-16",
}

_TAG_RE = re.compile(r"</?[A-Za-z][^>\n]{0,200}>|\{\\[^}\n]{0,200}\}")
_EOL_RE = re.compile(r"\r+(\n?)")
_TIMING_RE = re.compile(
    r"^\s*(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\s*-->\s*"
    r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})\b(?:\s+.*)?$"
)


class SubtitleEntry(NamedTuple):
    tail: str
    fs_path: str


def _sort_key(e: SubtitleEntry):
    return (e.tail.lower() != ".srt", e.tail.lower(), e.tail)


def subtitle_label(tail: str) -> str:
    if tail.lower() == ".srt":
        return ".srt"
    if tail.lower().endswith(".srt"):
        return tail[:-4]
    return tail


def _is_regular_file(entry: os.DirEntry) -> bool:
    try:
        return entry.is_file(follow_symlinks=False)
    except OSError:
        return False


def list_srt_for_video(video_fs_path: str) -> list[SubtitleEntry]:
    """找出影片旁可用的 .srt 字幕並排序；scandir 的 OSError 直接往外丟。"""
    folder = os.path.dirname(video_fs_path)
    stem = os.path.splitext(os.path.basename(video_fs_path))[0]
    entries: list[SubtitleEntry] = []
    with os.scandir(folder) as it:
        for entry in it:
            name = entry.name
            if len(name) <= len(stem) or name[:len(stem)].lower() != stem.lower():
                continue
            tail = name[len(stem):]
            if not tail.startswith(".") or not tail.lower().endswith(".srt"):
                continue
            if not _is_regular_file(entry):
                continue
            try:
                name.encode("utf-8")
            except UnicodeEncodeError:
                continue
            entries.append(SubtitleEntry(tail=tail, fs_path=os.path.join(folder, name)))
    return sorted(entries, key=_sort_key)


def _try_decode(data: bytes, encoding: str) -> str | None:
    try:
        return data.decode(encoding)
    except (UnicodeDecodeError, LookupError):
        return None


def decode_subtitle_bytes(data: bytes) -> str:
    """依 BOM → UTF-8 → 偵測映射 → 偵測原名 → UTF-8 壞字替換解碼。"""
    for bom, codec in (
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
        (b"\xef\xbb\xbf", "utf-8-sig"),
    ):
        if data.startswith(bom):
            text = _try_decode(data, codec)
            if text is not None:
                return text
    text = _try_decode(data, "utf-8")
    if text is not None:
        return text
    best = from_bytes(data).best()
    if best is not None:
        normalized = best.encoding.lower().replace("-", "_")
        codec = _ENCODING_MAP.get(normalized, best.encoding)
        text = _try_decode(data, codec)
        if text is not None:
            return text
        text = _try_decode(data, best.encoding)
        if text is not None:
            return text
    return data.decode("utf-8", errors="replace")


def _format_timestamp(hours: str, minutes: str, seconds: str, millis: str) -> str:
    return (
        f"{hours.lstrip('0').zfill(2)}:{minutes.zfill(2)}:"
        f"{seconds.zfill(2)}.{millis.ljust(3, '0')}"
    )


def _parse_timing(line: str) -> str | None:
    match = _TIMING_RE.match(line)
    if match is None:
        return None
    h1, m1, s1, f1, h2, m2, s2, f2 = match.groups()
    return f"{_format_timestamp(h1, m1, s1, f1)} --> {_format_timestamp(h2, m2, s2, f2)}"


def _clean_text_line(line: str) -> str:
    cleaned = _TAG_RE.sub("", line)
    cleaned = cleaned.replace("-->", "->")
    return cleaned.replace("&", "&amp;").replace("<", "&lt;")


def _finish_cue(timing: str | None, raw_lines: list[str], *, drop_index: bool) -> str | None:
    if timing is None:
        return None
    if drop_index and raw_lines and raw_lines[-1].strip().isdigit():
        raw_lines = raw_lines[:-1]
    rendered = []
    for raw in raw_lines:
        cleaned = _clean_text_line(raw)
        if cleaned.strip():
            rendered.append(cleaned)
    if not rendered:
        return None
    return timing + "\n" + "\n".join(rendered)


def srt_to_vtt(text: str) -> str:
    """將 SRT 轉成瀏覽器可讀的 WebVTT；壞區塊只丟該塊，全壞回空 WEBVTT。"""
    normalized = _EOL_RE.sub(
        lambda m: "\n" if m.group(1) else "\n" * len(m.group()), text.replace("\ufeff", "")
    )
    cues: list[str] = []
    timing: str | None = None
    raw_lines: list[str] = []
    for line in normalized.split("\n"):
        parsed = _parse_timing(line)
        if parsed is not None:
            cue = _finish_cue(timing, raw_lines, drop_index=True)
            if cue is not None:
                cues.append(cue)
            timing = parsed
            raw_lines = []
        elif timing is not None:
            if line.strip() == "":
                cue = _finish_cue(timing, raw_lines, drop_index=False)
                if cue is not None:
                    cues.append(cue)
                timing = None
                raw_lines = []
            else:
                raw_lines.append(line)
    cue = _finish_cue(timing, raw_lines, drop_index=False)
    if cue is not None:
        cues.append(cue)
    if not cues:
        return "WEBVTT\n\n"
    return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def read_subtitle_bytes(fs_path: str) -> bytes | None:
    """最多讀 MAX_SUBTITLE_BYTES + 1 bytes；超過上限或 OSError 回 None。"""
    try:
        with open(fs_path, "rb") as f:
            data = f.read(MAX_SUBTITLE_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_SUBTITLE_BYTES:
        return None
    return data
