"""tests/unit/test_data_root.py — core.data_root resolver 正向鎖（TASK-153b-T1／T2）。

期望值一律由本檔位置字面組出，不得呼叫被測 resolver 同源路徑推算。
比對左邊必須讀 production 模組真正在用的值（不得自己串）。
"""
from pathlib import Path
import os
import subprocess
import sys
import textwrap


def _run_clean(code, tmp_path):
    env = os.environ.copy()
    env.pop("OPENAVER_DATA_DIR", None)
    subprocess.run([sys.executable, "-c", textwrap.dedent(code), str(tmp_path)],
                   env=env, check=True)


def test_default_root_matches_existing_output_dir(tmp_path):
    _run_clean("""
        import sys
        from pathlib import Path
        from types import SimpleNamespace
        import core.data_root as data_root_module
        data_root_module._PROJECT_ROOT = Path(sys.argv[1])
        import core.actress_photo as actress_photo
        import core.config as core_config
        import core.thumbnail_cache as thumbnail_cache
        import core.wishlist_cover_cache as wishlist_cover_cache
        from core.database import get_db_path
        from core.readonly_paths import resolve_output_root

        root = Path(sys.argv[1])
        output = root / "output"
        assert data_root_module.get_data_root() == output
        assert data_root_module.get_default_data_root() == output
        assert core_config.CONFIG_PATH == output / "config.json"
        assert core_config.CONFIG_DEFAULT_PATH == root / "web" / "config.default.json"
        db = get_db_path()
        assert db == output / "openaver.db"
        assert db.parent / "openaver.db-wal" == output / "openaver.db-wal"
        assert db.parent / "openaver.db-shm" == output / "openaver.db-shm"
        assert actress_photo.GFRIENDS_DIR == output / "Gfriends"
        assert thumbnail_cache.thumb_file_for("file:///probe").parent.parent == output / "thumb"
        assert wishlist_cover_cache.cover_file_for("PROBE").parent.parent == output / "wishlist_cover"
        lib = resolve_output_root(SimpleNamespace(path="/tmp/probe-source"),
                                  {"scraper": {"external_manager": "off"}})
        assert Path(lib).parent == output / "lib"
    """, tmp_path)


def test_openaver_data_dir_env_var_is_effective(tmp_path):
    _run_clean("""
        import os
        import sys
        from pathlib import Path
        import core.data_root as data_root_module
        root = Path(sys.argv[1])
        data_root_module._PROJECT_ROOT = root
        env_dir = root / "never_created"
        os.environ["OPENAVER_DATA_DIR"] = str(env_dir)
        assert data_root_module.get_data_root() == env_dir
        assert not env_dir.exists()
        assert not (env_dir / "openaver.db").exists()
        assert data_root_module.get_default_data_root() == root / "output"
    """, tmp_path)


def test_resolve_gallery_output_path_absolute_unchanged():
    """非空絕對值 → 原樣 Path。"""
    from core.data_root import resolve_gallery_output_path

    assert resolve_gallery_output_path("/abs/path") == Path("/abs/path")
