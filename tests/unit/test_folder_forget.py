"""Contract tests for folder forgetting."""

import pytest

HASH_VECTORS = [
    {
        "sources": [{"path": "/影片/收藏", "readonly": True}, {"path": "D:\\Media\\"}],
        "mappings": {"/mnt/影片": "Z:\\影片"},
        "mode": "off",
        "sha1": "f10cc95b68777968a6c31ca02feb85b3c90e9228",
    },
    {
        "sources": [{"path": "/media"}],
        "mappings": {},
        "mode": "jellyfin",
        "sha1": "5989038fdff69bfa1ebf2166f2bca61713a8da10",
    },
]


@pytest.mark.parametrize("vector", HASH_VECTORS)
def test_sources_hash_vectors(vector):
    from core.config import iter_gallery_sources
    from core.folder_forget import compute_sources_hash

    sources = iter_gallery_sources({"directories": vector["sources"]})
    assert compute_sources_hash(sources, vector["mappings"], vector["mode"]) == vector["sha1"]

import hashlib
import json
from pathlib import Path

from core.config import iter_gallery_sources
from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri


@pytest.fixture
def env(tmp_path, monkeypatch, isolate_secret_store):
    config_path = tmp_path / "config.json"
    default_path = tmp_path / "default.json"
    default_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("core.config.CONFIG_PATH", config_path)
    monkeypatch.setattr("core.config.CONFIG_DEFAULT_PATH", default_path)
    db = tmp_path / "videos.db"
    init_db(db)
    repo = VideoRepository(db)

    class Env:
        root = tmp_path
        data = isolate_secret_store
        config = config_path

        def write(self, dirs, mode="off", mappings=None):
            config_path.write_text(json.dumps({"gallery": {"directories": dirs, "path_mappings": mappings or {}},
                                               "scraper": {"external_manager": mode}}), encoding="utf-8")
            from core.config import load_config
            load_config()

        def expect(self):
            from core.folder_forget import compute_sources_hash
            cfg = json.loads(config_path.read_text(encoding="utf-8"))
            gal = cfg["gallery"]
            mode = cfg["scraper"]["external_manager"]
            return {"sources_hash": compute_sources_hash(iter_gallery_sources(gal), gal["path_mappings"], mode),
                    "external_manager": mode, "from_mode": mode, "readonly_sources": []}

        def add(self, path, output=""):
            path = Path(path)
            if path.is_absolute():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"video contents")
            repo.upsert(Video(path=to_file_uri(str(path)), output_dir=output, user_tags=["keep"]))
            return to_file_uri(str(path))

        def snapshot(self):
            files = sorted((str(p.relative_to(self.data)), hashlib.sha256(p.read_bytes()).hexdigest())
                           for p in self.data.rglob("*") if p.is_file())
            source_files = sorted((str(p.relative_to(self.root)), hashlib.sha256(p.read_bytes()).hexdigest())
                                  for p in self.root.rglob("*") if p.is_file()
                                  and self.data not in p.parents and p.name not in {"videos.db", "videos.db-wal", "videos.db-shm", "config.json", "default.json"})
            return config_path.read_bytes(), [(v.path, v.user_tags) for v in repo.get_all()], files + source_files

    result = Env()
    result.repo = repo
    return result


