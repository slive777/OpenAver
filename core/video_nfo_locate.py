"""NFO 定位：唯讀來源讀輸出夾那份、一般來源讀影片旁同名 .nfo（187b-T2b / CD-187b-5）。

從 web.routers.showcase 原樣搬出；簽名、回傳 (path, err)、err 碼不變。
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass
from typing import Literal, Optional
from pathlib import Path

from core.path_utils import is_path_under_dir, uri_to_local_fs_path
from core.readonly_paths import resolve_owning_output_root


@dataclass(frozen=True)
class OutputSet:
    listing: Literal['absent', 'unreadable', 'ok']
    names: tuple[str, ...]
    nfo_name: Optional[str]
    nfo_state: Literal['none', 'one', 'ambiguous', 'link_outside']
    base: Optional[str]
    base_source: Literal['nfo', 'cover', 'none', 'refused']


def within_real_root(real, root):
    try:
        return os.path.commonpath([os.path.normcase(real), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:
        return False


def observe_output_set(movie_dir_fs: str, cover_fs: Optional[str], root_fs: Optional[str]) -> OutputSet:
    """Prefer NFO over cover, list symlinks, then check the real path."""
    try:
        names = []
        with os.scandir(movie_dir_fs) as it:
            for e in it:
                if e.is_file():
                    names.append(e.name)
    except FileNotFoundError:
        return OutputSet('absent', (), None, 'none', None, 'none')
    except OSError:
        return OutputSet('unreadable', (), None, 'none', None, 'none')
    C = [name for name in names if name.lower().endswith('.nfo') and not name.startswith('._')]
    O = [n for n in C if n.lower() != "movie.nfo"]
    all_n = {unicodedata.normalize("NFC", n): n for n in names}
    Cstem = {unicodedata.normalize("NFC", n[:-4]): n for n in C}               # extension case-insensitive (.NFO)
    anchor = None                                      # (state, stem) from the cover
    if cover_fs:
        cdir = os.path.normcase(os.path.normpath(os.path.dirname(cover_fs)))
        if cdir == os.path.normcase(os.path.normpath(movie_dir_fs)) and unicodedata.normalize("NFC", os.path.basename(cover_fs)) in all_n:
            lit = os.path.splitext(all_n[unicodedata.normalize("NFC", os.path.basename(cover_fs))])[0]
            cands = [lit] + [lit[: -len(x)] for x in ("-fanart", "-poster") if lit.endswith(x)][:1]
            hits = [c for c in cands if unicodedata.normalize("NFC", c) in Cstem]
            if cands[-1].casefold() == "movie" or lit.casefold() == "movie":
                anchor = None                      # A 'movie' base would overwrite the protected movie.nfo
            elif len(hits) == 2:
                anchor = ("ambiguous", None)
            elif len(hits) == 1:
                anchor = ("nfo", hits[0])
            else:
                anchor = ("bare", cands[-1])         # no NFO for either candidate: stripped stem
    # reader: current NFO
    if not C:
        nfo_name, nfo_state = None, "none"
    elif len(C) == 1:
        nfo_name, nfo_state = C[0], "one"
    elif anchor and anchor[0] == "ambiguous":
        nfo_name, nfo_state = None, "ambiguous"
    elif anchor and anchor[0] == "nfo":
        nfo_name, nfo_state = Cstem[unicodedata.normalize("NFC", anchor[1])], "one"
    elif len(O) == 1:
        nfo_name, nfo_state = O[0], "one"
    else:
        nfo_name, nfo_state = None, "ambiguous"
    if nfo_name is not None and root_fs and not within_real_root(
        os.path.realpath(os.path.join(movie_dir_fs, nfo_name)), os.path.realpath(root_fs)
    ):
        nfo_name, nfo_state = None, "link_outside"
    # writer: base
    if nfo_state == 'one' and nfo_name.lower() != 'movie.nfo':
        base, src = nfo_name[:-4], "nfo"
    elif nfo_state in ("ambiguous", "link_outside"):
        base, src = None, 'refused'
    elif anchor and anchor[0] in ("nfo", "bare"):
        base, src = anchor[1], "cover"
    else:
        base, src = None, "none"
    return OutputSet('ok', tuple(names), nfo_name, nfo_state, base, src)


def locate_readonly_nfo(video, path_mappings: dict, output_uri: str):
    if not video.output_dir or not output_uri or not is_path_under_dir(video.output_dir, output_uri):
        return None, 'no_nfo'
    out_fs = uri_to_local_fs_path(video.output_dir, path_mappings)
    root_fs = os.path.realpath(uri_to_local_fs_path(output_uri, path_mappings))
    cover = getattr(video, 'cover_path', None)
    cover_fs = uri_to_local_fs_path(cover, path_mappings) if isinstance(cover, str) and cover else None
    observed = observe_output_set(out_fs, cover_fs, root_fs)
    if observed.listing == 'unreadable':
        return None, 'nfo_unreadable'
    if observed.nfo_state == 'ambiguous':
        return None, 'nfo_ambiguous'
    if observed.nfo_state == 'link_outside':
        return None, 'nfo_link_outside'
    if observed.nfo_name is None:
        return None, 'no_nfo'
    return os.path.join(out_fs, observed.nfo_name), None


def locate_video_nfo(video, config: dict, path_mappings: dict):
    """回 (nfo_path, err)：唯讀來源取輸出夾那份，一般來源取影片旁同名 .nfo。"""
    owning = resolve_owning_output_root(video.path, config)
    if owning is not None:
        return locate_readonly_nfo(video, path_mappings, owning[2])
    return str(Path(uri_to_local_fs_path(video.path, path_mappings)).with_suffix(".nfo")), None
