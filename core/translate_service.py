"""
翻譯服務抽象層 - 支援多個提供商

設計模式：策略模式
目的：解耦翻譯邏輯，便於擴展新提供商（Gemini）

使用方式：
    from core.translate_service import create_translate_service
    
    config = {"provider": "ollama", "ollama": {"url": "http://localhost:11434"}}
    service = create_translate_service(config)
    
    # 單片翻譯
    result = await service.translate_single("日文標題")
    
    # 批次翻譯
    results = await service.translate_batch(["標題1", "標題2", ...])
"""

from abc import ABC, abstractmethod
from core.logger import get_logger

logger = get_logger(__name__)
from typing import List, Dict, Optional
import httpx
import re

from core import gemini_client, openai_client
from core.openai_groups import parse_openai_provider
from core.anthropic_client import (
    DEFAULT_CLAUDE_MODEL,
    PLOT_MAX_TOKENS,
    request_translation,
)
from core.cloud_translate import CLOUD_TRANSLATE_TIMEOUT, TranslateError, build_error


# ============ 語言 Prompt 模板 ============

LANGUAGE_PROMPTS = {
    "zh-TW": {
        "name": "繁體中文",
        "ollama_system": "你是日翻中翻譯機。輸入日文，輸出繁體中文。禁止輸出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。人名、品牌名保留原文。",
        "ollama_example": "義父の隣で夫に電話させながら人妻を寝取る → 在公公旁邊讓人妻一邊打電話給丈夫一邊被睡走",
        "gemini_instruction": "請將以下標題翻譯為繁體中文",
        "gemini_rules": "1. 這是純粹的資料庫翻譯任務，不生成新內容\n2. 使用繁體中文\n3. 保持簡潔，不超過50字\n4. 只輸出翻譯結果，不要額外說明\n5. 人名、品牌名保留原文",
        "plot_instruction": "請將以下簡介翻譯為繁體中文",
        "plot_rules": (
            "1. 這是純粹的資料庫翻譯任務，不生成新內容\n"
            "2. 使用繁體中文\n"
            "3. 逐句完整翻譯，不省略、不摘要、不合併句子、不加原文沒有的內容\n"
            "4. 原文有換行處，譯文同樣換行，保留分段\n"
            "5. 只輸出翻譯結果，不要額外說明\n"
            "6. 人名、品牌名保留原文"
        ),
        "ollama_plot_system": (
            "你是日翻中翻譯機。輸入日文簡介，輸出繁體中文。"
            "逐句完整翻譯，不省略、不摘要。原文有換行處譯文同樣換行，保留分段。"
            "禁止輸出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。"
            "人名、品牌名保留原文。只輸出譯文。"
        ),
    },
    "zh-CN": {
        "name": "簡體中文",
        "ollama_system": "你是日翻中翻译机。输入日文，输出简体中文。禁止输出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。人名、品牌名保留原文。",
        "ollama_example": "義父の隣で夫に電話させながら人妻を寝取る → 在公公旁边让人妻一边打电话给丈夫一边被睡走",
        "gemini_instruction": "请将以下标题翻译为简体中文",
        "gemini_rules": "1. 这是纯粹的资料库翻译任务，不生成新内容\n2. 使用简体中文\n3. 保持简洁，不超过50字\n4. 只输出翻译结果，不要额外说明\n5. 人名、品牌名保留原文",
        "plot_instruction": "请将以下简介翻译为简体中文",
        "plot_rules": (
            "1. 这是纯粹的资料库翻译任务，不生成新内容\n"
            "2. 使用简体中文\n"
            "3. 逐句完整翻译，不省略、不摘要、不合并句子、不加原文没有的内容\n"
            "4. 原文有换行处，译文同样换行，保留分段\n"
            "5. 只输出翻译结果，不要额外说明\n"
            "6. 人名、品牌名保留原文"
        ),
        "ollama_plot_system": (
            "你是日翻中翻译机。输入日文简介，输出简体中文。"
            "逐句完整翻译，不省略、不摘要。原文有换行处译文同样换行，保留分段。"
            "禁止输出任何日文假名（の、は、が、で、に等；人名、品牌名除外）。"
            "人名、品牌名保留原文。只输出译文。"
        ),
    },
    "en": {
        "name": "English",
        "ollama_system": "You are a Japanese-to-English translator. Input Japanese, output English. Keep proper nouns. Be concise.",
        "ollama_example": "義父の隣で夫に電話させながら人妻を寝取る → Seducing a Married Woman While She Calls Her Husband Next to Her Father-in-Law",
        "gemini_instruction": "Translate the following title to English",
        "gemini_rules": "1. This is a database translation task, do not generate new content\n2. Use natural English\n3. Keep it concise, under 80 characters\n4. Output only the translation, no explanations",
        "plot_instruction": "Translate the following synopsis to English",
        "plot_rules": (
            "1. This is a database translation task, do not generate new content\n"
            "2. Use natural English\n"
            "3. Translate every sentence fully; do not omit, summarize, merge sentences, or add content not in the source\n"
            "4. Where the source has line breaks, keep the same line breaks and paragraph structure\n"
            "5. Output only the translation, no explanations\n"
            "6. Keep proper nouns (names, brands) in the original form"
        ),
        "ollama_plot_system": (
            "You are a Japanese-to-English translator for video plot synopses. "
            "Translate every sentence fully without summarizing. "
            "Keep line breaks and paragraph structure. Keep proper nouns. "
            "Output only the translation."
        ),
    },
    "ko": {
        "name": "한국어",
        "ollama_system": "일본어 영상 제목을 자연스러운 한국어로 번역하세요. 인명, 브랜드명, 작품 고유명사는 원문을 유지하세요. 간결하게 번역하고 번역문만 출력하세요.",
        "ollama_example": "義父の隣で夫に電話させながら人妻を寝取る → 시아버지 옆에서 남편과 통화하게 하며 유부녀를 빼앗다",
        "gemini_instruction": "다음 제목을 한국어로 번역하세요",
        "gemini_rules": "1. 기존 데이터베이스 문장의 번역이며 새로운 내용을 만들지 않습니다\n2. 자연스러운 한국어를 사용합니다\n3. 간결하게 번역하고 80자 이내로 작성합니다\n4. 번역 결과만 출력하고 설명은 덧붙이지 않습니다\n5. 인명, 브랜드명, 작품 고유명사는 원문을 유지합니다",
        "plot_instruction": "다음 줄거리를 한국어로 번역하세요",
        "plot_rules": (
            "1. 기존 데이터베이스 문장의 번역이며 새로운 내용을 만들지 않습니다\n"
            "2. 자연스러운 한국어를 사용합니다\n"
            "3. 문장마다 빠짐없이 번역하고, 생략·요약·문장 병합·원문에 없는 내용 추가를 하지 않습니다\n"
            "4. 원문에 줄바꿈이 있으면 번역문에도 같은 줄바꿈을 유지하고 단락을 보존합니다\n"
            "5. 번역 결과만 출력하고 설명은 덧붙이지 않습니다\n"
            "6. 인명, 브랜드명, 작품 고유명사는 원문을 유지합니다"
        ),
        "ollama_plot_system": (
            "일본어 영상 줄거리를 자연스러운 한국어로 번역하세요. "
            "문장마다 빠짐없이 번역하고 요약하지 마세요. "
            "줄바꿈과 단락을 유지하세요. "
            "인명, 브랜드명, 작품 고유명사는 원문을 유지하세요. "
            "번역문만 출력하세요."
        ),
    },
}