@pytest.mark.parametrize("case", [
    "nested_remove_parent_keeps_child", "nested_remove_child_only", "remove_dup_general_keeps_cards",
    "remove_dup_ro_keeps_lib", "switch_dup_ro_first", "switch_dup_wr_first",
    "trailing_slash_remove_dup", "trailing_slash_switch",
], ids=lambda case: case)
def test_forget_ownership(env, case):
    from core.folder_forget import forget_source, switch_mode
    from core.readonly_paths import resolve_output_root

    parent = "D:/media" if case == "remove_dup_general_keeps_cards" else str(env.root / "media")
    child = parent + "/child"
    parent_card = env.add(Path(parent) / "a.mp4")
    child_card = env.add(Path(child) / "b.mp4")
    if case.startswith("nested"):
        dirs = [{"path": parent, "readonly": False}, {"path": child, "readonly": False}]
        target = parent if case == "nested_remove_parent_keeps_child" else child
        expected = {child_card} if target == parent else {parent_card}
    else:
        ro = "ro" in case or case.startswith("switch")
        first = {"path": parent + ("/" if "trailing" in case else ""), "readonly": ro}
        second_path = parent.upper() if case == "remove_dup_general_keeps_cards" else parent
        second = {"path": second_path, "readonly": ro}
        if case.startswith("switch") or case == "trailing_slash_switch":
            first["readonly"], second["readonly"] = (True, False)
            if case == "switch_dup_wr_first":
                first, second = second, first
        dirs = [first, second]
        target = first["path"]
        expected = {parent_card, child_card}
    env.write(dirs)
    if case == "remove_dup_ro_keeps_lib":
        source = iter_gallery_sources({"directories": dirs})[0]
        lib = Path(resolve_output_root(source, {"scraper": {"external_manager": "off"}}))
        lib.mkdir(parents=True)
        (lib / "keep").write_text("keep")
    baseline = env.snapshot()
    if case.startswith("switch") or case == "trailing_slash_switch":
        result = switch_mode("jellyfin", env.expect(), repo=env.repo)
    else:
        result = forget_source(target, "remove", env.expect(), repo=env.repo)
    assert result["success"]
    assert {v.path for v in env.repo.get_all()} == expected
    assert all(v.user_tags == ["keep"] for v in env.repo.get_all())
    assert baseline[0] and baseline[1]
    after = env.snapshot()
    assert after[0] != baseline[0]
    assert len(json.loads(after[0])["gallery"]["directories"]) == 1
    assert after[2] == baseline[2]
    if case == "remove_dup_ro_keeps_lib":
        assert (lib / "keep").exists()


@pytest.mark.parametrize("case", [
    "stale_new_ro_source", "stale_same_path_flipped_ro", "stale_writable_child_vanished",
    "stale_mappings_only", "stale_from_mode", "stale_single_remove_writable_child_vanished",
], ids=lambda case: case)
def test_forget_stale_scope_refuses(env, case):
    from core.folder_forget import forget_source, switch_mode
    parent = str(env.root / "media")
    child = parent + "/child"
    dirs = [{"path": parent, "readonly": True}, {"path": child, "readonly": False}]
    env.write(dirs)
    env.add(Path(child) / "b.mp4")
    expect = env.expect()
    if case == "stale_new_ro_source":
        dirs.append({"path": str(env.root / "new"), "readonly": True})
    elif case == "stale_same_path_flipped_ro":
        dirs[0]["readonly"] = False
    elif "child_vanished" in case:
        dirs.pop()
    mappings = {"a": "b"} if case == "stale_mappings_only" else {}
    mode = "emby" if case == "stale_from_mode" else "off"
    env.write(dirs, mode, mappings)
    before = env.snapshot()
    if case.startswith("stale_single"):
        result = forget_source(parent, "remove", expect, repo=env.repo)
    else:
        result = switch_mode("jellyfin", expect, repo=env.repo)
    assert result["reason"] == "stale_scope"
    assert env.snapshot() == before


