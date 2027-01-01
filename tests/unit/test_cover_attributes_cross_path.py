"""同一個檔名，整理、掃描、補資料、唯讀產出四條路算出同一組屬性標籤（中文字幕、無碼破解、LTX…）。"""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.cover_attributes import ATTRIBUTE_TABLE
from core.database import Video
from core.enricher import enrich_single
from core.gallery_scanner import VideoScanner
from core.organizer import organize_file
from core.path_utils import to_file_uri
from core.readonly_producer import enrich_one_readonly

_ATTR_TAGS = frozenset(rule.canonical_tag for rule in ATTRIBUTE_TABLE)
_CONFIG = {"create_folder": False, "filename_format": "{num} {title}", "folder_format": "", "max_title_length": 50,
           "max_filename_length": 60, "suffix_keywords": ["-cd1", "-4k", "-uc"], "external_manager": "off",
           "download_cover": False, "download_sample_images": False, "create_nfo": True}


def _card(tags):
    return {"number": "ABC-123", "title": "一般標題", "actors": [], "tags": list(tags), "maker": "M",
            "date": "2024-01-15", "cover": "", "url": "", "sample_images": [], "source": "javbus"}


def _nfo_tags(nfo):
    return re.findall(r"<tag>(.*?)</tag>", nfo.read_text(encoding="utf-8"))


def _four_paths(app, filename, tags=()):
    """回傳四條路各自寫出（或讀出）的標籤。"""
    organize = app.film(app.media / "organize" / filename)
    done = organize_file(str(organize), _card(tags), dict(_CONFIG))
    assert done["success"], done

    genres = "".join(f"<genre>{t}</genre>" for t in tags)
    scanned = VideoScanner().scan_file(str(app.film(app.media / "scan" / filename, nfo=genres or None)))

    video = app.film(app.media / "enrich" / filename)
    result = enrich_single(file_path=str(video), number="ABC-123", mode="fill_missing", write_cover=False,
                           scraper_data=_card(tags))
    assert result.success, result.error

    source = app.film(app.media / "source" / filename)
    out = app.media / "out"
    out.mkdir()
    uri = to_file_uri(str(source))
    repo = app.repo()
    repo.upsert(Video(path=uri, number="ABC-123"))
    produced = enrich_one_readonly(
        repo_factory=lambda: repo, ro_source=SimpleNamespace(name="ro"), output_root=str(out),
        output_uri=to_file_uri(str(out)), canonical=uri, file_path=uri, number="ABC-123", scraper_cfg=dict(_CONFIG),
        path_mappings={}, action="rescrape", scraper_data=_card(tags), write_cover=False, overwrite_existing=False)
    assert produced.success, produced.error
    readonly_nfo, = out.rglob("*.nfo")

    return {"organize": _nfo_tags(Path(done["nfo_path"])),
            "scan": [g.strip() for g in (scanned.genre or "").split(",") if g.strip()],
            "enrich": _nfo_tags(video.with_suffix(".nfo")),
            "readonly": _nfo_tags(readonly_nfo)}


@pytest.mark.parametrize("filename, expected", [
    ("ABP-999-UC.mp4", {"無碼破解", "中文字幕"}),
    ("ABC-123-cd1.mp4", set()),
    ("SNIS-542-U.ltx.mp4", {"無碼破解", "LTX"}),
    ("SNIS-542_LTX.mp4", {"無碼破解", "LTX"}),
])
def test_attribute_tags_are_the_same_on_every_path(app_sandbox, filename, expected):
    got = _four_paths(app_sandbox, filename)

    assert {path: set(tags) & _ATTR_TAGS for path, tags in got.items()} == dict.fromkeys(got, expected)


def test_plain_file_name_keeps_the_tags_as_they_were(app_sandbox):
    got = _four_paths(app_sandbox, "ABC-123.mp4", tags=["巨乳", "OL"])

    assert got == dict.fromkeys(got, ["巨乳", "OL"])
