import pytest

import core.scraper as sc
from core.scrapers.errors import SourceUnreachable


@pytest.fixture
def chain(monkeypatch):
    monkeypatch.setattr(sc, 'load_config', lambda: {})
    monkeypatch.setattr(sc, 'is_uncensored_mode_effective', lambda config: False)
    monkeypatch.setattr(sc, 'get_javbus_lang', lambda: 'ja')
    monkeypatch.setattr(sc, 'is_uncensored_route', lambda target: False)
    monkeypatch.setattr(sc.metatube_state, 'routing_availability_map', lambda: {})
    monkeypatch.setattr(type(sc.metatube_state), 'is_connected', property(lambda self: False))

    def setup(sources, error=None):
        monkeypatch.setattr(sc, 'get_enabled_source_ids', lambda availability_map=None: sources)

        class Fake:
            def search(self, number):
                if error:
                    raise error
                return None

        for name in ('DMMScraper', 'D2PassScraper', 'HEYZOScraper', 'FC2OfficialScraper', 'AVSOXScraper'):
            monkeypatch.setattr(sc, name, Fake)

    return setup


@pytest.mark.parametrize(('sources', 'expected'), [(['dmm'], 'empty'), ([], 'unknown'), (['metatube:missing'], 'unknown')])
def test_lookup_empty_requires_asked_and_clean(chain, sources, expected):
    chain(sources)
    trace = {}
    assert sc.search_jav('SONE-205', first_hit=True, trace=trace) is None
    assert trace['lookup'] == expected


@pytest.mark.parametrize(('error', 'expected'), [(SourceUnreachable('offline'), 'unreachable'), (TimeoutError('timeout'), 'unknown')])
def test_lookup_not_empty_on_source_error(chain, error, expected):
    chain(['dmm'], error)
    trace = {}
    assert sc.search_jav('SONE-205', first_hit=True, trace=trace) is None
    assert trace['lookup'] == expected


@pytest.mark.parametrize(('number', 'uncensored'), [('SONE-205', True), ('not a number', False)])
def test_lookup_unknown_on_unverifiable_path(chain, monkeypatch, number, uncensored):
    chain([])
    monkeypatch.setattr(sc, 'is_uncensored_mode_effective', lambda config: uncensored)
    trace = {}
    assert sc.search_jav(number, first_hit=True, trace=trace) is None
    assert trace['lookup'] == 'unknown'


def test_write_failure_does_not_report_empty_lookup(chain, monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    import core.enricher as enricher
    from tests.unit.test_enricher import _make_video

    chain(['dmm'])
    video_path = tmp_path / 'SONE-205.mp4'
    video_path.write_bytes(b'video')
    repo = MagicMock()
    repo.get_by_numbers.return_value = {'SONE-205': [_make_video(title='[SONE-205]')]}
    repo.get_by_path.return_value = None
    monkeypatch.setattr(enricher, 'VideoRepository', lambda: repo)

    def fail_write(**kwargs):
        raise PermissionError('denied')

    monkeypatch.setattr(enricher, '_write_nfo', fail_write)
    result = enricher.enrich_single(str(video_path), 'SONE-205', mode='fill_missing', write_cover=False)
    assert result.reason == 'error'
    assert result.lookup is None
