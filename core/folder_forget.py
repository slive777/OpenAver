"""Folder forgetting primitives."""

import hashlib
import json


def compute_sources_hash(sources, mappings, mode):
    """Hash the ordered source and mapping snapshot used for confirmation."""
    rows = [[s.path, s.readonly is True] for s in sources]
    payload = {"sources": rows, "mappings": [[k, v] for k, v in mappings.items()], "mode": mode}
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha1(encoded.encode("utf-8")).hexdigest()

import os
import re
import shutil
from dataclasses import dataclass
from urllib.parse import urlsplit

from core import path_utils, thumbnail_cache
from core.config import STEM_IMAGE_MODES, iter_gallery_sources, load_config, mutate_config
from core.database import VideoRepository, get_db_path, init_db
from core.logger import get_logger
from core.path_utils import is_fs_path_under_dir, is_path_under_dir, uri_to_local_fs_path
from core.readonly_paths import internal_output_root, resolve_output_root
from core.readonly_source import _canonical_source_prefix, is_path_readonly  # noqa: PLC2701

logger = get_logger(__name__)


@dataclass
class _Entry:
    source: object
    prefix: str
    readonly: bool


def normalize_dir_uri(uri):
    stripped = uri.rstrip("/")
    if not stripped or re.fullmatch(r"file:|file:/+[A-Za-z]:", stripped):
        return uri
    return stripped


def _stale_scope():
    return {"success": False, "reason": "stale_scope", "error": "清單或模式已變更，請重新確認"}


def _check_scope(expect, current_hash):
    if expect.get("sources_hash") != current_hash:
        return _stale_scope()
    return None


def _is_openaver_mode(mode):
    return mode not in STEM_IMAGE_MODES


def _entries(sources, mappings):
    entries = []
    for source in sources:
        try:
            prefix = normalize_dir_uri(_canonical_source_prefix(source.path, mappings))
        except ValueError:
            logger.warning("Skipping invalid source path")
            continue
        entries.append(_Entry(source, prefix, source.readonly is True))
    return entries


def _same_folder(a, b):
    return is_path_under_dir(a, b) and is_path_under_dir(b, a)


def _switch_victims(entries, cards):
    ro = [e.prefix for e in entries if e.readonly]
    wr = [e.prefix for e in entries if not e.readonly]
    return [c for c in cards if is_path_readonly(c, ro, wr)]


def _owned_cards(target, entries, cards):
    twin = any(_same_folder(o.prefix, target.prefix) for o in entries if o is not target)
    if twin:
        return []
    return [c for c in cards if is_path_under_dir(c, target.prefix) and not any(
        len(o.prefix) > len(target.prefix) and is_path_under_dir(c, o.prefix)
        for o in entries if o is not target
    )]


def _is_junction(candidate):
    checker = getattr(os.path, "isjunction", None)
    return checker(candidate) if checker else False


def _card_output_local(output_dir, mappings):
    return uri_to_local_fs_path(output_dir, mappings)


def _output_in_use(candidate, remaining_cards, mappings):
    for _, output_dir in remaining_cards:
        if not output_dir:
            continue
        try:
            local = _card_output_local(output_dir, mappings)
            parsed = urlsplit(output_dir)
            if parsed.scheme != "file" or parsed.netloc or not parsed.path.startswith("/"):
                raise ValueError("invalid output URI")
            if os.name != "nt" and re.match(r"^/[A-Za-z]:/", parsed.path):
                if not os.path.isabs(local):
                    raise ValueError("foreign output path")
                if path_utils.CURRENT_ENV == "wsl" and not path_utils.reverse_path_mapping(
                    path_utils.uri_to_fs_path(output_dir), mappings
                ):
                    raise ValueError("unresolved drive mapping")
            if os.name != "nt" and local.startswith("//"):
                raise ValueError("unresolved network output path")
            if is_fs_path_under_dir(local, candidate):
                return True
        except Exception:
            logger.warning("Unable to resolve a retained output folder")
            return True  # unresolvable output_dir: keep the folder
    return False


def _check_output_dir(candidate, remaining_cards, mappings):
    if os.path.islink(candidate) or _is_junction(candidate):
        return "is_link_or_outside"
    if not is_fs_path_under_dir(candidate, str(internal_output_root())):
        return "is_link_or_outside"
    if not os.path.exists(candidate):
        return None
    if _output_in_use(candidate, remaining_cards, mappings):
        return "shared_by_other_source"
    return None


def _snapshot():
    cfg = load_config()
    gallery = cfg.get("gallery", {})
    mappings = gallery.get("path_mappings", {}) or {}
    mode = cfg.get("scraper", {}).get("external_manager", "off")
    sources = iter_gallery_sources(gallery)
    return cfg, sources, mappings, mode


def _repo(repo):
    if repo is not None:
        return repo
    db = get_db_path()
    init_db(db)
    return VideoRepository(db)


def _delete_cards(repo, victims):
    try:
        count = repo.delete_by_paths(victims)
    except Exception:
        logger.exception("Failed to delete forgotten cards")
        return None
    for path in victims:
        try:
            getattr(repo, "invalidate_thumbnail", thumbnail_cache.invalidate)(path)
        except Exception:
            logger.exception("Thumbnail invalidation failed")
    try:
        from core.ai_services.embedding_cache import EmbeddingMatrixCache
        EmbeddingMatrixCache.invalidate()
    except Exception:
        logger.exception("Embedding cache invalidation failed")
    return count


