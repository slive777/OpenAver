"""自動翻譯譯文品質判定：純函式，無 I/O、無 DB。"""
import re

REFUSAL_MARKERS = ("無法翻譯", "無法提供", "抱歉", "i can't", "i cannot", "i'm sorry", "sorry")

PLOT_MIN_SOURCE_LEN = 60
PLOT_MIN_LENGTH_RATIO = 0.3

_PLOT_REFUSAL_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"我(無法|不能)翻譯(這|此|該|以下|本)",
        r"我(无法|不能)翻译(这|此|该|以下|本)",
        r"無法翻譯(這段|此內容|此段|以下|這部|該內容)",
        r"无法翻译(这段|此内容|此段|以下|这部|该内容)",
        r"i('m| am) unable to translate",
        r"i (cannot|can't|can not) translate",
        r"unable to translate (this|the following|that)",
        r"cannot translate (this|the following)",
        r"as an ai (language model|assistant)",
        r"作[為为]\s*AI\s*(語言模型|语言模型|助理|助手)",
    )
)


def is_bad_translation(source: str, translated: str) -> bool:
    s, t = source.strip(), translated.strip()
    if not t: return True
    t = t.replace("’", "'")
    if t == s or "\n" in t:
        return True
    if len(t) > max(2 * len(s), len(s) + 40):
        return True
    return any(m in t.lower() for m in REFUSAL_MARKERS)


def _non_ws_len(text: str) -> int:
    return len("".join(text.split()))


def is_bad_plot_translation(source: str, translated: str) -> bool:
    """簡介壞譯判定（J1–J4）；長度＝去掉所有空白後字元數。"""
    if not translated.strip():
        return True

    s_len = _non_ws_len(source)
    t_len = _non_ws_len(translated)

    if s_len >= PLOT_MIN_SOURCE_LEN and t_len < PLOT_MIN_LENGTH_RATIO * s_len:
        return True

    head = translated.strip().replace("’", "'")[:40]
    if any(p.search(head) for p in _PLOT_REFUSAL_PATTERNS):
        return True

    if t_len > 4 * s_len + 100:
        return True

    return False
