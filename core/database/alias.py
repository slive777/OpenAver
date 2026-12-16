"""core.database.alias — AliasRecord 與 AliasRepository（女優別名，spec-87 子模組）。"""
import json
from dataclasses import dataclass, field, asdict
from typing import Optional, List
from datetime import datetime

from ._alias_base import _AliasRepositoryBase


@dataclass
class AliasRecord:
    """新版女優別名資料模型（平坦 group schema）"""
    primary_name: str = ""
    aliases: List[str] = field(default_factory=list)  # JSON array
    source: str = "manual"  # 'manual' | 'auto'
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def to_dict(self) -> dict:
        """轉為字典（JSON 欄位序列化）"""
        data = asdict(self)
        data["aliases"] = json.dumps(self.aliases, ensure_ascii=False)
        if self.created_at:
            data["created_at"] = self.created_at.isoformat()
        if self.updated_at:
            data["updated_at"] = self.updated_at.isoformat()
        return data

    @classmethod
    def from_row(cls, row: tuple, columns: List[str]) -> "AliasRecord":
        """從資料庫 row 建立"""
        data = dict(zip(columns, row, strict=True))
        if "aliases" in data and data["aliases"]:
            try:
                data["aliases"] = json.loads(data["aliases"])
            except json.JSONDecodeError:
                data["aliases"] = []
        else:
            data["aliases"] = []
        if "created_at" in data and data["created_at"]:
            if isinstance(data["created_at"], str):
                data["created_at"] = datetime.fromisoformat(data["created_at"])
        if "updated_at" in data and data["updated_at"]:
            if isinstance(data["updated_at"], str):
                data["updated_at"] = datetime.fromisoformat(data["updated_at"])
        return cls(**data)


class AliasRepository(_AliasRepositoryBase[AliasRecord]):
    """新版女優別名資料存取層（平坦 group schema）"""

    _table = "actress_aliases"
    _sql_alias = "aa"
    _record_cls = AliasRecord

    def _target_record_cursor(self, cursor, name: str) -> Optional[AliasRecord]:
        """同一 cursor、交易內解析 name 所屬組（primary 或 alias hit）。"""
        cursor.execute(
            f"SELECT * FROM {self._table} WHERE primary_name = ?", (name,)
        )
        row = cursor.fetchone()
        if row:
            return self._record_cls.from_row(row, self._get_columns())
        cursor.execute(
            f"""SELECT {self._sql_alias}.* FROM {self._table} {self._sql_alias},
                       json_each({self._sql_alias}.aliases)
               WHERE json_each.value = ?""",
            (name,),
        )
        row = cursor.fetchone()
        if row:
            return self._record_cls.from_row(row, self._get_columns())
        return None

    def sync_from_favorite(
        self, name: str, aliases: List[str], source: str = "auto"
    ) -> dict:
        """
        從 favorite 同步 alias group（resolve-first，CD-6；INV-8 交易內解析）。

        Returns:
            {"primary_name": str, "skipped_aliases": list[str]}
        """
        # §46 guard: 無既有記錄 + 輸入 aliases 為空 → 不建空記錄、不開交易
        if not aliases:
            if (
                self.get_by_primary(name) is None
                and self.find_by_alias(name) is None
            ):
                return {"primary_name": name, "skipped_aliases": []}

        conn = self._get_connection()
        cursor = conn.cursor()
        skipped: List[str] = []
        try:
            cursor.execute("BEGIN EXCLUSIVE")

            target_record = self._target_record_cursor(cursor, name)
            target_primary = target_record.primary_name if target_record else name

            if target_record is None and not aliases:
                conn.rollback()
                return {"primary_name": target_primary, "skipped_aliases": []}

            merged_aliases: List[str] = (
                list(target_record.aliases) if target_record else []
            )
            for alias in aliases:
                if alias == target_primary or alias in merged_aliases:
                    continue
                ok, _ = self._check_global_uniqueness_cursor(
                    cursor, alias, exclude_primary=target_primary
                )
                if not ok:
                    skipped.append(alias)
                else:
                    merged_aliases.append(alias)

            aliases_json = json.dumps(merged_aliases, ensure_ascii=False)
            if target_record is None:
                cursor.execute(
                    """INSERT INTO actress_aliases (primary_name, aliases, source)
                       VALUES (?, ?, ?)""",
                    (target_primary, aliases_json, source),
                )
            else:
                cursor.execute(
                    """UPDATE actress_aliases
                       SET aliases = ?, source = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE primary_name = ?""",
                    (aliases_json, source, target_primary),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return {"primary_name": target_primary, "skipped_aliases": skipped}
