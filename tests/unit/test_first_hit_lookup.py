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
