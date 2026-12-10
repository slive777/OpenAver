"""tests/unit/test_translation_judge.py — core/translation_judge.is_bad_translation 判定表（TASK-205c-T1）。"""
import pytest

from core.translation_judge import is_bad_translation


@pytest.mark.parametrize(
    "source,translated,expect_bad",
    [
        ("夢中になる最高の女。-男性主體の無避妊中出しセックス- 八掛うみ",
         "為我著迷的最棒女人。-以男性為主體的無避孕內射性交- 八掛うみ", False),
        ("これはテスト", "這是テスト", False),
        ("これはテスト", "這是測試", False),
        ("美しい人妻の秘密", "美麗人妻的秘密", False),
        ("美人妻教師", " 美人妻教師 ", True),
        ("これはテスト", "這是\n測試", True),
        ("あいうえお", "測" * 46, True),
        ("これはテスト", "抱歉，我無法翻譯這個標題", True),
        ("これはテスト", "I can’t translate this", True),
        ("これはテスト", "", True),
    ],
    ids=[
        "kana_retained_long_title_good",
        "kana_retained_short_flipped_good",
        "normal_good_short",
        "normal_good_other",
        "same_after_strip_bad",
        "newline_bad",
        "too_long_bad",
        "refusal_zh_bad",
        "refusal_en_curly_apostrophe_bad",
        "empty_bad",
    ],
)
def test_is_bad_translation_table(source, translated, expect_bad):
    assert is_bad_translation(source, translated) is expect_bad


# ============ 218-T1：is_bad_plot_translation 判定表 ============

def _chars(n: int, ch: str = "あ") -> str:
    """湊出去掉空白後剛好 n 字的原文（不用單一重複壓在 0.3 邊界）。"""
    return ch * n


_SRC60 = _chars(60)
_SRC59 = _chars(59)
_SRC80 = _chars(80)


@pytest.mark.parametrize(
    "source,translated,expect_bad",
    [
        # —— bad ——
        (_SRC60, "", True),  # J1 empty
        (_SRC60, "   ", True),  # J1 whitespace-only
        (_SRC60, _chars(12), True),  # J2 0.2× of 60
        (_SRC60, "抱歉，我無法翻譯這段內容。", True),  # J3 zh-TW
        (_SRC60, "抱歉，我无法翻译这段内容。", True),  # J3 zh-CN
        (_SRC60, "I’m unable to translate this content.", True),  # J3 curly apostrophe
        (_SRC60, "I am unable to translate this content.", True),
        (_SRC60, "As an AI language model, I cannot help.", True),
        (_SRC60, "作為 AI 語言模型，我不能處理這個請求。", True),
        (_SRC60, _chars(60 * 4 + 101, "長"), True),  # J4 runaway
        # —— good（不得誤殺）——
        (
            _SRC60,
            "對不起，老公……" + _chars(30),
            False,
        ),  # 道歉開頭＋0.5 倍長度
        (
            _SRC80,
            "她無法翻譯那封信，只好去找懂日文的室友。" + _chars(20),
            False,
        ),  # 角色敘事，裸「無法翻譯」
        (
            _SRC60,
            "第一段譯文內容足夠長。\n第二段繼續寫下去湊長度。" + _chars(10),
            False,
        ),  # 含換行多段
        (
            _SRC60,
            "This is a longer English translation of the Japanese plot synopsis that exceeds the source length comfortably.",
            False,
        ),  # 英文長譯文
        (_SRC59, _chars(5), False),  # 原文 <60，短譯文不套下限
        (_SRC60, _chars(30), False),  # 0.5 倍通過
        (_SRC60, _chars(18), False),  # 剛好 0.3 邊界（18/60=0.3）不壞
    ],
    ids=[
        "empty_bad",
        "whitespace_empty_bad",
        "too_short_0_2_bad",
        "refusal_zh_tw_bad",
        "refusal_zh_cn_bad",
        "refusal_en_curly_bad",
        "refusal_en_am_bad",
        "refusal_as_ai_bad",
        "refusal_as_ai_zh_bad",
        "runaway_long_bad",
        "apology_opening_half_len_good",
        "narrative_unable_translate_good",
        "multiline_good",
        "english_longer_good",
        "short_source_short_trans_good",
        "half_ratio_good",
        "exact_0_3_boundary_good",
    ],
)
def test_is_bad_plot_translation(source, translated, expect_bad):
    from core.translation_judge import is_bad_plot_translation

    assert is_bad_plot_translation(source, translated) is expect_bad
