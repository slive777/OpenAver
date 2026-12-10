"""
翻譯 API 日文跳過邏輯測試
"""

import httpx
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock
from web.app import app


client = TestClient(app)

CFG = {"translate": {"enabled": True}}

# ≥60 非空白字元、含日文假名——拒收分支用（長度下限才適用）
_PLOT_JP = (
    "これはテスト用の長い日本語あらすじです。"
    "判定の長さ下限を満たすために六十文字以上必要です。"
    "あいうえおかきくけこさしすせそたちつてと。"
)
_PLOT_GOOD = (
    "這是一段足夠長的繁體中文譯文，用來通過簡介壞譯判定的長度下限檢查。"
    "這是一段足夠長的繁體中文譯文，用來通過簡介壞譯判定的長度下限檢查。"
)
_PLOT_REFUSAL = "抱歉，我無法翻譯這段內容。"


def _svc(title_return="標題譯文", plot_return=_PLOT_GOOD):
    svc = AsyncMock()
    svc.translate_or_raise = AsyncMock(return_value=title_return)
    svc.translate_plot_or_raise = AsyncMock(return_value=plot_return)
    return svc


class TestTranslateSkipNonJapanese:
    """測試 /api/translate 跳過非日文"""

    @patch("web.routers.translate.load_config")
    def test_skip_chinese_only(self, mock_config):
        """純中文應被跳過"""
        mock_config.return_value = {"translate": {"enabled": True}}

        response = client.post("/api/translate", json={
            "text": "中文標題沒有日文",
            "mode": "translate"
        })
        assert response.status_code == 200
        data = response.json()
        assert data.get("skipped") is True
        assert data.get("success") is True  # 新增：驗證 success 欄位
        assert data.get("reason") == "no_japanese"
        assert data.get("original") == "中文標題沒有日文"


    @patch("web.routers.translate.httpx.AsyncClient")
    @patch("web.routers.translate.load_config")
    def test_not_skip_optimize_mode(self, mock_config, mock_async_client):
        """optimize 模式不應跳過"""
        mock_config.return_value = {"translate": {"enabled": True, "ollama": {"url": "http://localhost:11434", "model": "test"}}}

        # Mock 掉 Ollama HTTP 呼叫，立即拋 ConnectError，避免空等 60 秒 timeout。
        # 本測試只驗「optimize 模式不被 skip」，不在意翻譯實際結果。
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=httpx.ConnectError("no ollama"))
        mock_async_client.return_value.__aenter__.return_value = mock_client

        response = client.post("/api/translate", json={
            "text": "中文標題",
            "mode": "optimize"
        })
        # 不應返回 skipped（即使後端因無 Ollama 而失敗，也不能是 skipped）
        data = response.json()
        assert data.get("skipped") is not True


class TestTranslateBatchSkip:
    """測試 /api/translate-batch 過濾非日文"""

    @patch("web.routers.translate.get_translate_service")
    @patch("web.routers.translate.load_config")
    def test_batch_skip_non_japanese(self, mock_config, mock_service):
        """批次翻譯應跳過非日文標題"""
        mock_config.return_value = {"translate": {"enabled": True, "batch_size": 10}}

        # Mock translate service
        mock_translate = AsyncMock()
        mock_translate.translate_batch = AsyncMock(return_value=["翻譯結果"])
        mock_service.return_value = mock_translate

        response = client.post("/api/translate-batch", json={
            "titles": [
                "これはテスト",     # 日文，應翻譯
                "中文標題",          # 中文，應跳過
                "English Title"      # 英文，應跳過
            ]
        })
        assert response.status_code == 200
        data = response.json()

        # 應該只翻譯 1 個日文標題
        assert data["skipped"] == 2  # 2 個非日文
        assert data["translations"][1] == "中文標題"  # 保持原文
        assert data["translations"][2] == "English Title"  # 保持原文


