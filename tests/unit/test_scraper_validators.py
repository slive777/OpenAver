"""
涵蓋 is_number_format, is_partial_number, is_prefix_only，以及 search_jav 依 source 參數去問哪幾家

注意：測試按照 TASK-139 委派 is_strict_number 行為撰寫：
- is_number_format: 委派 is_strict_number (先清除 -UC/-UNCEN 等後綴)
- is_partial_number: regex ``^([a-zA-Z]+)-?(\\d{1,2})$``
- is_prefix_only: regex ``^[A-Z]{2,6}$``
- 三者都沒有 null guard (.strip() on None raises AttributeError)
"""

import pytest

from core.scraper import (
    is_number_format,
    is_partial_number,
    is_prefix_only,
    search_jav,
)


class TestIsNumberFormat:
    def test_standard_format(self):
        assert is_number_format("ABP-001") is True
        assert is_number_format("SNIS-123") is True

    def test_mixed_case(self):
        assert is_number_format("abp-001") is True
        assert is_number_format("AbP-001") is True

    def test_no_dash(self):
        """Letters followed by 3+ digits without dash"""
        assert is_number_format("ABP001") is True

    def test_with_uc_suffix(self):
        """UC/UNCEN suffixes are stripped before matching"""
        assert is_number_format("SONE-103-UC") is True


    def test_too_few_digits(self):
        """Less than 3 digits rejected (belongs to is_partial_number)"""
        assert is_number_format("ABP-01") is False
        assert is_number_format("ABP-1") is False

    def test_positive_f3a_cases(self):
        """F3-a 正向：200GANA-3360, 529STCV-152, T28-103 經 is_number_format 為 True"""
        assert is_number_format("200GANA-3360") is True
        assert is_number_format("529STCV-152") is True
        assert is_number_format("T28-103") is True

    @pytest.mark.parametrize("val", [
        "三上悠亜",
        "https://evil.com/SONE-103"
    ])
    def test_negative_f3a_cases(self, val: str):
        """F3-a 反向鎖：關鍵字與路徑/網址等雜訊字串經 is_number_format 為 False"""
        assert is_number_format(val) is False


class TestIsPartialNumber:
    def test_valid_partial(self):
        assert is_partial_number("SNIS-1") is True
        assert is_partial_number("ABP12") is True  # no dash, 1-2 digits


class TestIsPrefixOnly:
    def test_valid_prefix(self):
        assert is_prefix_only("ABP") is True
        assert is_prefix_only("SNIS") is True
        assert is_prefix_only("ABCDEF") is True  # 6 chars = max


# ============ search_jav：依 source 參數去問哪幾家、送出什麼番號 ============

@pytest.mark.parametrize("enabled,number,source,asked", [
    (("dmm", "javbus"), "ABP-001", "not-a-real-source", []),
    (("dmm", "javdb"), "ABP-001", "javbus", [("javbus", "ABP-001")]),       # 指定來源：只問它，關著也照問
    (("javbus", "javdb"), "ABP-001", "auto", [("javbus", "ABP-001"), ("javdb", "ABP-001")]),
    (("dmm", "javbus"), "ABP-001", "auto", [("dmm", "ABP-001"), ("javbus", "ABP-001")]),
    (("javbus",), "ABP-001", "dmm", [("dmm", "ABP-001")]),                  # Proxy 欄空著（預設）也照問 DMM
    (("javbus",), "n0762", "javbus", [("javbus", "N0762")]),                # Tokyo Hot：不是 N-0762
])
def test_search_jav_asks_exactly_these_sources(app_sandbox, enabled, number, source, asked):
    app_sandbox.sources(**dict.fromkeys(enabled))
    assert search_jav(number, source=source) is None
    assert app_sandbox.asked == asked