class TranslateService(ABC):
    """翻譯服務抽象基類"""

    @abstractmethod
    async def translate_single(self, title: str, context: Optional[Dict] = None) -> str:
        """
        翻譯單個標題

        Args:
            title: 日文標題
            context: 上下文信息（演員、番號等），可選

        Returns:
            繁體中文翻譯
        """
        pass

    async def translate_or_raise(self, title: str, context: Optional[Dict] = None) -> str:
        """翻譯單個標題；失敗拋 TranslateError（供 API 層分辨原因）。

        預設實作包 translate_single：回空字串視為 empty_response。
        """
        result = await self.translate_single(title, context)
        if not result:
            raise TranslateError("empty_response", None, "", "translation is empty")
        return result

    async def translate_plot_or_raise(self, text: str, context: Optional[Dict] = None) -> str:
        """翻譯簡介；失敗拋 TranslateError。基底預設未實作。"""
        raise NotImplementedError

    @abstractmethod
    async def translate_batch(self, titles: List[str], context: Optional[Dict] = None) -> List[str]:
        """
        批次翻譯多個標題

        Args:
            titles: 日文標題列表
            context: 上下文信息，可選

        Returns:
            繁體中文翻譯列表（長度必須與輸入一致）
        """
        pass


class OllamaTranslateService(TranslateService):
    """Ollama 翻譯服務實現"""

    def __init__(self, config: Dict, target_language: str = "zh-TW"):
        """
        初始化 Ollama 服務

        Args:
            config: Ollama 配置字典
                {
                    "url": "http://localhost:11434",
                    "model": "qwen3:8b"  # 所有翻譯都用此模型
                }
            target_language: 目標語言代碼（zh-TW / zh-CN / en / ja / ko）
        """
        self.ollama_url = (config.get("url") or "http://localhost:11434").rstrip("/")
        self.model = config.get("model") or "qwen3:8b"
        self.target_language = target_language

    async def translate_or_raise(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；ja 短路；失敗拋 TranslateError（請求內容與改前逐字相同）。"""
        # ja 短路：不呼叫 API，直接回傳原文
        if self.target_language == "ja":
            return title

        lang_data = LANGUAGE_PROMPTS.get(self.target_language, LANGUAGE_PROMPTS["zh-TW"])
        system_msg = lang_data["ollama_system"]
        example = lang_data["ollama_example"]
        prompt = f"""範例：{example}

請翻譯：{title}"""

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system_msg},
                            {"role": "user", "content": prompt}
                        ],
                        "stream": False,
                        "options": {
                            "num_predict": 500,
                            "temperature": 0.3
                        }
                    }
                )

            if resp.status_code != 200:
                raise Exception(f"Ollama API error: {resp.status_code}")

            data = resp.json()
            result = data.get("message", {}).get("content", "").strip()

            # 清理輸出
            result = self._clean_output(result)
        except TranslateError:
            raise
        except httpx.TimeoutException as e:
            raise build_error(
                "Ollama", "connection_timeout", None, type(e).__name__, "request timed out"
            ) from None
        except httpx.ConnectError as e:
            raise build_error(
                "Ollama", "connection_failed", None, type(e).__name__, "cannot connect"
            ) from None
        except Exception as e:
            raise build_error(
                "Ollama", "api_error", None, type(e).__name__, str(e)
            ) from None

        if not result:
            raise build_error("Ollama", "empty_response", None, "", "translation is empty")
        return result

    async def translate_plot_or_raise(self, text: str, context: Optional[Dict] = None) -> str:
        """簡介翻譯；ja 短路；失敗拋 TranslateError。"""
        if self.target_language == "ja":
            return text

        messages = build_ollama_plot_messages(text, self.target_language)

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{self.ollama_url}/api/chat",
                    json={
                        "model": self.model,
                        "messages": messages,
                        "stream": False,
                        "options": {
                            "num_predict": 4096,
                            "temperature": 0.3
                        }
                    }
                )

            if resp.status_code != 200:
                raise Exception(f"Ollama API error: {resp.status_code}")

            data = resp.json()
            if data.get("done_reason") == "length":
                raise build_error(
                    "Ollama", "truncated", None, "length", "response truncated by length"
                )

            result = data.get("message", {}).get("content", "").strip()
            result = self._clean_output(result)
        except TranslateError:
            raise
        except httpx.TimeoutException as e:
            raise build_error(
                "Ollama", "connection_timeout", None, type(e).__name__, "request timed out"
            ) from None
        except httpx.ConnectError as e:
            raise build_error(
                "Ollama", "connection_failed", None, type(e).__name__, "cannot connect"
            ) from None
        except Exception as e:
            raise build_error(
                "Ollama", "api_error", None, type(e).__name__, str(e)
            ) from None

        if not result:
            raise build_error("Ollama", "empty_response", None, "", "translation is empty")
        return result

    async def translate_single(self, title: str, context: Optional[Dict] = None) -> str:
        """
        單片翻譯

        適用場景：用戶查看第 1 片時立即翻譯；任何失敗回空字串。
        """
        try:
            return await self.translate_or_raise(title, context)
        except TranslateError as e:
            logger.error(f"[Ollama] Single translation failed: {e}")
            return ""

    async def translate_batch(self, titles: List[str], context: Optional[Dict] = None) -> List[str]:
        """
        批次翻譯 - 逐片翻譯確保穩定性

        適用場景：後台翻譯第 2-10 片
        """
        if not titles:
            return []

        results = []
        for title in titles:
            result = await self.translate_single(title, context)
            results.append(result)

        return results

    def _clean_output(self, text: str) -> str:
        """清理翻譯輸出"""
        text = text.strip().strip('"').strip("'")
        text = re.sub(r'^翻譯[：:]\s*', '', text)
        text = re.sub(r'^中文[：:]\s*', '', text)
        text = re.sub(r'^번역[：:]\s*', '', text)
        text = re.sub(r'^한국어[：:]\s*', '', text)
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
        return text.strip()

    def _parse_batch_output(self, content: str) -> List[str]:
        """解析批次翻譯輸出"""
        translations = []
        for line in content.split('\n'):
            line = line.strip()
            if not line:
                continue
            # 移除編號前綴（支援 1. / 1) / 1、）
            match = re.match(r'^\d+[.)、]\s*(.+)$', line)
            if match:
                text = match.group(1).strip()
                translations.append(self._clean_output(text))
            elif line and not re.match(r'^[\d.)、\s]+$', line):
                # 沒有編號但有內容的行也接受
                translations.append(self._clean_output(line))
        return translations


class GeminiTranslateService(TranslateService):
    """Google Gemini API 翻譯服務實現"""

    def __init__(self, config: Dict, target_language: str = "zh-TW"):
        """
        初始化 Gemini 服務

        Args:
            config: Gemini 配置字典
                {
                    "api_key": "AIza...",
                    "model": "gemini-flash-lite-latest"
                }
            target_language: 目標語言代碼（zh-TW / zh-CN / en / ja / ko）
        """
        self.api_key = config.get("api_key", "")
        self.model = config.get("model", "gemini-flash-lite-latest")
        self.target_language = target_language

        if not self.api_key:
            raise ValueError("Gemini API Key is required")

    async def translate_or_raise(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；ja 短路；失敗拋 TranslateError。"""
        # ja 短路：不呼叫 API，直接回傳原文
        if self.target_language == "ja":
            return title

        prompt = build_cloud_translate_prompt(title, self.target_language)

        try:
            return await gemini_client.request_translation(
                self.api_key,
                self.model,
                prompt,
                timeout=CLOUD_TRANSLATE_TIMEOUT,
            )
        except TranslateError:
            raise
        except Exception as e:
            # 只記型別名：例外字串可能含金鑰
            raise build_error(
                "Gemini", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_plot_or_raise(self, text: str, context: Optional[Dict] = None) -> str:
        """簡介翻譯；ja 短路；失敗拋 TranslateError。"""
        if self.target_language == "ja":
            return text

        prompt = build_cloud_plot_prompt(text, self.target_language)

        try:
            return await gemini_client.request_translation(
                self.api_key,
                self.model,
                prompt,
                timeout=CLOUD_TRANSLATE_TIMEOUT,
            )
        except TranslateError:
            raise
        except Exception as e:
            raise build_error(
                "Gemini", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_single(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯（用戶手動點擊）；任何失敗回空字串。"""
        try:
            return await self.translate_or_raise(title, context)
        except TranslateError:
            return ""

    async def translate_batch(self, titles: List[str], context: Optional[Dict] = None) -> List[str]:
        """
        批次翻譯 - Gemini 逐片翻譯避免安全過濾

        Gemini 一次翻譯多個 AV 標題容易觸發安全過濾，
        因此改為循環調用 translate_single()，每次只翻譯一片。

        適用場景：批次翻譯 10 片
        性能：約 8.7 秒 / 10 片（比原方案慢，但穩定可用）
        """
        if not titles:
            return []

        # 逐片翻譯，避免安全過濾
        results = []
        for title in titles:
            result = await self.translate_single(title, context)
            results.append(result)

        return results


class OpenAICompatibleTranslateService(TranslateService):
    """OpenAI Compatible API 翻譯服務實現（支援 OpenAI、Perplexity、OpenRouter、本地 LLM 等）"""

    def __init__(self, config: Dict, target_language: str = "zh-TW"):
        """
        初始化 OpenAI Compatible 服務

        Args:
            config: OpenAI Compatible 配置字典
                {
                    "base_url": "https://api.openai.com/v1",
                    "api_key": "sk-xxx",  # 可為空（本地 LLM 不需要）
                    "model": "gpt-4o-mini"
                }
            target_language: 目標語言代碼（zh-TW / zh-CN / en / ja / ko）
        """
        self.base_url = openai_client.normalize_openai_base_url(config.get("base_url"))
        self.api_key = config.get("api_key", "")
        self.model = config.get("model") or "gpt-4o-mini"
        self.target_language = target_language

    async def translate_or_raise(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；ja 短路；失敗拋 TranslateError。"""
        # ja 短路：不呼叫 API，直接回傳原文
        if self.target_language == "ja":
            return title

        prompt = build_cloud_translate_prompt(title, self.target_language)

        try:
            return await openai_client.request_translation(
                self.base_url,
                self.api_key,
                self.model,
                prompt,
                timeout=CLOUD_TRANSLATE_TIMEOUT,
            )
        except TranslateError:
            raise
        except Exception as e:
            # 只記型別名：例外字串可能含金鑰
            raise build_error(
                "OpenAI", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_plot_or_raise(self, text: str, context: Optional[Dict] = None) -> str:
        """簡介翻譯；ja 短路；失敗拋 TranslateError。"""
        if self.target_language == "ja":
            return text

        prompt = build_cloud_plot_prompt(text, self.target_language)

        try:
            return await openai_client.request_translation(
                self.base_url,
                self.api_key,
                self.model,
                prompt,
                timeout=CLOUD_TRANSLATE_TIMEOUT,
            )
        except TranslateError:
            raise
        except Exception as e:
            raise build_error(
                "OpenAI", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_single(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；任何失敗回空字串。"""
        try:
            return await self.translate_or_raise(title, context)
        except TranslateError:
            return ""

    async def translate_batch(self, titles: List[str], context: Optional[Dict] = None) -> List[str]:
        """
        批次翻譯 - 逐片翻譯確保穩定性
        """
        if not titles:
            return []

        results = []
        for title in titles:
            result = await self.translate_single(title, context)
            results.append(result)

        return results


def build_cloud_translate_prompt(title: str, target_language: str) -> str:
    """組出與現行 Gemini／OpenAI 逐字相同的雲端翻譯 prompt。"""
    lang_data = LANGUAGE_PROMPTS.get(target_language, LANGUAGE_PROMPTS["zh-TW"])
    instruction = lang_data["gemini_instruction"]
    rules = lang_data["gemini_rules"]
    return f"""你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，{instruction}。

原文：
{title}

翻譯要求：
{rules}
"""


def build_cloud_plot_prompt(text: str, target_language: str) -> str:
    """組出簡介用雲端翻譯 prompt（外框同標題，規則用 plot_*）。"""
    lang_data = LANGUAGE_PROMPTS.get(target_language, LANGUAGE_PROMPTS["zh-TW"])
    instruction = lang_data["plot_instruction"]
    rules = lang_data["plot_rules"]
    return f"""你是專業的影視資料庫管理員與翻譯引擎。這是既有日文文字的逐字翻譯任務，{instruction}。

原文：
{text}

翻譯要求：
{rules}
"""


_OLLAMA_PLOT_USER_PREFIX = {
    "zh-TW": "請翻譯以下簡介：",
    "zh-CN": "请翻译以下简介：",
    "en": "Please translate the following synopsis:",
    "ko": "다음 줄거리를 번역하세요:",
}


def build_ollama_plot_messages(text: str, target_language: str) -> list:
    """組出 Ollama 簡介翻譯的 system／user messages。"""
    lang = target_language if target_language in LANGUAGE_PROMPTS else "zh-TW"
    lang_data = LANGUAGE_PROMPTS[lang]
    prefix = _OLLAMA_PLOT_USER_PREFIX.get(lang, _OLLAMA_PLOT_USER_PREFIX["zh-TW"])
    return [
        {"role": "system", "content": lang_data["ollama_plot_system"]},
        {"role": "user", "content": f"{prefix}\n{text}"},
    ]


class ClaudeTranslateService(TranslateService):
    """Anthropic Claude Messages API 翻譯服務"""

    def __init__(self, config: Dict, target_language: str = "zh-TW"):
        """
        Args:
            config: Claude 配置字典
                {
                    "api_key": "sk-ant-...",
                    "model": "claude-haiku-5-5"
                }
            target_language: 目標語言代碼（zh-TW / zh-CN / en / ja / ko）
        """
        self.api_key = config.get("api_key", "")
        self.model = config.get("model") or DEFAULT_CLAUDE_MODEL
        self.target_language = target_language

        if not self.api_key:
            raise ValueError("Claude API Key is required")

    async def translate_or_raise(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；ja 短路；失敗拋 TranslateError（AnthropicError 為其子類）。"""
        if self.target_language == "ja":
            return title

        prompt = build_cloud_translate_prompt(title, self.target_language)

        try:
            return await request_translation(
                self.api_key,
                self.model,
                prompt,
                timeout=30,
            )
        except TranslateError:
            raise
        except Exception as e:
            # 只記型別名：例外字串可能含金鑰
            raise build_error(
                "Claude", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_plot_or_raise(self, text: str, context: Optional[Dict] = None) -> str:
        """簡介翻譯；ja 短路；失敗拋 TranslateError。"""
        if self.target_language == "ja":
            return text

        prompt = build_cloud_plot_prompt(text, self.target_language)

        try:
            return await request_translation(
                self.api_key,
                self.model,
                prompt,
                timeout=CLOUD_TRANSLATE_TIMEOUT,
                max_tokens=PLOT_MAX_TOKENS,
            )
        except TranslateError:
            raise
        except Exception as e:
            raise build_error(
                "Claude", "api_error", None, type(e).__name__, "translation request failed"
            ) from None

    async def translate_single(self, title: str, context: Optional[Dict] = None) -> str:
        """單片翻譯；任何失敗回空字串。"""
        try:
            return await self.translate_or_raise(title, context)
        except TranslateError:
            return ""

    async def translate_batch(self, titles: List[str], context: Optional[Dict] = None) -> List[str]:
        """批次翻譯 - 逐片呼叫 translate_single。"""
        if not titles:
            return []

        results = []
        for title in titles:
            result = await self.translate_single(title, context)
            results.append(result)

        return results


def create_translate_service(config: Dict, target_language: str = "zh-TW") -> TranslateService:
    """
    創建翻譯服務實例（工廠函數）

    Args:
        config: translate 配置字典
            {
                "provider": "ollama" | "gemini" | "openai" | "claude" | "openai_official" | "openai:<id>",
                "ollama": {...},
                "gemini": {...},
                "claude": {...},
                "openai": {...},
                "openai_official": {...}
            }
        target_language: 目標語言代碼（zh-TW / zh-CN / en / ja / ko），預設 zh-TW

    Returns:
        TranslateService 實例

    Raises:
        ValueError: 未知的 provider 或配置錯誤
    """
    provider = config.get("provider", "ollama")
    gid = parse_openai_provider(provider)
    if gid is not None:
        groups = config.get("openai_custom")
        group = groups.get(gid) if isinstance(groups, dict) else None
        if not isinstance(group, dict):
            raise ValueError(f"Unknown translate provider: {provider}")
        return OpenAICompatibleTranslateService(group, target_language)

    if provider == "ollama":
        ollama_config = config.get("ollama", {})
        return OllamaTranslateService(ollama_config, target_language)

    elif provider == "gemini":
        gemini_config = config.get("gemini", {})
        return GeminiTranslateService(gemini_config, target_language)

    elif provider == "openai":
        openai_config = config.get("openai", {})
        return OpenAICompatibleTranslateService(openai_config, target_language)

    elif provider == "openai_official":
        from core.openai_client import OPENAI_OFFICIAL_BASE_URL

        official = config.get("openai_official", {}) or {}
        return OpenAICompatibleTranslateService(
            {
                "base_url": OPENAI_OFFICIAL_BASE_URL,
                "api_key": official.get("api_key", ""),
                "model": official.get("model", ""),
            },
            target_language,
        )

    elif provider == "claude":
        claude_config = config.get("claude", {})
        return ClaudeTranslateService(claude_config, target_language)

    else:
        raise ValueError(f"Unknown translate provider: {provider}")
