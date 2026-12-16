"""女優編輯相關純函式（TASK-220：別名顯示 V 規則）。"""

from __future__ import annotations

from typing import Optional

from core.database.alias import AliasRecord, AliasRepository
from core.logger import get_logger

logger = get_logger(__name__)


def alias_view(record: Optional[AliasRecord], name: str) -> list[str]:
    """V(N) = ({primary} ∪ aliases) − {N}；沒命中任何組 → []。

    順序：primary 在前、aliases 依表內順序，去重。
    """
    if record is None:
        return []
    members = list(dict.fromkeys([record.primary_name, *record.aliases]))
    return [n for n in members if n != name]


def card_alias_lookup(records=None) -> dict[str, AliasRecord]:
    """建 name → AliasRecord 查表；鍵＝每個 primary 與每個 alias。

    records=None 時才呼叫 AliasRepository().get_all()。
    primary 命中優先於 alias 命中（先填 alias、再填 primary 覆蓋）。
    """
    if records is None:
        records = AliasRepository().get_all()
    lookup: dict[str, AliasRecord] = {}
    for record in records:
        for alias in record.aliases:
            lookup[alias] = record
    for record in records:
        lookup[record.primary_name] = record
    return lookup


def alias_view_for_name(name: str) -> list[str]:
    """單卡路徑：以 primary 或 alias 取組，再套 alias_view。"""
    repo = AliasRepository()
    record = repo.get_by_primary(name) or repo.find_by_alias(name)
    return alias_view(record, name)