@pytest.mark.parametrize("case", [
    "off_ro_removes_lib", "general_dir_keeps_sidecars", "external_mode_ro_keeps_files",
    "switch_external_to_external_keeps_files", "lib_shared_by_child_card", "lib_shared_no_mapping",
    "lib_shared_with_mapping", "lib_shared_mapping_added_later", "lib_shared_unresolvable_keeps",
    "lib_shared_elsewhere_drive", "lib_shared_missing_candidate", "lib_shared_old_mapping_missing",
], ids=lambda case: case)
def test_forget_lib_folder_scope(env, case, monkeypatch):
    from core.folder_forget import forget_source, switch_mode
    from core.readonly_paths import resolve_output_root
    parent = str(env.root / "media")
    child = parent + "/child"
    ro = case != "general_dir_keeps_sidecars"
    source = {"path": parent, "readonly": ro}
    shared = case.startswith("lib_shared")
    other = child if case == "lib_shared_by_child_card" else str(env.root / "other")
    dirs = [source] + ([{"path": other, "readonly": False}] if shared else [])
    mode = "jellyfin" if case in ("external_mode_ro_keeps_files", "switch_external_to_external_keeps_files") else "off"
    local = Path(resolve_output_root(iter_gallery_sources({"directories": [source]})[0],
                                     {"scraper": {"external_manager": "off"}}))
    if case != "lib_shared_missing_candidate":
        local.mkdir(parents=True)
        (local / "keep.nfo").write_text("metadata")
    if mode != "off":
        source["output_path"] = str(local)
    sidecar = Path(parent) / "sidecar.nfo"
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text("sidecar")
    mappings = {}
    if case in ("lib_shared_with_mapping", "lib_shared_mapping_added_later", "lib_shared_elsewhere_drive", "lib_shared_old_mapping_missing"):
        monkeypatch.setattr("core.path_utils.CURRENT_ENV", "wsl")
        destination = r"Z:\media" if case != "lib_shared_mapping_added_later" else r"\\NAS\share"
        mappings = {str(env.data): destination}
    output_root = env.data / "elsewhere" if case == "lib_shared_elsewhere_drive" else local
    output = to_file_uri(str(output_root / "movie"), mappings if case in ("lib_shared_with_mapping", "lib_shared_elsewhere_drive", "lib_shared_old_mapping_missing") else {})
    if case == "lib_shared_old_mapping_missing":
        mappings = {}
    if case == "lib_shared_unresolvable_keeps":
        output = "file://remote.invalid/path"
    env.write(dirs, mode, mappings)
    env.add(Path(parent) / "a.mp4")
    if shared:
        env.add(Path(other) / "b.mp4", output)
    before = env.snapshot()
    if case == "switch_external_to_external_keeps_files":
        result = switch_mode("emby", env.expect(), repo=env.repo)
    else:
        result = forget_source(parent, "remove", env.expect(), repo=env.repo)
    assert result["success"]
    assert sidecar.read_text() == "sidecar"
    assert (Path(parent) / "a.mp4").read_bytes() == b"video contents"
    if shared:
        assert (Path(other) / "b.mp4").read_bytes() == b"video contents"
    assert before[0] and before[1] and before[2]
    if case in ("off_ro_removes_lib", "lib_shared_elsewhere_drive", "lib_shared_missing_candidate"):
        assert not local.exists()
        assert result["removed_output"] is (case != "lib_shared_missing_candidate")
        assert result["kept_output"] is None
    else:
        assert (local / "keep.nfo").read_text() == "metadata"
        if shared:
            assert result["kept_output"] == "shared_by_other_source"


@pytest.mark.parametrize("case", ["lib_is_symlink"], ids=lambda case: case)
def test_forget_lib_folder_link_kept(env, case):
    from core.folder_forget import forget_source
    from core.readonly_paths import resolve_output_root
    source = {"path": str(env.root / "media"), "readonly": True}
    env.write([source])
    candidate = Path(resolve_output_root(iter_gallery_sources({"directories": [source]})[0],
                                         {"scraper": {"external_manager": "off"}}))
    candidate.parent.mkdir(parents=True, exist_ok=True)
    target = candidate.parent / "target"
    target.mkdir()
    (target / "keep").write_text("safe")
    candidate.symlink_to(target, target_is_directory=True)
    result = forget_source(source["path"], "remove", env.expect(), repo=env.repo)
    assert result["kept_output"] == "is_link_or_outside"
    assert (target / "keep").read_text() == "safe"


