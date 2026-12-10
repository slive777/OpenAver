"""
test_translate_service.py - 翻譯服務抽象層單元測試

測試範圍：
- 工廠函數 create_translate_service()
- 配置默認值處理
- 錯誤處理（未知 provider、未實現 provider）
- 語言 prompt 組裝（TestLanguagePrompts）
- ja 短路機制（TestTranslateSingleJaShortCircuit）

注意：實際 Ollama API 調用測試放在 tests/smoke/test_translate_live.py
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from core.translate_service import (
    OllamaTranslateService,
    GeminiTranslateService,
    OpenAICompatibleTranslateService,
    create_translate_service
)


# ============ 工廠函數測試 ============

class TestCreateTranslateService:
    """測試工廠函數"""

    def test_factory_ollama(self):
        """Ollama provider 正確創建實例"""
        config = {
            "provider": "ollama",
            "ollama": {
                "url": "http://localhost:11434",
                "model": "qwen3:8b"
            }
        }
        service = create_translate_service(config)

        assert isinstance(service, OllamaTranslateService)
        assert service.ollama_url == "http://localhost:11434"
        assert service.model == "qwen3:8b"


    def test_factory_gemini_missing_api_key(self):
        """Gemini provider 缺少 API Key 拋出 ValueError"""
        config = {"provider": "gemini", "gemini": {}}

        with pytest.raises(ValueError) as exc_info:
            create_translate_service(config)

        assert "API Key" in str(exc_info.value)


# ============ OllamaTranslateService 配置測試 ============

class TestOllamaTranslateServiceConfig:
    """測試 Ollama 服務配置處理"""


    def test_url_trailing_slash_removed(self):
        """URL 尾斜線自動移除"""
        config = {"url": "http://localhost:11434/"}
        service = OllamaTranslateService(config)

        assert service.ollama_url == "http://localhost:11434"


# ============ 抽象類測試 ============


# ============ 語言 prompt 組裝測試 ============


# ============ ja 短路測試 ============


# ============ OpenAICompatibleTranslateService 測試 ============

class TestOpenAICompatibleTranslateService:
    """測試 OpenAI Compatible 翻譯服務"""


    @pytest.mark.asyncio
    async def test_translate_single_bad_response(self):
        """mock 200 + {error: ...}（無 choices）→ 回 ''"""
        service = OpenAICompatibleTranslateService(
            {"base_url": "http://localhost/v1", "model": "m"},
            "zh-TW"
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"error": "model not found"}
        mock_response.raise_for_status = MagicMock()

        mock_client_instance = MagicMock()
        mock_client_instance.post = AsyncMock(return_value=mock_response)
        mock_client_instance.__aenter__ = AsyncMock(return_value=mock_client_instance)
        mock_client_instance.__aexit__ = AsyncMock(return_value=False)

        with patch("core.translate_service.httpx.AsyncClient", return_value=mock_client_instance):
            result = await service.translate_single("テスト")

        assert result == ""


# ============ OllamaTranslateService._clean_output 純字串測試 ============

class TestOllamaCleanOutput:
    """測試 _clean_output 字串清理行為（純邏輯，零 mock）"""

    def setup_method(self):
        self.service = OllamaTranslateService({})


    def test_strip_think_tag(self):
        """<think>...</think> 標籤應被移除，保留後面的翻譯"""
        assert self.service._clean_output('<think>思考過程</think>翻譯結果') == '翻譯結果'

    def test_strip_korean_translation_prefix(self):
        assert self.service._clean_output('번역: 한국어 결과') == '한국어 결과'


# ============ OllamaTranslateService._parse_batch_output 純字串測試 ============

class TestOllamaParseBatchOutput:
    """測試 _parse_batch_output 批次輸出解析（純邏輯，零 mock）"""

    def setup_method(self):
        self.service = OllamaTranslateService({})


# ============ GeminiTranslateService.translate_single 四分支測試 ============

class TestGeminiTranslateSingleBranches:
    """測試 Gemini translate_single 四個回應分支（mock httpx，零真連線）

    mock 模式沿用 TestOpenAICompatibleTranslateService：
    patch("core.translate_service.httpx.AsyncClient", return_value=mock_client_instance)
    mock_client_instance 支援 async with（__aenter__/__aexit__），
    resp 物件有 .raise_for_status()（no-op）與 .json()。
    target_language 使用預設 zh-TW，避免 :230-231 ja 短路。
    """

    def _make_service(self):
        return GeminiTranslateService({"api_key": "fake-key-for-test"}, "zh-TW")

    def _make_mock_client(self, json_data):
        """建立支援 async with 的 httpx mock，回傳指定 json_data"""
        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = json_data

        mock_client_instance = MagicMock()
        mock_client_instance.post = AsyncMock(return_value=mock_response)
        mock_client_instance.__aenter__ = AsyncMock(return_value=mock_client_instance)
        mock_client_instance.__aexit__ = AsyncMock(return_value=False)
        return mock_client_instance


class TestProperNounRule:
    """172-T6：zh-TW／zh-CN 翻譯 prompt 要求人名、品牌名保留原文"""

    RULE = "人名、品牌名保留原文"

    def _check_cloud(self, lang, rule4):
        from core.translate_service import LANGUAGE_PROMPTS, build_cloud_translate_prompt
        rules = LANGUAGE_PROMPTS[lang]["gemini_rules"]
        prompt = build_cloud_translate_prompt("新人女優デビュー", lang)
        assert self.RULE in rules
        assert self.RULE in prompt
        assert rule4 in rules
        assert rules.index(rule4) < rules.index(self.RULE)
        assert rule4 in prompt
        assert prompt.index(rule4) < prompt.index(self.RULE)

    def _check_ollama(self, lang, lang_name):
        from core.translate_service import LANGUAGE_PROMPTS
        system = LANGUAGE_PROMPTS[lang]["ollama_system"]
        assert self.RULE in system
        assert lang_name in system
        assert "人名、品牌名除外" in system

    def test_zh_tw_gemini_rules_keep_proper_nouns(self):
        self._check_cloud("zh-TW", "4. 只輸出翻譯結果，不要額外說明")

    def test_korean_prompt_targets_korean(self):
        from core.translate_service import LANGUAGE_PROMPTS, build_cloud_translate_prompt

        assert "한국어" in LANGUAGE_PROMPTS["ko"]["ollama_system"]
        prompt = build_cloud_translate_prompt("新人女優デビュー", "ko")
        assert "한국어" in prompt
        assert "인명" in prompt


    def test_zh_tw_ollama_system_keep_proper_nouns(self):
        self._check_ollama("zh-TW", "繁體中文")


# ============ 218-T1 freeze: Gemini／OpenAI 標題 prompt + 錯誤分類 ============

_FROZEN_TITLE = '新人女優デビュー'

_FROZEN_GEMINI_TITLE = {'en': {'args': ('fake-gemini-key',
                 'gemini-flash-lite-latest',
                 '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，Translate the following title to English。\n'
                 '\n'
                 '原文：\n'
                 '新人女優デビュー\n'
                 '\n'
                 '翻譯要求：\n'
                 '1. This is a database translation task, do not generate new content\n'
                 '2. Use natural English\n'
                 '3. Keep it concise, under 80 characters\n'
                 '4. Output only the translation, no explanations\n'),
        'kwargs': {'timeout': 60}},
 'ko': {'args': ('fake-gemini-key',
                 'gemini-flash-lite-latest',
                 '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，다음 제목을 한국어로 번역하세요。\n'
                 '\n'
                 '原文：\n'
                 '新人女優デビュー\n'
                 '\n'
                 '翻譯要求：\n'
                 '1. 기존 데이터베이스 문장의 번역이며 새로운 내용을 만들지 않습니다\n'
                 '2. 자연스러운 한국어를 사용합니다\n'
                 '3. 간결하게 번역하고 80자 이내로 작성합니다\n'
                 '4. 번역 결과만 출력하고 설명은 덧붙이지 않습니다\n'
                 '5. 인명, 브랜드명, 작품 고유명사는 원문을 유지합니다\n'),
        'kwargs': {'timeout': 60}},
 'zh-CN': {'args': ('fake-gemini-key',
                    'gemini-flash-lite-latest',
                    '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，请将以下标题翻译为简体中文。\n'
                    '\n'
                    '原文：\n'
                    '新人女優デビュー\n'
                    '\n'
                    '翻譯要求：\n'
                    '1. 这是纯粹的资料库翻译任务，不生成新内容\n'
                    '2. 使用简体中文\n'
                    '3. 保持简洁，不超过50字\n'
                    '4. 只输出翻译结果，不要额外说明\n'
                    '5. 人名、品牌名保留原文\n'),
           'kwargs': {'timeout': 60}},
 'zh-TW': {'args': ('fake-gemini-key',
                    'gemini-flash-lite-latest',
                    '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，請將以下標題翻譯為繁體中文。\n'
                    '\n'
                    '原文：\n'
                    '新人女優デビュー\n'
                    '\n'
                    '翻譯要求：\n'
                    '1. 這是純粹的資料庫翻譯任務，不生成新內容\n'
                    '2. 使用繁體中文\n'
                    '3. 保持簡潔，不超過50字\n'
                    '4. 只輸出翻譯結果，不要額外說明\n'
                    '5. 人名、品牌名保留原文\n'),
           'kwargs': {'timeout': 60}}}

_FROZEN_OPENAI_TITLE = {'en': {'args': ('http://localhost/v1',
                 'fake-openai-key',
                 'gpt-4o-mini',
                 '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，Translate the following title to English。\n'
                 '\n'
                 '原文：\n'
                 '新人女優デビュー\n'
                 '\n'
                 '翻譯要求：\n'
                 '1. This is a database translation task, do not generate new content\n'
                 '2. Use natural English\n'
                 '3. Keep it concise, under 80 characters\n'
                 '4. Output only the translation, no explanations\n'),
        'kwargs': {'timeout': 60}},
 'ko': {'args': ('http://localhost/v1',
                 'fake-openai-key',
                 'gpt-4o-mini',
                 '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，다음 제목을 한국어로 번역하세요。\n'
                 '\n'
                 '原文：\n'
                 '新人女優デビュー\n'
                 '\n'
                 '翻譯要求：\n'
                 '1. 기존 데이터베이스 문장의 번역이며 새로운 내용을 만들지 않습니다\n'
                 '2. 자연스러운 한국어를 사용합니다\n'
                 '3. 간결하게 번역하고 80자 이내로 작성합니다\n'
                 '4. 번역 결과만 출력하고 설명은 덧붙이지 않습니다\n'
                 '5. 인명, 브랜드명, 작품 고유명사는 원문을 유지합니다\n'),
        'kwargs': {'timeout': 60}},
 'zh-CN': {'args': ('http://localhost/v1',
                    'fake-openai-key',
                    'gpt-4o-mini',
                    '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，请将以下标题翻译为简体中文。\n'
                    '\n'
                    '原文：\n'
                    '新人女優デビュー\n'
                    '\n'
                    '翻譯要求：\n'
                    '1. 这是纯粹的资料库翻译任务，不生成新内容\n'
                    '2. 使用简体中文\n'
                    '3. 保持简洁，不超过50字\n'
                    '4. 只输出翻译结果，不要额外说明\n'
                    '5. 人名、品牌名保留原文\n'),
           'kwargs': {'timeout': 60}},
 'zh-TW': {'args': ('http://localhost/v1',
                    'fake-openai-key',
                    'gpt-4o-mini',
                    '你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，請將以下標題翻譯為繁體中文。\n'
                    '\n'
                    '原文：\n'
                    '新人女優デビュー\n'
                    '\n'
                    '翻譯要求：\n'
                    '1. 這是純粹的資料庫翻譯任務，不生成新內容\n'
                    '2. 使用繁體中文\n'
                    '3. 保持簡潔，不超過50字\n'
                    '4. 只輸出翻譯結果，不要額外說明\n'
                    '5. 人名、品牌名保留原文\n'),
           'kwargs': {'timeout': 60}}}


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_gemini_title_request_frozen(lang):
    expected = _FROZEN_GEMINI_TITLE[lang]
    captured = {}

    async def fake(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return "譯文"

    svc = GeminiTranslateService(
        {"api_key": "fake-gemini-key", "model": "gemini-flash-lite-latest"}, lang
    )
    with patch("core.translate_service.gemini_client.request_translation", side_effect=fake):
        await svc.translate_or_raise(_FROZEN_TITLE)
    assert captured["args"] == expected["args"]
    assert captured["kwargs"] == expected["kwargs"]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_openai_title_request_frozen(lang):
    expected = _FROZEN_OPENAI_TITLE[lang]
    captured = {}

    async def fake(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return "譯文"

    svc = OpenAICompatibleTranslateService(
        {"base_url": "http://localhost/v1", "api_key": "fake-openai-key", "model": "gpt-4o-mini"},
        lang,
    )
    with patch("core.translate_service.openai_client.request_translation", side_effect=fake):
        await svc.translate_or_raise(_FROZEN_TITLE)
    assert captured["args"] == expected["args"]
    assert captured["kwargs"] == expected["kwargs"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,target,make_svc",
    [
        (
            "gemini",
            "core.translate_service.gemini_client.request_translation",
            lambda: GeminiTranslateService({"api_key": "fake-gemini-key"}, "zh-TW"),
        ),
        (
            "openai",
            "core.translate_service.openai_client.request_translation",
            lambda: OpenAICompatibleTranslateService(
                {"base_url": "http://localhost/v1", "api_key": "fake-openai-key", "model": "m"},
                "zh-TW",
            ),
        ),
    ],
    ids=["gemini", "openai"],
)
async def test_cloud_title_error_kinds_frozen(provider, target, make_svc):
    from core.cloud_translate import TranslateError

    te = TranslateError("auth_failed", 401, "authentication_error", "bad")
    with patch(target, AsyncMock(side_effect=te)):
        with pytest.raises(TranslateError) as ei:
            await make_svc().translate_or_raise(_FROZEN_TITLE)
    assert ei.value.kind == "auth_failed"

    with patch(target, AsyncMock(side_effect=RuntimeError("boom"))):
        with pytest.raises(TranslateError) as ei:
            await make_svc().translate_or_raise(_FROZEN_TITLE)
    assert ei.value.kind == "api_error"


# ============ 218-T1：簡介 prompt 形狀＋ja 零呼叫（Gemini／OpenAI） ============

_FORBIDDEN_BRIEF = (
    "簡潔",
    "简洁",
    "不超過50字",
    "不超过50字",
    "80",
    "concise",
    "under 80",
    "간결",
    "80자",
    "簡短",
    "brief",
)

_PLOT_MARKERS = {
    "zh-TW": ("繁體中文", "逐句", "換行", "人名", "品牌"),
    "zh-CN": ("简体中文", "逐句", "换行", "人名", "品牌"),
    "en": ("English", "sentence", "line break", "proper noun"),
    "ko": ("한국어", "문장", "줄바꿈", "인명"),
}

_PLOT_TEXT = "第一段のあらすじです。\n第二段が続きます。"


def _assert_no_brief(text: str):
    lowered = text.lower()
    for token in _FORBIDDEN_BRIEF:
        assert token.lower() not in lowered, f"forbidden {token!r} in {text!r}"


@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
def test_cloud_plot_prompt_shape(lang):
    from core.translate_service import LANGUAGE_PROMPTS, build_cloud_plot_prompt

    prompt = build_cloud_plot_prompt(_PLOT_TEXT, lang)
    assert "你是專業的影視資料庫管理員與翻譯引擎" in prompt
    assert "這是既有日文文字的逐字翻譯任務" in prompt
    assert _PLOT_TEXT in prompt
    assert "原文：" in prompt
    assert "翻譯要求：" in prompt
    _assert_no_brief(prompt)
    for marker in _PLOT_MARKERS[lang]:
        assert marker.lower() in prompt.lower(), f"missing marker {marker!r}"
    # 六點：以編號行存在為準
    for n in range(1, 7):
        assert f"{n}." in prompt or f"{n}。" in prompt
    # 新鍵存在且非空
    data = LANGUAGE_PROMPTS[lang]
    assert data["plot_instruction"]
    assert data["plot_rules"]
    assert data["ollama_plot_system"]
    _assert_no_brief(data["plot_instruction"])
    _assert_no_brief(data["plot_rules"])
    _assert_no_brief(data["ollama_plot_system"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make_svc,target",
    [
        (
            lambda: GeminiTranslateService({"api_key": "fake-gemini-key"}, "ja"),
            "core.translate_service.gemini_client.request_translation",
        ),
        (
            lambda: OpenAICompatibleTranslateService(
                {"base_url": "http://localhost/v1", "api_key": "fake-openai-key", "model": "m"},
                "ja",
            ),
            "core.translate_service.openai_client.request_translation",
        ),
    ],
    ids=["gemini", "openai"],
)
async def test_cloud_plot_ja_zero_calls(make_svc, target):
    svc = make_svc()
    with patch(target, AsyncMock()) as mocked:
        result = await svc.translate_plot_or_raise(_PLOT_TEXT)
    assert result == _PLOT_TEXT
    mocked.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_gemini_plot_sends_cloud_plot_prompt(lang):
    from core.translate_service import build_cloud_plot_prompt

    captured = {}

    async def fake(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return "譯文"

    svc = GeminiTranslateService(
        {"api_key": "fake-gemini-key", "model": "gemini-flash-lite-latest"}, lang
    )
    with patch("core.translate_service.gemini_client.request_translation", side_effect=fake):
        await svc.translate_plot_or_raise(_PLOT_TEXT)
    assert captured["args"][2] == build_cloud_plot_prompt(_PLOT_TEXT, lang)
    assert captured["kwargs"]["timeout"] == 60
    _assert_no_brief(captured["args"][2])
