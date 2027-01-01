import pytest

from core.path_utils import to_file_uri


def _setup(client, app_sandbox, readonly):
    folder = app_sandbox.folder("src", readonly=readonly)
    video = app_sandbox.film(folder / "SONE-205.mp4")
    app_sandbox.sources(dmm=None)
    return {"file_path": to_file_uri(str(video)), "number": "SONE-205"}


@pytest.mark.parametrize("readonly,action", [(True, "ingest"), (True, "rescrape"), (False, None)])
def test_source_not_found_reports_lookup_empty(client, app_sandbox, readonly, action):
    payload = _setup(client, app_sandbox, readonly)
    if action:
        payload["readonly_action"] = action

    response = client.post("/api/enrich-single", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is False
    assert data["reason"] == "not_found"
    assert data["lookup"] == "empty"
    assert app_sandbox.asked == [("dmm", "SONE-205")]
