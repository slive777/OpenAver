"""劇照 URI 自然排序與 URL 組裝（showcase／gallery_media 共用；不 import web）。"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from urllib.parse import quote

from core.path_utils import uri_to_local_fs_path


def _default_encode(s: str) -> str:
    return quote(s, safe="")


def natural_sample_key(img_uri: str):
    """取 URI 檔名後以數字段自然排序（2.jpg 在 10.jpg 前）。"""
    name = img_uri.rsplit("/", 1)[-1].lower()
    return [int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", name))]


def sorted_sample_uris(uris):
    """穩定排序 sample image URI（鍵同則維持原相對順序）。"""
    return sorted(uris, key=natural_sample_key)


def sample_image_urls(
    uris: Iterable[str] | None,
    path_mappings: dict,
    *,
    encode: Callable[[str], str] = _default_encode,
    limit: int | None = None,
) -> list[str]:
    """組裝 /api/gallery/image?path=… URL；limit 限制張數（parts 用 18）。"""
    ordered = sorted_sample_uris(list(uris or []))
    if limit is not None:
        ordered = ordered[:limit]
    urls: list[str] = []
    for img_uri in ordered:
        local_path = uri_to_local_fs_path(img_uri, path_mappings)
        urls.append(f"/api/gallery/image?path={encode(local_path)}")
    return urls