class TestTranslateDisabled:
    """測試翻譯功能關閉時的回應"""

    @patch("web.routers.translate.load_config")
    def test_translate_disabled_returns_error(self, mock_config):
        """translate.enabled = False 時應回傳 success=False 且含錯誤訊息"""
        mock_config.return_value = {"translate": {"enabled": False}}
        response = client.post("/api/translate", json={
            "text": "テスト", "mode": "translate"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert "翻譯功能未啟用" in data["error"]


# ============ 218-T2：kind 分流＋簡介拒收 ============

@pytest.mark.parametrize("payload_extra", [
    {},                          # kind 省略 → 預設 title
    {"kind": "title"},           # 明帶 title
    {"kind": "plot", "mode": "optimize"},  # optimize 忽略 kind
])
def test_translate_kind_title_never_calls_plot_method(payload_extra):
    """標題路徑／optimize：translate_or_raise 走原路，translate_plot_or_raise 零呼叫。"""
    svc = _svc()
    mode = payload_extra.get("mode", "translate")
    body = {
        "text": "テストタイトル",
        "mode": mode,
        "actors": ["女優A"],
        "number": "X-1",
    }
    body.update(payload_extra)

    if mode == "optimize":
        # optimize 走 Ollama HTTP；mock 掉避免真連外空等
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=httpx.ConnectError("no ollama"))
        with patch("web.routers.translate.load_config", return_value={
                 "translate": {"enabled": True, "ollama": {"url": "http://localhost:11434", "model": "test"}}}), \
             patch("web.routers.translate.get_translate_service", return_value=svc), \
             patch("web.routers.translate.httpx.AsyncClient") as mock_async_client:
            mock_async_client.return_value.__aenter__.return_value = mock_client
            resp = client.post("/api/translate", json=body)
        assert resp.json().get("skipped") is not True
        svc.translate_plot_or_raise.assert_not_called()
        assert svc.translate_plot_or_raise.await_count == 0
        return

    with patch("web.routers.translate.load_config", return_value=CFG), \
         patch("web.routers.translate.get_translate_service", return_value=svc):
        data = client.post("/api/translate", json=body).json()

    assert data == {"success": True, "result": "標題譯文", "mode": "translate"}
    svc.translate_or_raise.assert_awaited_once_with(
        "テストタイトル", {"actors": ["女優A"], "number": "X-1"}
    )
    svc.translate_plot_or_raise.assert_not_called()
    assert svc.translate_plot_or_raise.await_count == 0


@pytest.mark.parametrize("bad_result,number,expect_number", [
    (_PLOT_REFUSAL, "X-1", "X-1"),
    ("", None, "-"),
])
def test_translate_kind_plot_rejects_bad_translation(bad_result, number, expect_number, caplog):
    """kind=plot：壞譯（拒答短句／空）→ success:false + WARNING；正常譯文放行且無 WARNING。"""
    svc = _svc(plot_return=bad_result)
    body = {"text": _PLOT_JP, "mode": "translate", "kind": "plot"}
    if number is not None:
        body["number"] = number

    with patch("web.routers.translate.load_config", return_value=CFG), \
         patch("web.routers.translate.get_translate_service", return_value=svc), \
         caplog.at_level("WARNING"):
        data = client.post("/api/translate", json=body).json()

    assert data == {"success": False, "error": "翻譯失敗", "reason": "other"}
    svc.translate_plot_or_raise.assert_awaited_once()
    svc.translate_or_raise.assert_not_called()
    assert "簡介譯文被拒收" in caplog.text
    assert f"number={expect_number}" in caplog.text

    # 正常譯文放行格：無該 WARNING
    svc_ok = _svc(plot_return=_PLOT_GOOD)
    with patch("web.routers.translate.load_config", return_value=CFG), \
         patch("web.routers.translate.get_translate_service", return_value=svc_ok), \
         caplog.at_level("WARNING"):
        caplog.clear()
        ok = client.post("/api/translate", json={
            "text": _PLOT_JP, "mode": "translate", "kind": "plot", "number": "Y-2",
        }).json()
    assert ok == {"success": True, "result": _PLOT_GOOD, "mode": "translate"}
    assert "簡介譯文被拒收" not in caplog.text
    svc_ok.translate_plot_or_raise.assert_awaited_once()
    svc_ok.translate_or_raise.assert_not_called()


