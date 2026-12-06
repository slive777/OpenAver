from unittest.mock import PropertyMock

import core.scraper as sc
from core.scrapers.models import Video


def _setup_source_layer(monkeypatch, asked, samples):
    monkeypatch.setattr(sc, "get_enabled_source_ids", lambda availability_map=None: ["dmm", "javbus", "jav321"])
    monkeypatch.setattr(sc.metatube_state, "routing_availability_map", lambda: {})
    monkeypatch.setattr(type(sc.metatube_state), "is_connected", PropertyMock(return_value=False))
    monkeypatch.setattr(sc, "is_uncensored_mode_effective", lambda config: False)
    monkeypatch.setattr(sc, "load_config", lambda: {})

    def fake_class(sid):
        class FakeSource:
            def __init__(self, *args, **kwargs):
                pass

            def search(self, term):
                asked.append(sid)
                return Video(number=term, title=sid, source=sid, sample_images=samples.get(sid, []))

        return FakeSource

    for name, sid in [("DMMScraper", "dmm"), ("JavBusScraper", "javbus"),
                      ("JAV321Scraper", "jav321"), ("JavDBScraper", "javdb")]:
        monkeypatch.setattr(sc, name, fake_class(sid))


def test_fetch_samples_skips_no_sample_source_and_stops(tmp_path, monkeypatch):
    from unittest.mock import patch
    from core.enricher import ExtrafanartResult, fetch_samples_only

    asked = []
    samples = {"javbus": ["https://example.com/jb1.jpg"], "jav321": ["https://example.com/j321.jpg"]}
    _setup_source_layer(monkeypatch, asked, samples)
    video = tmp_path / "SONE-205.mp4"
    video.write_bytes(b"video")
    with patch("os.path.exists", return_value=True), patch("core.enricher.VideoRepository"), \
         patch("core.enricher._db_upsert_samples_only"), \
         patch("core.enricher._write_extrafanart", return_value=ExtrafanartResult(["image"], 1, 0)) as write:
        result = fetch_samples_only(str(video), "SONE-205")
    assert asked == ["dmm", "javbus"]
    assert result.success is True
    assert result.source_used == "javbus"
    assert result.extrafanart_written == 1
    assert write.call_args.args[1] == samples["javbus"]


def test_fetch_samples_all_sources_without_samples_is_success_zero(tmp_path, monkeypatch):
    from unittest.mock import patch
    from core.enricher import fetch_samples_only

    asked = []
    _setup_source_layer(monkeypatch, asked, {})
    video = tmp_path / "SONE-205.mp4"
    video.write_bytes(b"video")
    with patch("os.path.exists", return_value=True), patch("core.enricher.VideoRepository"), \
         patch("core.enricher._db_upsert_samples_only"):
        result = fetch_samples_only(str(video), "SONE-205")
    assert asked == ["dmm", "javbus", "jav321"]
    assert result.success is True
    assert result.extrafanart_written == 0
    assert result.source_used == "dmm"
    assert not result.error
