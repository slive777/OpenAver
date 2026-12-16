"""alias_view V 規則純函式測試（TASK-220-T1）。"""

from core.database.alias import AliasRecord
from core.actress_edit import alias_view


def test_alias_view_excludes_own_name_for_non_primary_card():
    """卡名只是別人那組的別名 → 顯示其他成員（含主名），不含自己。"""
    record = AliasRecord(primary_name="凰華りん", aliases=["一之瀬すず", "舊名X"])
    assert alias_view(record, "一之瀬すず") == ["凰華りん", "舊名X"]
