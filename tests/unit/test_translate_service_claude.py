"""
test_translate_service_claude.py — ClaudeTranslateService 與工廠 claude 分支

mock patch 使用端 core.anthropic_client.httpx.AsyncClient（service 經 client 發請求）。
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.translate_service import (
    ClaudeTranslateService,
    OpenAICompatibleTranslateService,
    build_cloud_translate_prompt,
)


FAKE_KEY = "sk-ant-test-fake-key-not-real"


def _ok_response(text="繁中譯文"):
    resp = MagicMock()
    resp.status_code = 200
    resp.reason_phrase = "OK"
    resp.json.return_value = {
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": text}],
    }
    return resp


def _mock_client(post_return=None, post_side_effect=None):
    client = MagicMock()
    if post_side_effect is not None:
        client.post = AsyncMock(side_effect=post_side_effect)
    else:
        client.post = AsyncMock(return_value=post_return)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


# ============ ja 短路 ============


@pytest.mark.asyncio
async def test_translate_single_ja_does_not_call_api():
    """target_language=ja → 回原標題且 post 未被呼叫"""
    service = ClaudeTranslateService({"api_key": FAKE_KEY, "model": "claude-haiku-5-5"}, "ja")
    client = _mock_client(post_return=_ok_response())
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        result = await service.translate_single("オリジナルタイトル")
    assert result == "オリジナルタイトル"
    client.post.assert_not_called()


# ============ 缺金鑰 / 預設模型 / 工廠 ============


# ============ 成功／失敗降級 ============


@pytest.mark.asyncio
async def test_translate_single_success():
    service = ClaudeTranslateService({"api_key": FAKE_KEY}, "zh-TW")
    client = _mock_client(post_return=_ok_response("  新人女演員出道  "))
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        result = await service.translate_single("新人女優デビュー")
    assert result == "新人女演員出道"


@pytest.mark.asyncio
async def test_translate_single_http_error_returns_empty():
    resp = MagicMock()
    resp.status_code = 401
    resp.reason_phrase = "Unauthorized"
    resp.json.return_value = {
        "type": "error",
        "error": {"type": "authentication_error", "message": "bad key"},
    }
    service = ClaudeTranslateService({"api_key": FAKE_KEY}, "zh-TW")
    client = _mock_client(post_return=resp)
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        result = await service.translate_single("テスト")
    assert result == ""


@pytest.mark.asyncio
async def test_translate_batch_calls_single_per_title():
    service = ClaudeTranslateService({"api_key": FAKE_KEY}, "zh-TW")
    results_map = {"A": "甲", "B": "乙"}

    async def fake_single(title, context=None):
        return results_map[title]

    service.translate_single = fake_single
    out = await service.translate_batch(["A", "B"])
    assert out == ["甲", "乙"]


# ============ CD-170-4 prompt 等價 ============


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en"])
async def test_build_cloud_translate_prompt_matches_openai(lang):
    """OpenAI 實際送出的 prompt 等於 build_cloud_translate_prompt 輸出"""
    title = "新人女優デビュー"
    expected = build_cloud_translate_prompt(title, lang)

    service = OpenAICompatibleTranslateService(
        {"base_url": "http://localhost/v1", "api_key": "", "model": "m"},
        lang,
    )
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [{"message": {"content": "x"}}]
    }
    mock_response.raise_for_status = MagicMock()

    client = MagicMock()
    client.post = AsyncMock(return_value=mock_response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    with patch("core.translate_service.httpx.AsyncClient", return_value=client):
        await service.translate_single(title)

    sent = client.post.call_args.kwargs["json"]["messages"][0]["content"]
    assert sent == expected




# ============ 218-T1 freeze: Claude 標題 payload + 錯誤分類 ============

from core.cloud_translate import TranslateError

_FROZEN_TITLE = '新人女優デビュー'

_FROZEN_CLAUDE_TITLE = {'en': {'json': {'max_tokens': 1024,
                 'messages': [{'content': '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，Translate the '
                                          'following title to English。\n'
                                          '\n'
                                          '原文：\n'
                                          '新人女優デビュー\n'
                                          '\n'
                                          '翻譯要求：\n'
                                          '1. This is a database translation task, do not generate '
                                          'new content\n'
                                          '2. Use natural English\n'
                                          '3. Keep it concise, under 80 characters\n'
                                          '4. Output only the translation, no explanations\n',
                               'role': 'user'}],
                 'model': 'claude-haiku-5-5',
                 'output_config': {'effort': 'low'}},
        'timeout': 30,
        'url': 'https://api.anthropic.com/v1/messages'},
 'ko': {'json': {'max_tokens': 1024,
                 'messages': [{'content': '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，다음 제목을 한국어로 번역하세요。\n'
                                          '\n'
                                          '原文：\n'
                                          '新人女優デビュー\n'
                                          '\n'
                                          '翻譯要求：\n'
                                          '1. 기존 데이터베이스 문장의 번역이며 새로운 내용을 만들지 않습니다\n'
                                          '2. 자연스러운 한국어를 사용합니다\n'
                                          '3. 간결하게 번역하고 80자 이내로 작성합니다\n'
                                          '4. 번역 결과만 출력하고 설명은 덧붙이지 않습니다\n'
                                          '5. 인명, 브랜드명, 작품 고유명사는 원문을 유지합니다\n',
                               'role': 'user'}],
                 'model': 'claude-haiku-5-5',
                 'output_config': {'effort': 'low'}},
        'timeout': 30,
        'url': 'https://api.anthropic.com/v1/messages'},
 'zh-CN': {'json': {'max_tokens': 1024,
                    'messages': [{'content': '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，请将以下标题翻译为简体中文。\n'
                                             '\n'
                                             '原文：\n'
                                             '新人女優デビュー\n'
                                             '\n'
                                             '翻譯要求：\n'
                                             '1. 这是纯粹的资料库翻译任务，不生成新内容\n'
                                             '2. 使用简体中文\n'
                                             '3. 保持简洁，不超过50字\n'
                                             '4. 只输出翻译结果，不要额外说明\n'
                                             '5. 人名、品牌名保留原文\n',
                                  'role': 'user'}],
                    'model': 'claude-haiku-5-5',
                    'output_config': {'effort': 'low'}},
           'timeout': 30,
           'url': 'https://api.anthropic.com/v1/messages'},
 'zh-TW': {'json': {'max_tokens': 1024,
                    'messages': [{'content': '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，請將以下標題翻譯為繁體中文。\n'
                                             '\n'
                                             '原文：\n'
                                             '新人女優デビュー\n'
                                             '\n'
                                             '翻譯要求：\n'
                                             '1. 這是純粹的資料庫翻譯任務，不生成新內容\n'
                                             '2. 使用繁體中文\n'
                                             '3. 保持簡潔，不超過50字\n'
                                             '4. 只輸出翻譯結果，不要額外說明\n'
                                             '5. 人名、品牌名保留原文\n',
                                  'role': 'user'}],
                    'model': 'claude-haiku-5-5',
                    'output_config': {'effort': 'low'}},
           'timeout': 30,
           'url': 'https://api.anthropic.com/v1/messages'}}


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_claude_title_request_frozen(lang):
    expected = _FROZEN_CLAUDE_TITLE[lang]
    captured = {}

    def AsyncClient(*args, **kwargs):
        captured["timeout"] = kwargs.get("timeout")
        client = _mock_client(post_return=_ok_response("譯文"))
        captured["client"] = client
        return client

    svc = ClaudeTranslateService({"api_key": FAKE_KEY, "model": "claude-haiku-5-5"}, lang)
    with patch("core.anthropic_client.httpx.AsyncClient", side_effect=AsyncClient):
        await svc.translate_or_raise(_FROZEN_TITLE)

    call = captured["client"].post.await_args
    assert captured["timeout"] == expected["timeout"]
    assert call.args[0] == expected["url"]
    assert call.kwargs["json"] == expected["json"]
    assert call.kwargs["json"]["max_tokens"] == 1024
    assert call.kwargs["json"]["output_config"] == {"effort": "low"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,data,expect_kind",
    [
        (
            "max_tokens",
            {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "半截"}]},
            "truncated",
        ),
        (
            "refusal",
            {"stop_reason": "refusal", "content": [{"type": "text", "text": "no"}]},
            "refused",
        ),
        (
            "empty",
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": ""}]},
            "empty_response",
        ),
    ],
)
async def test_claude_title_error_kinds_frozen(name, data, expect_kind):
    resp = MagicMock()
    resp.status_code = 200
    resp.reason_phrase = "OK"
    resp.json.return_value = data
    client = _mock_client(post_return=resp)
    svc = ClaudeTranslateService({"api_key": FAKE_KEY}, "zh-TW")
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        with pytest.raises(TranslateError) as ei:
            await svc.translate_or_raise(_FROZEN_TITLE)
    assert ei.value.kind == expect_kind


# ============ 218-T1：簡介 payload max_tokens／截斷／ja ============

_PLOT_TEXT = "第一段のあらすじです。\n第二段が続きます。"


@pytest.mark.asyncio
async def test_claude_plot_payload_max_tokens():
    """簡介 max_tokens=4096、timeout=60；標題路徑仍 1024／30。"""
    from core.translate_service import build_cloud_plot_prompt

    captured = {}

    def AsyncClient(*args, **kwargs):
        captured.setdefault("timeouts", []).append(kwargs.get("timeout"))
        client = _mock_client(post_return=_ok_response("簡介譯文"))
        captured.setdefault("clients", []).append(client)
        return client

    svc = ClaudeTranslateService({"api_key": FAKE_KEY, "model": "claude-haiku-5-5"}, "zh-TW")
    with patch("core.anthropic_client.httpx.AsyncClient", side_effect=AsyncClient):
        plot_result = await svc.translate_plot_or_raise(_PLOT_TEXT)
        title_result = await svc.translate_or_raise("新人女優デビュー")

    assert plot_result == "簡介譯文"
    assert title_result == "簡介譯文"
    plot_json = captured["clients"][0].post.await_args.kwargs["json"]
    title_json = captured["clients"][1].post.await_args.kwargs["json"]
    assert plot_json["max_tokens"] == 4096
    assert title_json["max_tokens"] == 1024
    assert captured["timeouts"][0] == 60
    assert captured["timeouts"][1] == 30
    assert plot_json["messages"][0]["content"] == build_cloud_plot_prompt(_PLOT_TEXT, "zh-TW")
    assert plot_json["output_config"] == {"effort": "low"}


@pytest.mark.asyncio
async def test_claude_plot_stop_reason_max_tokens_is_truncated():
    resp = MagicMock()
    resp.status_code = 200
    resp.reason_phrase = "OK"
    resp.json.return_value = {
        "stop_reason": "max_tokens",
        "content": [{"type": "text", "text": "半截"}],
    }
    client = _mock_client(post_return=resp)
    svc = ClaudeTranslateService({"api_key": FAKE_KEY}, "zh-TW")
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        with pytest.raises(TranslateError) as ei:
            await svc.translate_plot_or_raise(_PLOT_TEXT)
    assert ei.value.kind == "truncated"


@pytest.mark.asyncio
async def test_claude_plot_ja_zero_calls():
    client = _mock_client(post_return=_ok_response())
    svc = ClaudeTranslateService({"api_key": FAKE_KEY}, "ja")
    with patch("core.anthropic_client.httpx.AsyncClient", return_value=client):
        result = await svc.translate_plot_or_raise(_PLOT_TEXT)
    assert result == _PLOT_TEXT
    client.post.assert_not_called()
