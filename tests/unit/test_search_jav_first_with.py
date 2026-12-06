"""首擊來源順序與停止條件；來源只回傳自家的 card。"""
from unittest.mock import Mock

import pytest

import core.scraper as sc


def setup_routes(monkeypatch, uncensored=False):
    monkeypatch.setattr(sc, 'get_enabled_source_ids', lambda availability_map=None: ['dmm', 'javbus', 'jav321', 'javdb'])
    monkeypatch.setattr(sc.metatube_state, 'routing_availability_map', lambda: {})
    monkeypatch.setattr(sc, 'is_uncensored_mode_effective', lambda config: uncensored)
    monkeypatch.setattr(sc, 'load_config', lambda: {})


@pytest.mark.parametrize('first_has_samples', [False, True])
def test_first_with_skips_no_sample_and_stops(monkeypatch, first_has_samples):
    setup_routes(monkeypatch)
    cards = {'dmm': {'sample_images': ['a'] if first_has_samples else []},
             'javbus': {'sample_images': ['b']}, 'jav321': {'sample_images': ['c']}}
    source = Mock(side_effect=lambda term, sid, *a, **kw: cards.get(sid))
    monkeypatch.setattr(sc, 'search_jav_single_source', source)
    result = sc.search_jav_first_with('ABC-123', lambda card: bool(card.get('sample_images')))
    expected = ['dmm'] if first_has_samples else ['dmm', 'javbus']
    assert result is cards[expected[-1]]
    assert [call.args[1] for call in source.call_args_list] == expected


@pytest.mark.parametrize('found', [True, False])
def test_first_with_all_no_sample_returns_first_card(monkeypatch, found):
    setup_routes(monkeypatch)
    cards = {sid: {'source': sid, 'sample_images': []} for sid in ['dmm', 'javbus', 'jav321', 'javdb']}
    source = Mock(side_effect=lambda term, sid, *a, **kw: cards[sid] if found else None)
    monkeypatch.setattr(sc, 'search_jav_single_source', source)
    assert sc.search_jav_first_with('ABC-123', lambda card: bool(card.get('sample_images'))) is (cards['dmm'] if found else None)
    assert [call.args[1] for call in source.call_args_list] == list(cards)


def test_first_hit_with_javbus_lang_stays_first_hit(monkeypatch):
    setup_routes(monkeypatch)
    source = Mock(side_effect=lambda term, sid, *a, **kw: {'title': 'hit'} if sid == 'javbus' else None)
    monkeypatch.setattr(sc, 'search_jav_single_source', source)
    smart = Mock(return_value=[])
    monkeypatch.setattr(sc, 'smart_search', smart)
    created = []
    class FakeScraper:
        def __init__(self, *args, **kwargs):
            created.append(True)
        def search(self, number):
            return None
    for name in ('DMMScraper', 'JavBusScraper', 'JAV321Scraper'):
        monkeypatch.setattr(sc, name, FakeScraper)
    result = sc.search_jav('ABC-123', source='auto', javbus_lang='zh-tw', first_hit=True)
    assert result == {'title': 'hit', 'original_title': 'hit'}
    assert [call.args[1] for call in source.call_args_list] == ['dmm', 'javbus']
    assert all(call.args[2] == 'zh-tw' for call in source.call_args_list)
    assert smart.call_count == 0
    assert len(created) == 0


@pytest.mark.parametrize('query,uncensored', [('ABC-123', False), ('FC2-PPV-1234567', False), ('ABC-123', True)])
def test_candidate_order_matches_smart_search_first_hit(monkeypatch, query, uncensored):
    setup_routes(monkeypatch, uncensored)
    helper_calls = []
    smart_calls = []
    monkeypatch.setattr(sc, 'search_jav_single_source', lambda term, sid, *a, **kw: helper_calls.append((term, sid)))
    sc.search_jav_first_with(query, lambda card: True)
    monkeypatch.setattr(sc, 'search_jav_single_source', lambda term, sid, *a, **kw: smart_calls.append((term, sid)))
    monkeypatch.setattr(sc, 'search_jav', lambda term, source: smart_calls.append((term, source)))
    sc.smart_search(query, uncensored_mode=uncensored)
    assert helper_calls == smart_calls
    assert helper_calls
    if query.startswith('FC2'):
        assert 'javdb' not in [sid for _, sid in helper_calls]
