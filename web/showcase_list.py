"""瀏覽頁清單留著用（TASK-234a-T2）：依資料夾與影響群重做、單一壓縮快照、單一鎖保護並發。

本模組不得 import ``web.routers``；單卡組裝函式 ``card`` 由呼叫端傳入。
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Optional

from fastapi.responses import Response

from core.database.video import Video
from core.library_titles import tier_of_from_probe
from core.multipart_group import VideoGroup, group_key
from core.path_utils import is_path_under_dir, uri_to_local_fs_path
from core.tag_display import TagDisplayContext
from core.version_group import Work, affect_keys, group_works
from web.compression import GZIP_COMPRESS_LEVEL


@dataclass(frozen=True)
class ListScope:
    dir_uris: frozenset
    path_mappings: tuple  # ((local, external), ...)，順序有意義
    sources: tuple
    prefixes: tuple
    thumb_enabled: bool
    tag_ctx: TagDisplayContext


@dataclass(frozen=True)
class _FolderCache:
    marks: tuple
    entries: tuple  # ((folder_rel_pos, card_bytes), ...)
    components: dict  # {comp_marks: [(comp_rel_pos, card_bytes), ...]}
    key_cache: dict  # {row_hash: affect_keys_tuple}


def _dump_json(obj) -> bytes:
    return json.dumps(
        obj,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _pack_body(cards: list[bytes], scope: ListScope) -> bytes:
    return (
        b'{"success":true,"videos":['
        + b",".join(cards)
        + b'],"total":'
        + str(len(cards)).encode("ascii")
        + b',"sources":'
        + _dump_json(list(scope.sources))
        + b',"hidden_tags":'
        + _dump_json(sorted(scope.tag_ctx.hidden))
        + b"}"
    )


def _split_components(row_keys: list[tuple]) -> list[list[int]]:
    """用併查集依 affect_keys 把同資料夾列切成獨立影響群（保留群內原順序）。"""
    n = len(row_keys)
    if n <= 1:
        return [list(range(n))] if n == 1 else []

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner: dict[str, int] = {}
    for i, keys in enumerate(row_keys):
        for k in keys:
            prev = owner.get(k)
            if prev is None:
                owner[k] = i
            else:
                ra, rb = find(prev), find(i)
                if ra != rb:
                    if ra < rb:
                        parent[rb] = ra
                    else:
                        parent[ra] = rb

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return list(groups.values())


class _CardMaker:
    """單次重建期間的資料夾快取組裝器。每重做一個資料夾呼叫 ``folder`` 一次。"""

    def __init__(self, columns: tuple[str, ...], scope: ListScope, card: Callable) -> None:
        self._columns = columns
        self._scope = scope
        self._card = card
        self._mappings = dict(scope.path_mappings)
        self._idx_path = columns.index("path")
        self._idx_number = columns.index("number") if "number" in columns else None
        self._idx_cover_mtime = columns.index("cover_mtime_ns") if "cover_mtime_ns" in columns else None
        self._idx_cover_size = columns.index("cover_size") if "cover_size" in columns else None

    def _build_component(self, comp_rows: list[tuple], comp_fs_paths: list[str]) -> list[tuple[int, bytes]]:
        dir_uris = self._scope.dir_uris
        idx_path = self._idx_path
        idx_mtime = self._idx_cover_mtime
        idx_size = self._idx_cover_size

        kept: list[Video] = []
        kept_fs: dict[str, str] = {}
        probes: dict[str, object] = {}
        sigs: dict[str, Optional[tuple]] = {}
        first_pos_of_gk: dict[tuple, int] = {}

        for rel_i, (row, fs_path) in enumerate(zip(comp_rows, comp_fs_paths, strict=True)):
            path = row[idx_path]
            if not any(is_path_under_dir(path, uri) for uri in dir_uris):
                continue
            video = Video.from_row(row, self._columns)
            kept.append(video)
            kept_fs[path] = fs_path
            probes[path] = video.probe
            if idx_mtime is not None and idx_size is not None:
                m_ns = row[idx_mtime]
                c_sz = row[idx_size]
                sigs[path] = (m_ns, c_sz) if (m_ns is not None and c_sz is not None) else None
            else:
                sigs[path] = None
            gk = group_key(fs_path)
            if gk not in first_pos_of_gk:
                first_pos_of_gk[gk] = rel_i

        if not kept:
            return []

        fs_path_of = lambda v: kept_fs[v.path]
        probe_of = probes.get
        sig_of = sigs.get
        tier_of = tier_of_from_probe(probe_of)

        out: list[tuple[int, bytes]] = []
        for work in group_works(kept, fs_path_of, tier_of):
            pos = min(
                first_pos_of_gk[group_key(kept_fs[member.path])]
                for version in work.versions
                for member in version.members
            )
            payload = self._card(work, self._scope, probe_of, sig_of)
            out.append((pos, _dump_json(payload)))
        return out

    def folder(
        self,
        rows: list[tuple],
        marks: tuple,
        old: Optional[_FolderCache],
        fs_paths: Optional[list[str]] = None,
    ) -> _FolderCache:
        idx_path = self._idx_path
        if len(rows) == 1:
            row = rows[0]
            path = row[idx_path]
            if not any(is_path_under_dir(path, uri) for uri in self._scope.dir_uris):
                return _FolderCache(marks=marks, entries=(), components={}, key_cache={})
            video = Video.from_row(row, self._columns)
            idx_mtime = self._idx_cover_mtime
            idx_size = self._idx_cover_size
            if idx_mtime is not None and idx_size is not None:
                m_ns = row[idx_mtime]
                c_sz = row[idx_size]
                sig = (m_ns, c_sz) if (m_ns is not None and c_sz is not None) else None
            else:
                sig = None
            probe = video.probe
            work = Work(
                versions=[VideoGroup(members=[video], part_tokens=[])],
                data_source=0 if (video.nfo_mtime or 0) > 0 else None,
            )
            payload = self._card(work, self._scope, lambda _p, _pr=probe: _pr, lambda _p, _s=sig: _s)
            data = _dump_json(payload)
            return _FolderCache(marks=marks, entries=((0, data),), components={}, key_cache={})

        if fs_paths is None:
            mappings = self._mappings
            fs_paths = [uri_to_local_fs_path(r[idx_path], mappings) for r in rows]
        idx_number = self._idx_number
        old_keys = old.key_cache if old is not None else {}
        new_keys: dict[int, tuple] = {}
        row_keys: list[tuple] = []
        for mark, row, fs_path in zip(marks, rows, fs_paths, strict=True):
            key_id = mark
            keys = old_keys.get(key_id)
            if keys is None:
                num = row[idx_number] if idx_number is not None else None
                keys = affect_keys(num, fs_path)
            new_keys[key_id] = keys
            row_keys.append(keys)

        old_comps = old.components if old is not None else {}
        new_comps: dict = {}
        raw_entries: list[tuple[int, int, bytes]] = []
        seq = 0
        for comp_indices in _split_components(row_keys):
            comp_marks = tuple(marks[i] for i in comp_indices)
            comp_entries = old_comps.get(comp_marks)
            if comp_entries is None:
                comp_rows = [rows[i] for i in comp_indices]
                comp_fs = [fs_paths[i] for i in comp_indices]
                comp_entries = self._build_component(comp_rows, comp_fs)
            new_comps[comp_marks] = comp_entries
            for comp_rel_pos, card_bytes in comp_entries:
                raw_entries.append((comp_indices[comp_rel_pos], seq, card_bytes))
                seq += 1

        raw_entries.sort(key=lambda item: (item[0], item[1]))
        entries = tuple((pos, data) for pos, _, data in raw_entries)
        return _FolderCache(marks=marks, entries=entries, components=new_comps, key_cache=new_keys)


class FolderCards:
    """依資料夾記住序列化好的卡片 JSON bytes；範圍或欄位變了才全丟。"""

    def __init__(self) -> None:
        self._base: Optional[tuple] = None
        self._folders: dict[str, _FolderCache] = {}

    def build(
        self,
        columns: tuple[str, ...],
        rows: list[tuple],
        scope: ListScope,
        card: Callable,
    ) -> list[bytes]:
        base = (columns, scope)
        old_folders = self._folders if self._base == base else {}

        mappings = dict(scope.path_mappings)
        idx_path = columns.index("path")
        by_folder: dict[str, list[tuple[int, tuple, int, str]]] = defaultdict(list)
        for global_idx, row in enumerate(rows):
            fs_path = uri_to_local_fs_path(row[idx_path], mappings)
            folder = os.path.dirname(fs_path)
            by_folder[folder].append((global_idx, row, hash(row), fs_path))

        maker = _CardMaker(columns, scope, card)
        new_folders: dict[str, _FolderCache] = {}
        collected: list[tuple[int, int, bytes]] = []
        seq = 0
        for folder, items in by_folder.items():
            marks = tuple(item[2] for item in items)
            old = old_folders.get(folder)
            if old is not None and old.marks == marks:
                entry = old
            else:
                entry = maker.folder(
                    [item[1] for item in items],
                    marks,
                    old,
                    [item[3] for item in items],
                )
            new_folders[folder] = entry
            for folder_rel_pos, card_bytes in entry.entries:
                collected.append((items[folder_rel_pos][0], seq, card_bytes))
                seq += 1

        self._base = base
        self._folders = new_folders
        collected.sort(key=lambda item: (item[0], item[1]))
        return [data for _, _, data in collected]


@dataclass(frozen=True)
class Ready:
    key: str
    etag: str
    packed: bytes

    def response(self, accept_encoding: str = "") -> Response:
        headers = {"ETag": self.etag, "Cache-Control": "no-cache"}
        if "gzip" in (accept_encoding or "").lower():
            headers["Content-Encoding"] = "gzip"
            headers["Vary"] = "Accept-Encoding"
            return Response(content=self.packed, media_type="application/json", headers=headers)
        return Response(
            content=gzip.decompress(self.packed),
            media_type="application/json",
            headers=headers,
        )


class ReadyList:
    """全 App 留著一份最新壓縮清單；同時多個請求由單一鎖保護。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready: Optional[Ready] = None
        self._cards = FolderCards()

    def get(self, door: Callable, load: Callable, card: Callable) -> Ready:
        with self._lock:
            key, cfg = door()
            ready = self._ready
            if ready is not None and ready.key == key:
                return ready
            scope, (columns, rows) = load(cfg)
            keep = scope.tag_ctx.loaded
            cards_store = self._cards if keep else FolderCards()
            cards = cards_store.build(columns, rows, scope, card)
            raw = _pack_body(cards, scope)
            etag = f'"{hashlib.sha256(raw).hexdigest()}"'
            if keep and ready is not None and ready.etag == etag:
                new_ready = Ready(key=key, etag=ready.etag, packed=ready.packed)
            else:
                packed = gzip.compress(raw, compresslevel=GZIP_COMPRESS_LEVEL, mtime=0)
                new_ready = Ready(key=key, etag=etag, packed=packed)
            if keep:
                self._ready = new_ready
            return new_ready
