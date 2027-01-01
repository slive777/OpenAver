"""javdb 登入權杖只給使用者親手按的入口（`?manual=1`）：在來源被問到的那一刻看讀不讀得到登入。"""
import pytest

from core.scrapers import javdb_auth
from web.app import app


@pytest.fixture
def seen(javdb_logged_in, app_sandbox):
    """只開 javdb；每問一次記一次「這時讀得到登入嗎」。回 (sandbox, 紀錄)。"""
    reads = []

    def ask(_number):
        reads.append(javdb_auth.get_credential() is not None)

    app_sandbox.sources(javdb=ask)
    return app_sandbox, reads


def film(sandbox, readonly=False):
    return str(sandbox.film(sandbox.folder("lib", readonly=readonly) / "ABC-001.mp4"))


def call(client, sandbox, case, params):
    if case.startswith("search_"):
        params = {**params, "q": "ABC-001"}
        if case != "search_auto":
            params["mode"] = "exact"
        if case == "search_source":
            params["source"] = "javdb"
        return client.get("/api/search", params=params)
    if case == "stream":
        return client.get("/api/search/stream", params={**params, "q": "ABC-001"})
    if case.startswith("preview"):
        source = "javdb" if case.endswith("source") else "auto"
        return client.post("/api/rescrape/preview", params=params, json={"number": "ABC-001", "source": source})
    item = {"file_path": film(sandbox, case.endswith("_readonly")), "number": "ABC-001"}
    if case == "batch_search":
        return client.post("/api/batch-search", params=params, json={"numbers": ["ABC-001"]})
    if case == "scrape_single":
        return client.post("/api/scrape-single", params=params, json=item)
    if case.startswith("batch_"):
        return client.post("/api/batch-enrich", params=params, json={"items": [item], "mode": "fill_missing"})
    route = "/api/enrich-single" if case.startswith("enrich") else "/api/scraper/fetch-samples"
    return client.post(route, params=params, json=item)


@pytest.mark.parametrize("case", ["search_auto", "search_exact", "search_source", "stream", "preview_auto",
                                  "preview_source", "enrich", "enrich_readonly", "samples", "samples_readonly"])
@pytest.mark.parametrize("manual", [False, True])
def test_scoped_entry_reads_login_only_with_marker(client, seen, case, manual):
    sandbox, reads = seen
    response = call(client, sandbox, case, {"manual": 1} if manual else {})
    assert response.status_code == 200 and response.text
    assert reads and set(reads) == {manual}


@pytest.mark.parametrize("case", ["batch_search", "batch_enrich", "batch_readonly", "scrape_single"])
def test_unscoped_entries_ignore_marker(client, seen, case):
    sandbox, reads = seen
    response = call(client, sandbox, case, {"manual": 1})
    assert response.status_code == 200 and response.text
    assert reads and set(reads) == {False}


def test_openapi_hides_manual():
    paths = app.openapi()['paths']
    for path in ('/api/search', '/api/search/stream', '/api/enrich-single', '/api/rescrape/preview', '/api/scraper/fetch-samples'):
        for operation in paths[path].values():
            assert 'manual' not in [parameter['name'] for parameter in operation.get('parameters', [])]