def _remaining_owned(entries, cards, victims):
    victims = set(victims)
    return [(path, output) for path, output in cards if path not in victims and any(
        is_path_under_dir(path, entry.prefix) for entry in entries
    )]


def _remove_output(source, cfg, remaining_cards, mappings):
    candidate = resolve_output_root(source, cfg)
    kept = _check_output_dir(candidate, remaining_cards, mappings)
    if kept:
        return False, kept
    if not os.path.exists(candidate):
        return False, None
    try:
        shutil.rmtree(candidate)
        return True, None
    except Exception:
        logger.exception("Failed to remove output folder")
        return False, "incomplete"


def _save_change(mutator):
    try:
        mutate_config(mutator)
        return True
    except Exception:
        logger.exception("Failed to save folder changes")
        return False


def forget_source(path, action, expect, repo=None):
    """Forget one configured source while caller holds the switch window."""
    cfg, sources, mappings, mode = _snapshot()
    stale = _check_scope(expect, compute_sources_hash(sources, mappings, mode))
    if stale:
        return stale
    target_source = next((s for s in sources if s.path == path), None)
    if target_source is None:
        return {"success": True, "forgotten": False}
    if action not in ("remove", "readonly_on", "readonly_off"):
        return {"success": False, "error": "無效的操作"}
    entries = _entries(sources, mappings)
    target = next((e for e in entries if e.source is target_source), None)
    if target is None:
        return {"success": False, "error": "資料夾路徑無效"}
    if (action == "readonly_on" and target.readonly) or (action == "readonly_off" and not target.readonly):
        return _stale_scope()
    repo = _repo(repo)
    cards = repo.list_paths_and_output_dirs()
    victims = _owned_cards(target, entries, [p for p, _ in cards])
    count = _delete_cards(repo, victims)
    if count is None:
        return {"success": False, "error": "無法刪除片卡"}
    remaining = [e for e in entries if e is not target]
    removed, kept = False, None
    if target.readonly and _is_openaver_mode(mode) and not any(
        _same_folder(e.prefix, target.prefix) for e in remaining
    ):
        removed, kept = _remove_output(target.source, cfg, _remaining_owned(remaining, cards, victims), mappings)

    def update(config):
        dirs = config.setdefault("gallery", {}).get("directories", [])
        for index, item in enumerate(dirs):
            item_path = item if isinstance(item, str) else item.get("path") if isinstance(item, dict) else None
            if item_path == path:
                if action == "remove":
                    dirs.pop(index)
                elif isinstance(item, str):
                    dirs[index] = {"path": item, "readonly": action == "readonly_on"}
                else:
                    item["readonly"] = action == "readonly_on"
                break
    if not _save_change(update):
        return {"success": False, "error": "無法儲存資料夾設定"}
    result = {"success": True, "forgotten": True, "deleted_cards": count,
              "removed_output": removed, "kept_output": kept,
              "directories": load_config().get("gallery", {}).get("directories", [])}
    if kept == "incomplete":
        result["message"] = "輸出夾沒有清乾淨"
    return result


def switch_mode(new_mode, expect, repo=None):
    """Remove readonly sources and switch mode under the caller's lock."""
    cfg, sources, mappings, mode = _snapshot()
    stale = _check_scope(expect, compute_sources_hash(sources, mappings, mode))
    if stale:
        return stale
    if mode == new_mode:
        return _stale_scope()
    entries = _entries(sources, mappings)
    readonly = [s for s in sources if s.readonly is True]
    repo = _repo(repo)
    cards = repo.list_paths_and_output_dirs()
    victims = _switch_victims(entries, [p for p, _ in cards])
    count = _delete_cards(repo, victims)
    if count is None:
        return {"success": False, "error": "無法刪除片卡"}
    remaining_entries = [e for e in entries if not e.readonly]
    remaining = _remaining_owned(remaining_entries, cards, victims)
    kept_outputs = []
    if _is_openaver_mode(mode):
        for entry in entries:
            if not entry.readonly or any(_same_folder(entry.prefix, e.prefix) for e in remaining_entries):
                continue
            _, kept = _remove_output(entry.source, cfg, remaining, mappings)
            if kept:
                kept_outputs.append({"folder": entry.source.path, "kept_output": kept})

    def update(config):
        gallery = config.setdefault("gallery", {})
        gallery["directories"] = [d for d in gallery.get("directories", []) or []
                                  if not (isinstance(d, dict) and d.get("readonly") is True)]
        config.setdefault("scraper", {})["external_manager"] = new_mode
    if not _save_change(update):
        return {"success": False, "error": "無法儲存媒體伺服器模式設定"}
    result = {"success": True, "removed_sources": len(readonly), "deleted_cards": count,
              "external_manager": new_mode, "kept_outputs": kept_outputs}
    if any(item["kept_output"] == "incomplete" for item in kept_outputs):
        result["message"] = "輸出夾沒有清乾淨"
    return result
