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


def test_readonly_fetch_samples_skips_no_sample_source_and_stops(client, mocker, monkeypatch, tmp_path):
    from pathlib import Path
    from unittest.mock import MagicMock

    asked = []
    samples = {"javbus": ["https://example.com/jb1.jpg"], "jav321": ["https://example.com/j321.jpg"]}
    _setup_source_layer(monkeypatch, asked, samples)
    source = MagicMock()
    source.path = str(tmp_path)
    config = {"gallery": {"directories": [{"path": str(tmp_path), "readonly": True}], "path_mappings": {}},
              "search": {}, "scraper": {}}
    mocker.patch("web.routers.scraper.load_config", return_value=config)
    mocker.patch("web.routers.scraper.resolve_owning_output_root", return_value=(source, "/out/ro", "file:///out/ro"))
    produce = mocker.patch("web.routers.scraper._produce_one",
                           return_value=(Path("/out/ro/SONE-205"),
                                         {"cover_fs": "", "sample_fs": ["image"], "nfo_mtime": 1.0}))
    mocker.patch("web.routers.scraper.VideoRepository")
    mocker.patch("web.routers.scraper.os.path.exists", return_value=True)
    response = client.post("/api/scraper/fetch-samples",
                           json={"file_path": str(tmp_path / "SONE-205.mp4"), "number": "SONE-205"})
    assert response.status_code == 200
    assert asked == ["dmm", "javbus"]
    assert response.json()["source_used"] == "javbus"
    assert produce.call_args.kwargs["meta"]["source"] == "javbus"
    assert produce.call_args.kwargs["meta"]["sample_images"] == samples["javbus"]
