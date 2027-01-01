"""171-T3：POST /api/translate 失敗帶 reason（blocked／rate_limited／other）。"""

import pytest

from core.cloud_translate import TranslateError
from web.routers.translate import reset_translate_service


def _post(client):
    return client.post("/api/translate", json={"text": "テスト", "mode": "translate"}).json()


@pytest.mark.parametrize("kind,reason", [("blocked", "blocked"), ("rate_limited", "rate_limited")])
def test_error_kinds_map_to_reason(client, app_sandbox, kind, reason):
    def refuse(_text):
        raise TranslateError(kind, None, "", "x")

    app_sandbox.translates(refuse)
    assert _post(client) == {"success": False, "error": "翻譯結果為空", "reason": reason}


def test_value_error_reason_other(client, app_sandbox):
    app_sandbox.write_config(translate={"enabled": True, "provider": "gemini", "gemini": {"api_key": ""}})
    reset_translate_service()
    data = _post(client)
    assert data["error"] == "翻譯設定錯誤，請檢查 API Key 設定"
    assert data["reason"] == "other"
