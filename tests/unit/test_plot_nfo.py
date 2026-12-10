import pytest

from core.plot_nfo import plot_needs_translation, resolve_plot_pair


@pytest.mark.parametrize("source,translated,expected", [
    ("原文", None, ("原文", "")),
    ("原文", "  ", ("原文", "")),
    ("中文", "中文", ("中文", "")),
    ("中文  第一行\n第二行", "中文 第一行 第二行", ("中文  第一行\n第二行", "")),
    ("原文", "譯文", ("譯文", "原文")),
    ("", "譯文", ("譯文", "")),
    ("a\x07b", "ab", ("ab", "")),
    ("原文", "\x00", ("原文", "")),
    ("\x07", "譯文", ("譯文", "")),
    (None, None, ("", "")),
    (123, 456, ("456", "123")),
])
def test_resolve_plot_pair_truth_table(source, translated, expected):
    assert resolve_plot_pair(source, translated) == expected


@pytest.mark.parametrize(
    "plot,original,expect",
    [
        ("これはテストの劇情です", "", True),
        ("這是已經翻好的中文簡介", "", False),
        ("これはテスト", "これはテスト", False),
        ("", "", False),
        (None, "", False),
        ("  ", None, False),
        # 既有譯文保留假名人名；有原文欄 → 不再翻（mutation 1 拔掉 original 條件必紅）
        ("ミサキ與朋友的故事", "ミサキと友達の物語", False),
    ],
    ids=[
        "jp_no_original",
        "already_zh",
        "has_original",
        "empty_plot",
        "none_plot",
        "blank_plot",
        "misaki_with_original",
    ],
)
def test_plot_needs_translation_truth_table(plot, original, expect):
    assert plot_needs_translation(plot, original) is expect
