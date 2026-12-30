from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from core.enricher import EnrichResult
from core.scrapers import javdb_auth
from web.app import app


@pytest.mark.parametrize('case', ['search_auto', 'search_exact', 'search_source', 'stream', 'preview_auto', 'preview_source', 'enrich', 'enrich_readonly', 'samples', 'samples_readonly'])
@pytest.mark.parametrize('manual', [False, True])
def test_scoped_entry_reads_login_only_with_marker(case, manual, javdb_logged_in, mocker):
    seen = []

    def stub(*args, **kwargs):
        seen.append(javdb_auth.get_credential() is not None)
        if case in ('search_auto', 'stream'):
            return []
        if case.startswith(('search_', 'preview_', 'samples_readonly')):
            return None
        return EnrichResult(False, False, False, 0, [], "", None)

    config = {'gallery': {'path_mappings': {}, 'directories': []}, 'search': {}, 'scraper': {}}
    mocker.patch('core.config.load_config', return_value=config)
    mocker.patch('web.routers.scraper.load_config', return_value=config)
    mocker.patch('core.scraper.get_enabled_source_ids', return_value=[])
    mocker.patch('web.routers.scraper._validate_enrich_request')
    readonly = case.endswith('_readonly')
    mocker.patch('web.routers.scraper.resolve_owning_output_root', return_value=(MagicMock(), '/out', 'file:///out') if readonly else None)
    repo = mocker.patch('web.routers.scraper.VideoRepository').return_value
    repo.get_by_folder_uri_prefix.return_value = []
    targets = {'search_auto': 'web.routers.search.smart_search', 'search_exact': 'web.routers.search.search_jav',
               'search_source': 'core.scraper.search_jav_single_source', 'stream': 'web.routers.search.smart_search',
               'preview_auto': 'web.routers.scraper.search_jav', 'preview_source': 'web.routers.scraper.search_jav_single_source',
               'enrich': 'web.routers.scraper.enrich_single', 'enrich_readonly': 'web.routers.scraper.enrich_one_readonly',
               'samples': 'web.routers.scraper.fetch_samples_only', 'samples_readonly': 'web.routers.scraper.search_jav_first_with'}
    mocker.patch(targets[case], side_effect=stub)
    params = {'manual': 1} if manual else {}
    with TestClient(app) as client:
        if case.startswith('search_'):
            params['q'] = 'ABC-001'
            if case != 'search_auto':
                params['mode'] = 'exact'
            if case == 'search_source':
                params['source'] = 'javdb'
            response = client.get('/api/search', params=params)
        elif case == 'stream':
            params['q'] = 'ABC-001'
            response = client.get('/api/search/stream', params=params)
            assert response.text
        elif case.startswith('preview'):
            response = client.post('/api/rescrape/preview', params=params, json={'number': 'ABC-001', 'source': 'javdb' if case.endswith('source') else 'auto'})
        else:
            route = '/api/enrich-single' if case.startswith('enrich') else '/api/scraper/fetch-samples'
            response = client.post(route, params=params, json={'file_path': '/video/ABC-001.mp4', 'number': 'ABC-001'})
    assert response.status_code == 200
    assert seen == [manual]


@pytest.mark.parametrize('case', ['batch_search', 'batch_enrich', 'batch_readonly', 'scrape_single'])
def test_unscoped_entries_ignore_marker(case, javdb_logged_in, mocker):
    seen = []

    def stub(*args, **kwargs):
        seen.append(javdb_auth.get_credential() is not None)
        return [] if case in ('batch_search', 'scrape_single') else EnrichResult(False, False, False, 0, [], "", None)

    config = {'gallery': {'path_mappings': {}, 'directories': []}, 'search': {}, 'scraper': {}}
    mocker.patch('web.routers.scraper.load_config', return_value=config)
    mocker.patch('web.routers.scraper._readonly_source_error', return_value=None)
    mocker.patch('web.routers.scraper.is_path_readonly', return_value=case == 'batch_readonly')
    mocker.patch('web.routers.scraper.resolve_owning_output_root', return_value=(MagicMock(), '/out', 'file:///out'))
    target = {'batch_search': 'web.routers.search.smart_search', 'batch_enrich': 'web.routers.scraper.enrich_single', 'batch_readonly': 'web.routers.scraper.enrich_one_readonly', 'scrape_single': 'web.routers.scraper.smart_search'}[case]
    mocker.patch(target, side_effect=stub)
    item = {'file_path': '/video/ABC-001.mp4', 'number': 'ABC-001'}
    with TestClient(app) as client:
        if case == 'batch_search':
            response = client.post('/api/batch-search?manual=1', json={'numbers': ['ABC-001']})
        elif case == 'scrape_single':
            response = client.post('/api/scrape-single?manual=1', json=item)
        else:
            response = client.post('/api/batch-enrich?manual=1', json={'items': [item], 'mode': 'fill_missing'})
            assert response.text
    assert response.status_code == 200
    assert seen == [False]


def test_openapi_hides_manual():
    paths = app.openapi()['paths']
    for path in ('/api/search', '/api/search/stream', '/api/enrich-single', '/api/rescrape/preview', '/api/scraper/fetch-samples'):
        for operation in paths[path].values():
            assert 'manual' not in [parameter['name'] for parameter in operation.get('parameters', [])]