@pytest.mark.parametrize("switch", [False, True])
def test_partial_completion_and_cache_failure(env, monkeypatch, switch):
    from core.folder_forget import forget_source, switch_mode
    from core.readonly_paths import resolve_output_root
    source = {"path": str(env.root / "media"), "readonly": True}
    env.write([source])
    env.add(Path(source["path"]) / "a.mp4")
    candidate = Path(resolve_output_root(iter_gallery_sources({"directories": [source]})[0],
                                         {"scraper": {"external_manager": "off"}}))
    candidate.mkdir(parents=True)
    attempts = []
    def fail_remove(path):
        attempts.append(path)
        raise OSError("injected")
    def fail_cache(path):
        raise OSError("injected")
    monkeypatch.setattr("core.folder_forget.shutil.rmtree", fail_remove)
    monkeypatch.setattr("core.folder_forget.thumbnail_cache.invalidate", fail_cache)
    if switch:
        result = switch_mode("jellyfin", env.expect(), repo=env.repo)
        assert result["kept_outputs"] == [{"folder": source["path"], "kept_output": "incomplete"}]
    else:
        result = forget_source(source["path"], "remove", env.expect(), repo=env.repo)
        assert result["kept_output"] == "incomplete"
    assert result["success"] and result["deleted_cards"] == 1
    assert result["message"] == "輸出夾沒有清乾淨"
    assert len(attempts) == 1 and env.repo.count() == 0
    assert json.loads(env.config.read_text())["gallery"]["directories"] == []


def test_delete_by_paths_crosses_batch(env):
    paths = [to_file_uri(str(env.root / "media" / f"{n}.mp4")) for n in range(501)]
    env.repo.upsert_batch([Video(path=path) for path in paths])
    assert env.repo.delete_by_paths(paths) == 501
    assert env.repo.count() == 0


@pytest.mark.parametrize('readonly,action', [(True, 'readonly_on'), (False, 'readonly_off')])
def test_repeated_readonly_change_refuses_without_side_effects(env, readonly, action):
    from core.folder_forget import forget_source
    from core.readonly_paths import resolve_output_root

    source = {'path': str(env.root / 'media'), 'readonly': not readonly}
    env.write([source])
    env.add(Path(source['path']) / 'a.mp4')
    assert forget_source(source['path'], action, env.expect(), repo=env.repo)['success']
    env.add(Path(source['path']) / 'a.mp4')
    source['readonly'] = readonly
    lib = Path(resolve_output_root(iter_gallery_sources({'directories': [source]})[0],
                                   {'scraper': {'external_manager': 'off'}}))
    lib.mkdir(parents=True, exist_ok=True)
    (lib / 'keep').write_text('keep')
    before, count = env.snapshot(), env.repo.count()
    result = forget_source(source['path'], action, env.expect(), repo=env.repo)
    assert result['reason'] == 'stale_scope'
    assert env.repo.count() == count
    assert lib.is_dir()
    assert env.snapshot() == before


def test_repeated_mode_refuses_without_side_effects(env):
    from core.folder_forget import switch_mode
    from core.readonly_paths import resolve_output_root

    source = {'path': str(env.root / 'media'), 'readonly': True}
    lib = Path(resolve_output_root(iter_gallery_sources({'directories': [source]})[0],
                                   {'scraper': {'external_manager': 'off'}}))
    env.write([source])
    env.add(Path(source['path']) / 'a.mp4')
    lib.mkdir(parents=True)
    (lib / 'keep').write_text('keep')
    assert switch_mode('jellyfin', env.expect(), repo=env.repo)['success']
    assert env.repo.count() == 0
    assert not lib.exists()

    env.write([source])
    env.add(Path(source['path']) / 'a.mp4')
    lib.mkdir(parents=True)
    (lib / 'keep').write_text('keep')
    before, count = env.snapshot(), env.repo.count()
    result = switch_mode('off', env.expect(), repo=env.repo)
    assert result['reason'] == 'stale_scope'
    assert env.repo.count() == count
    assert lib.is_dir()
    assert env.snapshot() == before
