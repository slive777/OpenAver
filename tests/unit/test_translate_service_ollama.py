"""171-T7：OllamaTranslateService.translate_or_raise 失敗 kind 與 translate_single 包裝。"""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from core.cloud_translate import TranslateError
from core.translate_service import OllamaTranslateService

URL = "http://ollama.test:11434"


def _cm(post_side_effect=None, status=200, content="翻譯結果"):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status
    resp.json = MagicMock(return_value={"message": {"content": content}})
    inst = MagicMock()
    if post_side_effect is not None:
        inst.post = AsyncMock(side_effect=post_side_effect)
    else:
        inst.post = AsyncMock(return_value=resp)
    cm = AsyncMock()
    cm.__aenter__ = AsyncMock(return_value=inst)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, inst


def _svc(lang="zh-TW"):
    return OllamaTranslateService({"url": URL, "model": "qwen3:8b"}, lang)


FAILURES = [
    ("connection_failed", dict(post_side_effect=httpx.ConnectError("c"))),
]


@pytest.mark.asyncio
async def test_ollama_translate_or_raise_success():
    cm, inst = _cm()
    with patch("core.cloud_translate.httpx.AsyncClient", return_value=cm):
        assert await _svc().translate_or_raise("テスト") == "翻譯結果"
    assert inst.post.call_count == 1


