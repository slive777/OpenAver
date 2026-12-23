"""227d-T3: desktop_wall 偏好持久化契約（伺服器端）。"""

import json
import re

from fastapi.testclient import TestClient

from core import config as core_config
from web.app import app

_INJECT_RE = re.compile(r"window\.__SHOWCASE_DESKTOP_WALL__ = (.*);")
_ACTRESS_SORTS = (
    "recent",
    "video_count",
    "name",
    "added_at",
    "age",
    "height",
    "cup",
    "random",
)


def _read_injected_wall(query: str = ""):
    fresh_client = TestClient(app)
    resp = fresh_client.get(f"/showcase{query}")
    assert resp.status_code == 200
    match = _INJECT_RE.search(resp.text)
    assert match is not None, "showcase.html 缺少 window.__SHOWCASE_DESKTOP_WALL__ 注入"
    return json.loads(match.group(1))


def test_desktop_wall_survives_full_save_and_never_reaches_browsers(client):
    assert _read_injected_wall("?oa_shell=windows") == {}
    assert _read_injected_wall() is None

    snapshot = client.get("/api/config").json()["data"]

    last_payload = None
    for sort_key in _ACTRESS_SORTS:
        payload = {
            "mode": "table",
            "cardShape": "poster",
            "infoVisible": False,
            "actressSort": sort_key,
            "actressOrder": "asc",
        }
        resp = client.put("/api/config/desktop-wall", json=payload)
        assert resp.status_code == 200
        assert resp.json() == {"success": True}
        last_payload = payload

    bad_cases = [
        ("mode", "grid-invalid"),
        ("cardShape", "square"),
        ("infoVisible", "false"),
        ("actressSort", "unknown"),
        ("actressOrder", "up"),
    ]
    for field, bad_value in bad_cases:
        bad_payload = dict(last_payload, **{field: bad_value})
        resp = client.put("/api/config/desktop-wall", json=bad_payload)
        assert resp.status_code == 422

    save_resp = client.put("/api/config", json=snapshot)
    assert save_resp.status_code == 200
    assert save_resp.json()["success"] is True

    assert _read_injected_wall("?oa_shell=mac") == last_payload
    assert _read_injected_wall() is None

    core_config.mutate_config(lambda cfg: cfg.update({"desktop_wall": "corrupt"}))
    assert _read_injected_wall("?oa_shell=windows") == {}
