"""Automatic collection of actresses without overwriting favorites."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from core.actress_photo import download_actress_photo, get_local_photo_path
from core.database.actress import Actress, ActressRepository
from core.database.alias import AliasRepository
from core.logger import get_logger
from core.scrapers.actress.orchestrator import get_actress_profile, get_cached_profile
from core.thumbnail_cache import invalidate_actress

logger = get_logger(__name__)


@dataclass
class CollectedProfile:
    name: str
    aliases: list = field(default_factory=list)
    photo_url: str | None = None
    text: dict = field(default_factory=dict)
    name_en: str | None = None
    photo_source: str | None = None
    primary_text_source: str | None = None


@dataclass
class CollectOutcome:
    status: str
    photo_path: Path | None = None


def _flatten_aliases(raw):
    return [a.get('ja', '') if isinstance(a, dict) else str(a) for a in (raw or [])]


def _safe_int(value):
    if value is None:
        return None
    try:
        digits = re.sub(r'[^\d]', '', str(value))
        return int(digits) if digits else None
    except (ValueError, TypeError):
        return None


def _fetch_profile(name):
    data = get_cached_profile(name)
    if data is None:
        result = get_actress_profile(name)
        if result.timed_out or result.data is None:
            return None
        data = result.data
    text = data.get('text') or {}
    return CollectedProfile(
        name=data.get('name') or name, aliases=_flatten_aliases(text.get('aliases')),
        photo_url=data.get('photo_url'), text=text, name_en=data.get('name_en'),
        photo_source=data.get('photo_source'), primary_text_source=data.get('primary_text_source'),
    )


def _actress(profile):
    text = profile.text
    return Actress(
        name=profile.name, name_en=profile.name_en, birth=text.get('birth'),
        height=text.get('height'), cup=text.get('cup'), bust=_safe_int(text.get('bust')),
        waist=_safe_int(text.get('waist')), hip=_safe_int(text.get('hip')),
        hometown=text.get('hometown'), hobby=text.get('hobby'), aliases=profile.aliases,
        agency=text.get('agency'), debut_work=text.get('debut_work'),
        tags=text.get('tags') or [], nickname=text.get('nickname'),
        blog_url=text.get('blog_url'), official_url=text.get('official_url'),
        photo_source=profile.photo_source, primary_text_source=profile.primary_text_source,
    )


def _sync_aliases(name, aliases):
    try:
        result = AliasRepository().sync_from_favorite(name, aliases)
        if result.get('skipped_aliases'):
            logger.warning('Actress alias sync skipped: %s', result['skipped_aliases'])
    except Exception:
        logger.exception('Actress alias sync failed')


def _collect(name, fetch):
    repo = ActressRepository()
    names = AliasRepository().resolve(name) | {name}
    existing = next((row for candidate in sorted(names)
                     if (row := repo.get_by_name(candidate)) is not None), None)
    existing_photo = get_local_photo_path(existing.name) if existing else None
    if existing_photo is not None:
        return CollectOutcome('existing_with_photo', existing_photo)

    profile = fetch(name)
    if profile is None:
        return CollectOutcome('no_data')

    if existing is None:
        inserted = repo.insert_if_absent(_actress(profile))
        _sync_aliases(profile.name, profile.aliases)
        if inserted:
            invalidate_actress(profile.name)
            if profile.photo_url:
                download_actress_photo(profile.name, profile.photo_url, profile.photo_source)
            return CollectOutcome('collected', get_local_photo_path(profile.name))
        existing = repo.get_by_name(profile.name)
        existing_photo = get_local_photo_path(profile.name)
        if existing_photo is not None:
            return CollectOutcome('existing_with_photo', existing_photo)

    if profile.photo_url and download_actress_photo(existing.name, profile.photo_url, profile.photo_source):
        if profile.photo_source:
            repo.update_fields(existing.name, {'photo_source': profile.photo_source})
        invalidate_actress(existing.name)
        return CollectOutcome('photo_added', get_local_photo_path(existing.name))
    return CollectOutcome('no_data')


def auto_collect_actress(name, *, fetch=_fetch_profile):
    """Collect a profile or fill a missing photo; never replace favorite metadata."""
    try:
        return _collect(name, fetch)
    except Exception:
        logger.exception('Automatic actress collection failed')
        return CollectOutcome('error')
