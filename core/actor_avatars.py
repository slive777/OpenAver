"""Emby／Kodi 演員頭像生效條件（TASK-209c-T1）。

純函式：只讀傳入的 `scraper_cfg` dict（`load_config()` 的 raw dict 形狀），
無 I/O、不 import web、不 import database、不寫 log。
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from core.atomic_write import atomic_write
from core.logger import get_logger
from core.nfo_read import nfo_actor_names

logger = get_logger(__name__)


@dataclass(frozen=True)
class AvatarJob:
    name: str
    dest_dir: str
    filename: str


def _avatar_exists(dest_dir: str, filename: str) -> bool:
    try:
        with os.scandir(dest_dir) as entries:
            lowered = filename.casefold()
            for entry in entries:
                if entry.name.casefold() == lowered:
                    return True
    except FileNotFoundError:
        return False
    return False


def avatar_filename(name: str) -> str:
    import re

    from core import organizer as _organizer

    cleaned = _organizer.sanitize_filename(name)
    text = _organizer._strip_windows_trailing(re.sub(r"\s+", "_", cleaned))
    if not text:
        return ""
    return text + ".jpg"


def _chmod_by_umask(dest: Path) -> None:
    if os.name == "nt":
        return
    try:
        try:
            with open("/proc/self/status", encoding="utf-8") as status:
                m = int(next(line for line in status if line.startswith("Umask:")).split()[1], 8)
        except (OSError, ValueError, IndexError, StopIteration):
            m = os.umask(0)
            os.umask(m)
        os.chmod(dest, 0o666 & ~m)
    except OSError as e:
        logger.debug("[actor_avatars] chmod failed: %s", e)


def write_avatar_jpg(src_photo: Union[str, Path], dest_dir: str, filename: str) -> bool:
    if _avatar_exists(dest_dir, filename):
        return False
    from PIL import Image, ImageOps

    src = Path(src_photo)
    data = src.read_bytes() if src.suffix.lower() == ".jpg" else None
    picture = None if data is not None else Image.open(src)
    try:
        created = not Path(dest_dir).exists()
        dest = Path(dest_dir) / filename
        try:
            os.makedirs(dest_dir, exist_ok=True)
            with atomic_write(dest, suffix='.tmp') as fh:
                if data is not None:
                    fh.write(data)
                else:
                    frame = ImageOps.exif_transpose(picture)
                    rgb = frame.convert("RGBA") if frame.mode in ("RGBA", "LA") else frame.convert("RGB")
                    if rgb.mode == "RGBA":
                        flat = Image.new("RGB", rgb.size, (255, 255, 255))
                        flat.paste(rgb, mask=rgb.split()[3])
                        rgb = flat
                    rgb.save(fh, "JPEG", quality=90)
            _chmod_by_umask(dest)
        except Exception:
            try:
                target = Path(dest_dir)
                if created and target.is_dir() and not any(target.iterdir()):
                    os.rmdir(target)
            except OSError:
                pass
            raise
        return True
    finally:
        if picture is not None:
            picture.close()


def resolve_favorite_photo(name: str) -> Optional[Path]:
    from core.actress_photo import get_local_photo_path
    from core.database import ActressRepository, AliasRepository

    candidates = [name, *sorted(AliasRepository().resolve(name) - {name})]
    for candidate in candidates:
        if not ActressRepository().exists(candidate):
            continue
        photo = get_local_photo_path(candidate)
        if photo is not None:
            return photo
    return None


def emit_actor_avatars(nfo_fs_path: str, scraper_cfg) -> list[AvatarJob]:
    if not avatars_enabled(scraper_cfg):
        return []
    parent = Path(nfo_fs_path).parent
    if not parent.is_dir():
        return []
    try:
        root = ET.parse(nfo_fs_path).getroot()
    except Exception as e:
        logger.warning("[actor_avatars] NFO parse failed path=%s err=%s", nfo_fs_path, e)
        return []
    dest_dir = str(parent / ".actors")
    jobs: list[AvatarJob] = []
    seen: set[str] = set()
    for name in nfo_actor_names(root):
        if name in seen:
            continue
        seen.add(name)
        fname = avatar_filename(name)
        if not fname:
            continue
        try:
            photo = resolve_favorite_photo(name)
        except Exception as e:
            logger.warning("[actor_avatars] resolve failed name=%s err=%s", name, e)
            continue
        if photo is None:
            jobs.append(AvatarJob(name=name, dest_dir=dest_dir, filename=fname))
            continue
        try:
            wrote = write_avatar_jpg(str(photo), dest_dir, fname)
        except Exception as e:
            logger.warning("[actor_avatars] copy failed name=%s err=%s", name, e)
            continue
        if not wrote:
            continue
    return jobs


def on_nfo_written(nfo_fs_path: str, scraper_cfg: dict | None = None) -> None:
    try:
        if scraper_cfg is None:
            from core.config import load_config
            scraper_cfg = load_config()["scraper"]
        if not avatars_enabled(scraper_cfg):
            return
        jobs = emit_actor_avatars(nfo_fs_path, scraper_cfg)
        if jobs:
            from core.actor_avatar_queue import submit
            submit(jobs)
    except Exception as e:  # hook:swallow
        logger.warning("[actor_avatars] hook failed path=%s err=%s", nfo_fs_path, e)


def last_folder_layer_has_num(scraper_cfg) -> bool:
    """最後一個有效資料夾層是否含 `{num}`（CD-1 四步）。

    ① 取 `folder_layers`，空／缺 → 退回 `folder_format`
    （`replace('\\\\','/')`、以 `/` 切、`strip()`、濾空）；
    ② 只取前 3 層、每層 `strip()` 濾空；
    ③ 有效層為空 → False，否則最後一個有效層含子字串 `{num}` 才 True；
    ④ 型別不符（非 list／非 str）一律 False（`None` 與缺 key 視為「空」才退回）。
    """
    if not isinstance(scraper_cfg, dict):
        return False
    layers = scraper_cfg.get('folder_layers')
    if layers is None or (isinstance(layers, list) and not layers):
        fmt = scraper_cfg.get('folder_format')
        if not isinstance(fmt, str):
            return False
        layers = [p.strip() for p in fmt.replace('\\', '/').split('/') if p.strip()]
    if not isinstance(layers, list):
        return False
    first_three = layers[:3]
    if any(not isinstance(layer, str) for layer in first_three):
        return False
    effective = [layer.strip() for layer in first_three if layer.strip()]
    if not effective:
        return False
    return '{num}' in effective[-1]


def avatars_enabled(scraper_cfg) -> bool:
    """`actor_avatars` 開關是否在目前設定下生效（fail-closed）。

    `actor_avatars` 為真 **且** `external_manager` ∈ {emby, kodi} **且**
    `create_folder` 為真 **且（僅 Emby）** `last_folder_layer_has_num` 為真；
    Kodi 只看 `create_folder`。缺 key、`None`、大小寫不符、未知值一律 False；
    `actor_avatars`／`create_folder` 只認真正的 `True`（`is True`）。
    """
    if not isinstance(scraper_cfg, dict):
        return False
    if scraper_cfg.get('actor_avatars') is not True:
        return False
    mode = scraper_cfg.get('external_manager')
    if mode not in ('emby', 'kodi'):
        return False
    if scraper_cfg.get('create_folder') is not True:
        return False
    return mode == 'kodi' or last_folder_layer_has_num(scraper_cfg)
