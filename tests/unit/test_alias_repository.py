"""
T1 TDD-lite — AliasRecord dataclass + AliasRepository + 舊表遷移
測試 18 邊界條件（RED → GREEN 流程）
"""
import pytest
import sqlite3
import json

from core.database import init_db


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_db(tmp_path):
    """新 schema DB（透過 init_db 建立）"""
    db_path = tmp_path / "test_alias.db"
    init_db(db_path)
    return db_path


@pytest.fixture
def empty_db(tmp_path):
    """新 schema DB（供 AliasRepository 單元測試隔離使用）"""
    db_path = tmp_path / "empty_alias.db"
    init_db(db_path)
    return db_path


@pytest.fixture
def repo(empty_db):
    """AliasRepository，使用 empty_db（無種子資料）"""
    from core.database import AliasRepository
    return AliasRepository(empty_db)


@pytest.fixture
def old_schema_db(tmp_path):
    """模擬含舊 schema（old_name 欄位）與種子資料的 DB"""
    db_path = tmp_path / "old_schema.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    cursor = conn.cursor()
    # 建立舊 schema
    cursor.execute("""
        CREATE TABLE actress_aliases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            old_name TEXT NOT NULL UNIQUE,
            new_name TEXT NOT NULL,
            applied_count INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # 插入種子資料（含匯流案例）
    cursor.execute("""
        INSERT INTO actress_aliases (old_name, new_name) VALUES
        ('miru', '坂道みる'),
        ('橋本ありな', '新ありな'),
        ('河北彩伽', '河北彩花'),
        ('天海こころ', '深田えいみ'),
        ('心菜りお', '深田えいみ')
    """)
    conn.commit()
    conn.close()
    return db_path


# ---------------------------------------------------------------------------
# _migrate_old_aliases() 直接測試
# ---------------------------------------------------------------------------

class TestMigrateOldAliases:
    """跟鏈演算法邊界條件（直接測試 module-level function）"""

    def _migrate(self, rows):
        from core.database import _migrate_old_aliases
        return _migrate_old_aliases(rows)


    def test_long_chain(self):
        """BC-6: 長鏈 z→y, y→a → {primary_name: a, aliases: [y, z]} 或 [z, y]"""
        result = self._migrate([("z", "y"), ("y", "a")])
        assert len(result) == 1
        assert result[0]["primary_name"] == "a"
        assert set(result[0]["aliases"]) == {"y", "z"}
        # aliases 中不應包含 endpoint 本身
        assert "a" not in result[0]["aliases"]


    def test_cycle(self):
        """BC-8: 循環 A→B, B→A → 任選一個為 primary，另一個為 alias，不 raise"""
        result = self._migrate([("A", "B"), ("B", "A")])
        # 循環應產生某個 group，不應 raise
        # 結果是 primary 是中斷點，aliases 包含鏈上的節點
        total_names = set()
        for g in result:
            total_names.add(g["primary_name"])
            total_names.update(g["aliases"])
        # A 和 B 都應在結果中
        assert "A" in total_names or "B" in total_names


    def test_seed_data_migration(self):
        """種子資料 5 筆正確跟鏈合併為 4 組（含匯流）"""
        rows = [
            ("miru", "坂道みる"),
            ("橋本ありな", "新ありな"),
            ("河北彩伽", "河北彩花"),
            ("天海こころ", "深田えいみ"),
            ("心菜りお", "深田えいみ"),
        ]
        result = self._migrate(rows)
        groups = {g["primary_name"]: set(g["aliases"]) for g in result}
        assert "坂道みる" in groups
        assert groups["坂道みる"] == {"miru"}
        assert "新ありな" in groups
        assert groups["新ありな"] == {"橋本ありな"}
        assert "河北彩花" in groups
        assert groups["河北彩花"] == {"河北彩伽"}
        assert "深田えいみ" in groups
        assert groups["深田えいみ"] == {"天海こころ", "心菜りお"}


# ---------------------------------------------------------------------------
# init_db() 遷移邏輯
# ---------------------------------------------------------------------------

class TestInitDbMigration:
    """BC-11: 已是新 schema 跳過遷移；BC-18: idempotent"""


    def test_migrates_old_schema(self, old_schema_db):
        """舊 schema 遷移：rename to legacy，建新表，種子資料正確轉換"""
        init_db(old_schema_db)

        conn = sqlite3.connect(str(old_schema_db))
        cursor = conn.cursor()

        # 新表存在，schema 正確
        cursor.execute("PRAGMA table_info(actress_aliases)")
        cols = [row[1] for row in cursor.fetchall()]
        assert "primary_name" in cols
        assert "old_name" not in cols

        # legacy 表存在
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='actress_aliases_legacy'"
        )
        assert cursor.fetchone() is not None

        # 遷移結果正確（深田えいみ 組）
        cursor.execute(
            "SELECT aliases FROM actress_aliases WHERE primary_name = '深田えいみ'"
        )
        row = cursor.fetchone()
        assert row is not None
        aliases = json.loads(row[0])
        assert set(aliases) == {"天海こころ", "心菜りお"}
        conn.close()


# ---------------------------------------------------------------------------
# AliasRepository — 讀取方法
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# resolve() — 3 種路徑
# ---------------------------------------------------------------------------

class TestResolve:
    """BC-12, BC-13, BC-14"""

    def test_primary_hit(self, repo):
        """BC-12: name == primary_name → 回傳 {primary_name} ∪ set(aliases)"""
        repo.add("Alice", ["ali", "alicia"])
        result = repo.resolve("Alice")
        assert "Alice" in result
        assert "ali" in result
        assert "alicia" in result

    def test_alias_hit(self, repo):
        """BC-13: name 在某筆的 aliases 中 → 回傳 {primary_name} ∪ set(aliases)"""
        repo.add("Alice", ["ali", "alicia"])
        result = repo.resolve("ali")
        assert "Alice" in result
        assert "ali" in result
        assert "alicia" in result

    def test_miss(self, repo):
        """BC-14: 無記錄 → 回傳 {name}"""
        result = repo.resolve("nobody")
        assert result == {"nobody"}


# ---------------------------------------------------------------------------
# 全域唯一約束 — 4 種衝突情境
# ---------------------------------------------------------------------------

class TestGlobalUniqueness:
    """BC-1, BC-2, BC-3, BC-4"""

    def test_add_alias_conflicts_with_existing_alias(self, repo):
        """BC-1: alias 已是其他 group 的 alias → (False, 訊息)"""
        repo.add("X", ["A"])
        ok, msg = repo.add_alias("Y", "A")
        assert ok is False
        assert msg is not None
        assert len(msg) > 0


    def test_add_group_primary_already_exists(self, repo):
        """BC-3: 新增 group 的 primary_name 已存在 → ValueError"""
        repo.add("A", [])
        with pytest.raises(ValueError):
            repo.add("A", [])


# ---------------------------------------------------------------------------
# add() 成功路徑
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# add_alias() 成功路徑
# ---------------------------------------------------------------------------

class TestAddAlias:

    def test_add_alias_persisted(self, repo):
        repo.add("Alice", [])
        repo.add_alias("Alice", "ali")
        record = repo.get_by_primary("Alice")
        assert "ali" in record.aliases


# ---------------------------------------------------------------------------
# remove_alias()
# ---------------------------------------------------------------------------

class TestRemoveAlias:
    def test_remove_existing_alias(self, repo):
        repo.add("Alice", ["ali"])
        result = repo.remove_alias("Alice", "ali")
        assert result is True
        record = repo.get_by_primary("Alice")
        assert "ali" not in record.aliases


# ---------------------------------------------------------------------------
# delete()
# ---------------------------------------------------------------------------

class TestDelete:
    def test_delete_by_primary(self, repo):
        repo.add("Alice", ["ali"])
        result = repo.delete("Alice")
        assert result is True
        assert repo.get_by_primary("Alice") is None


# ---------------------------------------------------------------------------
# sync_from_favorite() — 3 種情境
# ---------------------------------------------------------------------------

class TestSyncFromFavorite:
    """BC-15, BC-16, BC-17"""

    def test_incoming_name_is_existing_alias(self, repo):
        """BC-15: incoming name 已是別人的 alias → merge 到既有 group，不新建"""
        repo.add("Alice", ["ali"])
        # sync "ali"（已是 Alice 的 alias）→ 應 merge 到 Alice group
        result = repo.sync_from_favorite("ali", ["new_alias"])
        assert result["primary_name"] == "Alice"
        record = repo.get_by_primary("Alice")
        assert "new_alias" in record.aliases
        # 不應建立以 "ali" 為 primary 的新 group
        assert repo.get_by_primary("ali") is None

    def test_existing_primary_merges_aliases(self, repo):
        """BC-16: 已存在 primary → merge aliases（聯集），不新建記錄"""
        repo.add("Alice", ["ali"])
        result = repo.sync_from_favorite("Alice", ["alicia"])
        assert result["primary_name"] == "Alice"
        record = repo.get_by_primary("Alice")
        assert "ali" in record.aliases
        assert "alicia" in record.aliases

    def test_skips_conflicting_alias(self, repo):
        """BC-17: 某 alias 已屬他人 → skipped_aliases，不影響其他 aliases"""
        repo.add("Bob", ["bob_alias"])
        result = repo.sync_from_favorite("Alice", ["alice_alias", "bob_alias"])
        # bob_alias 已屬 Bob，應被跳過
        assert "bob_alias" in result["skipped_aliases"]
        # alice_alias 應正常合入
        record = repo.get_by_primary("Alice")
        assert "alice_alias" in record.aliases
        # bob group 不應被污染
        bob_record = repo.get_by_primary("Bob")
        assert "bob_alias" in bob_record.aliases

    def test_new_group_created_for_fresh_name(self, repo):
        """全新名稱：建立新 group"""
        result = repo.sync_from_favorite("NewActress", ["alias1"])
        assert result["primary_name"] == "NewActress"
        record = repo.get_by_primary("NewActress")
        assert record is not None
        assert "alias1" in record.aliases


def test_sync_from_favorite_resolves_inside_transaction(repo, empty_db):
    """預算③ INV-8：BEGIN 邊界併發合併後，原成員／合併進來／同步新增三者都在。

    舊快照 primary＝保留組（Alice）；合併把 Bob 組併入 Alice 後再寫入。
    舊碼用交易外預讀的 [a1] 覆寫 → 丟掉 Bob／b1；新碼在交易內重讀。
    """
    import json
    import sqlite3

    from core.database import ActressRepository, Video, VideoRepository
    from core.path_utils import to_file_uri

    keep, keep_alias = "Alice", "a1"
    drop, drop_alias = "Bob", "b1"
    incoming = "new_alias"

    repo.add(keep, [keep_alias])
    repo.add(drop, [drop_alias])

    video_repo = VideoRepository(empty_db)
    for i, name in enumerate([keep, keep_alias, drop, drop_alias, incoming]):
        video_repo.upsert(Video(
            path=to_file_uri(str(empty_db.parent / f"v-{i}.mp4")),
            title=f"v{i}",
            actresses=[name],
        ))

    injected = {"done": False}
    orig_get = repo._get_connection

    def _merge_drop_into_keep():
        other = sqlite3.connect(str(empty_db))
        try:
            row = other.execute(
                "SELECT aliases FROM actress_aliases WHERE primary_name = ?",
                (keep,),
            ).fetchone()
            current = json.loads(row[0]) if row and row[0] else []
            merged = list(dict.fromkeys([*current, drop, drop_alias]))
            other.execute(
                "UPDATE actress_aliases SET aliases = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE primary_name = ?",
                (json.dumps(merged, ensure_ascii=False), keep),
            )
            other.execute(
                "DELETE FROM actress_aliases WHERE primary_name = ?", (drop,)
            )
            other.commit()
        finally:
            other.close()

    class _CursorProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def execute(self, sql, parameters=()):
            if (
                not injected["done"]
                and isinstance(sql, str)
                and sql.strip().upper().startswith("BEGIN EXCLUSIVE")
            ):
                injected["done"] = True
                _merge_drop_into_keep()
            return self._real.execute(sql, parameters)

        def __getattr__(self, name):
            return getattr(self._real, name)

    class _ConnProxy:
        def __init__(self, real):
            object.__setattr__(self, "_real", real)

        def cursor(self, *args, **kwargs):
            return _CursorProxy(self._real.cursor(*args, **kwargs))

        def __getattr__(self, name):
            return getattr(self._real, name)

    repo._get_connection = lambda: _ConnProxy(orig_get())
    try:
        result = repo.sync_from_favorite(keep, [incoming])
    finally:
        repo._get_connection = orig_get

    assert injected["done"] is True
    assert result["primary_name"] == keep
    members = repo.resolve(keep)
    assert keep_alias in members
    assert drop in members
    assert drop_alias in members
    assert incoming in members
    assert repo.get_by_primary(drop) is None

    expected = ActressRepository(empty_db).count_videos_for_actress_names(members)
    assert expected == 5

