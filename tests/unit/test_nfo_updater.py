"""Tests for NFO user tag updates."""

import xml.etree.ElementTree as ET

from core.nfo_updater import update_nfo_user_tags


class TestUpdateNfoUserTags:
    """update_nfo_user_tags() — user_tag 清空再寫入"""

    def test_replace_existing_user_tags_with_new_list(self, tmp_path):
        """含 2 個 <user_tag> 的 NFO + ["new1","new2","new3"] → return True，讀回 <user_tag> 恰 3 個。"""
        nfo = tmp_path / "test.nfo"
        nfo.write_text(
            '<?xml version="1.0" encoding="utf-8"?>'
            '<movie><title>test</title>'
            '<user_tag>old1</user_tag>'
            '<user_tag>old2</user_tag>'
            '</movie>',
            encoding="utf-8",
        )
        result = update_nfo_user_tags(str(nfo), ["new1", "new2", "new3"])
        assert result is True
        root = ET.parse(str(nfo)).getroot()
        user_tags = root.findall('user_tag')
        assert len(user_tags) == 3
        texts = [e.text for e in user_tags]
        assert "new1" in texts
        assert "new2" in texts
        assert "new3" in texts

    def test_empty_list_clears_all_user_tags(self, tmp_path):
        """傳 [] → 所有 <user_tag> 被清除。"""
        nfo = tmp_path / "test.nfo"
        nfo.write_text(
            '<?xml version="1.0" encoding="utf-8"?>'
            '<movie><user_tag>a</user_tag><user_tag>b</user_tag></movie>',
            encoding="utf-8",
        )
        result = update_nfo_user_tags(str(nfo), [])
        assert result is True
        root = ET.parse(str(nfo)).getroot()
        assert len(root.findall('user_tag')) == 0