@pytest.mark.asyncio
async def test_ollama_korean_locale_sends_korean_translation_prompt():
    cm, inst = _cm(content="한국어 번역")
    with patch("core.cloud_translate.httpx.AsyncClient", return_value=cm):
        assert await _svc("ko").translate_or_raise("日本語タイトル") == "한국어 번역"

    messages = inst.post.await_args.kwargs["json"]["messages"]
    assert "한국어" in messages[0]["content"]
    assert "日本語タイトル" in messages[1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,kw", FAILURES, ids=[k for k, _ in FAILURES])
async def test_ollama_translate_or_raise_kinds(kind, kw):
    cm, _ = _cm(**kw)
    with patch("core.cloud_translate.httpx.AsyncClient", return_value=cm):
        with pytest.raises(TranslateError) as ei:
            await _svc().translate_or_raise("テスト")
    assert ei.value.kind == kind


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,kw", FAILURES, ids=[k for k, _ in FAILURES])
async def test_ollama_translate_single_swallows_translate_error(kind, kw):
    cm, inst = _cm(**kw)
    with patch("core.cloud_translate.httpx.AsyncClient", return_value=cm):
        assert await _svc().translate_single("テスト") == ""
    assert inst.post.call_count == 1


@pytest.mark.asyncio
async def test_ollama_translate_or_raise_ja_short_circuit():
    with patch("core.cloud_translate.httpx.AsyncClient") as ac:
        assert await _svc("ja").translate_or_raise("原題") == "原題"
    assert ac.call_count == 0


# ============ 218-T1 freeze: title request + error kinds (characterization) ============

_FROZEN_TITLE = '新人女優デビュー'

_FROZEN_OLLAMA_TITLE = {'en': {'json': {'messages': [{'content': 'You are a Japanese-to-English translator. Input '
                                          'Japanese, output English. Keep proper nouns. Be '
                                          'concise.',
                               'role': 'system'},
                              {'content': '範例：義父の隣で夫に電話させながら人妻を寝取る → Seducing a Married Woman '
                                          'While She Calls Her Husband Next to Her Father-in-Law\n'
                                          '\n'
                                          '請翻譯：新人女優デビュー',
                               'role': 'user'}],
                 'model': 'qwen3:8b',
                 'options': {'num_predict': 500, 'temperature': 0.3},
                 'stream': False},
        'timeout': 30.0,
        'url': 'http://ollama.test:11434/api/chat'},
 'ko': {'json': {'messages': [{'content': '일본어 영상 제목을 자연스러운 한국어로 번역하세요. 인명, 브랜드명, 작품 고유명사는 원문을 '
                                          '유지하세요. 간결하게 번역하고 번역문만 출력하세요.',
                               'role': 'system'},
                              {'content': '範例：義父の隣で夫に電話させながら人妻を寝取る → 시아버지 옆에서 남편과 통화하게 하며 유부녀를 '
                                          '빼앗다\n'
                                          '\n'
                                          '請翻譯：新人女優デビュー',
                               'role': 'user'}],
                 'model': 'qwen3:8b',
                 'options': {'num_predict': 500, 'temperature': 0.3},
                 'stream': False},
        'timeout': 30.0,
        'url': 'http://ollama.test:11434/api/chat'},
 'zh-CN': {'json': {'messages': [{'content': '你是日翻中翻译机。输入日文，输出简体中文。禁止输出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。人名、品牌名保留原文。',
                                  'role': 'system'},
                                 {'content': '範例：義父の隣で夫に電話させながら人妻を寝取る → 在公公旁边让人妻一边打电话给丈夫一边被睡走\n'
                                             '\n'
                                             '請翻譯：新人女優デビュー',
                                  'role': 'user'}],
                    'model': 'qwen3:8b',
                    'options': {'num_predict': 500, 'temperature': 0.3},
                    'stream': False},
           'timeout': 30.0,
           'url': 'http://ollama.test:11434/api/chat'},
 'zh-TW': {'json': {'messages': [{'content': '你是日翻中翻譯機。輸入日文，輸出繁體中文。禁止輸出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。人名、品牌名保留原文。',
                                  'role': 'system'},
                                 {'content': '範例：義父の隣で夫に電話させながら人妻を寝取る → 在公公旁邊讓人妻一邊打電話給丈夫一邊被睡走\n'
                                             '\n'
                                             '請翻譯：新人女優デビュー',
                                  'role': 'user'}],
                    'model': 'qwen3:8b',
                    'options': {'num_predict': 500, 'temperature': 0.3},
                    'stream': False},
           'timeout': 30.0,
           'url': 'http://ollama.test:11434/api/chat'}}


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_ollama_title_request_frozen(lang):
    """標題請求逐字凍結：messages／options／stream／timeout／url。"""
    expected = _FROZEN_OLLAMA_TITLE[lang]
    captured = {}

    def AsyncClient(*args, **kwargs):
        captured["timeout"] = kwargs.get("timeout")
        cm, inst = _cm()
        captured["inst"] = inst
        return cm

    with patch("core.translate_service.httpx.AsyncClient", side_effect=AsyncClient):
        await _svc(lang).translate_or_raise(_FROZEN_TITLE)

    call = captured["inst"].post.await_args
    assert captured["timeout"] == expected["timeout"]
    assert call.args[0] == expected["url"]
    assert call.kwargs["json"] == expected["json"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,kw,expect_kind",
    [
        ("timeout", dict(post_side_effect=httpx.TimeoutException("t")), "connection_timeout"),
        ("connect", dict(post_side_effect=httpx.ConnectError("c")), "connection_failed"),
        ("non200", dict(status=500, content="x"), "api_error"),
        ("empty", dict(status=200, content=""), "empty_response"),
    ],
)
async def test_ollama_title_error_kinds_frozen(name, kw, expect_kind):
    cm, _ = _cm(**kw)
    with patch("core.translate_service.httpx.AsyncClient", return_value=cm):
        with pytest.raises(TranslateError) as ei:
            await _svc().translate_or_raise(_FROZEN_TITLE)
    assert ei.value.kind == expect_kind


# ============ 218-T1：簡介請求形狀＋截斷＋ja ============

_PLOT_TEXT = "第一段のあらすじです。\n第二段が続きます。"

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

_TITLE_EXAMPLE_SNIPPET = "義父の隣で夫に電話させながら人妻を寝取る"


def _assert_no_brief(text: str):
    lowered = text.lower()
    for token in _FORBIDDEN_BRIEF:
        assert token.lower() not in lowered, f"forbidden {token!r} in {text!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["zh-TW", "zh-CN", "en", "ko"])
async def test_ollama_plot_request_shape(lang):
    """簡介：num_predict=4096、timeout=120、無簡潔字樣、無標題範例、含六點特徵。"""
    from core.translate_service import build_ollama_plot_messages

    captured = {}

    def AsyncClient(*args, **kwargs):
        captured["timeout"] = kwargs.get("timeout")
        cm, inst = _cm(content="簡介譯文")
        captured["inst"] = inst
        return cm

    with patch("core.translate_service.httpx.AsyncClient", side_effect=AsyncClient):
        result = await _svc(lang).translate_plot_or_raise(_PLOT_TEXT)

    assert result == "簡介譯文"
    assert captured["timeout"] == 120.0
    payload = captured["inst"].post.await_args.kwargs["json"]
    assert payload["options"]["num_predict"] == 4096
    assert payload["options"]["temperature"] == 0.3
    assert payload["stream"] is False
    messages = payload["messages"]
    assert messages == build_ollama_plot_messages(_PLOT_TEXT, lang)
    system = messages[0]["content"]
    user = messages[1]["content"]
    _assert_no_brief(system)
    _assert_no_brief(user)
    assert _TITLE_EXAMPLE_SNIPPET not in system
    assert _TITLE_EXAMPLE_SNIPPET not in user
    assert _PLOT_TEXT in user
    if lang in ("zh-TW", "zh-CN"):
        assert "假名" in system
        assert "人名" in system
        assert "品牌" in system
    assert (
        "簡介" in user
        or "简介" in user
        or "synopsis" in user.lower()
        or "줄거리" in user
        or "plot" in user.lower()
    )


@pytest.mark.asyncio
async def test_ollama_plot_ja_zero_calls():
    with patch("core.translate_service.httpx.AsyncClient") as ac:
        result = await _svc("ja").translate_plot_or_raise(_PLOT_TEXT)
    assert result == _PLOT_TEXT
    ac.assert_not_called()


@pytest.mark.asyncio
async def test_ollama_plot_done_reason_length_is_truncated():
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = 200
    resp.json = MagicMock(
        return_value={
            "message": {"content": "半截譯文"},
            "done_reason": "length",
        }
    )
    inst = MagicMock()
    inst.post = AsyncMock(return_value=resp)
    cm = AsyncMock()
    cm.__aenter__ = AsyncMock(return_value=inst)
    cm.__aexit__ = AsyncMock(return_value=False)

    with patch("core.translate_service.httpx.AsyncClient", return_value=cm):
        with pytest.raises(TranslateError) as ei:
            await _svc().translate_plot_or_raise(_PLOT_TEXT)
    assert ei.value.kind == "truncated"
