import plistlib
import shutil

import pytest

from windows import launcher_entry_mac as mac


def make_root(base, name="根 ' 一"):
    root = base / name
    app = root / "OpenAver.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "MacOS" / "applet").write_bytes(b"original applet")
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": mac.BUNDLE_ID}))
    (root / ".openaver-launch.sh").write_text("original script")
    return root


def snapshot(path):
    if not path.exists():
        return {}
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob('*') if p.is_file()}


def test_remove_only_deletes_our_own_entry(tmp_path):
    root = make_root(tmp_path)
    apps = tmp_path / "應用 ' 程式"
    app = apps / "OpenAver.app"
    app.mkdir(parents=True)
    for identifier in (None, "other"):
        if identifier:
            (app / "Contents").mkdir()
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": identifier}))
        before = snapshot(apps)
        assert mac.add(root, apps)["reason"] == "foreign"
        assert mac.remove(root, apps)["reason"] == "foreign"
        assert snapshot(apps) == before
    shutil.rmtree(app)
    other = apps / "其他.app"
    other.mkdir()
    (other / "data").write_bytes(b"keep")
    before = snapshot(root)
    assert mac.add(root, apps)["added"]
    assert mac.remove(root, apps)["ok"]
    assert mac.remove(root, apps)["ok"]
    assert snapshot(root) == before and (other / "data").read_bytes() == b"keep"
    assert not app.exists() and not (apps / ".openaver-launch.sh").exists()


def test_state_follows_actual_place_after_move(tmp_path):
    a = make_root(tmp_path)
    b = make_root(tmp_path, "根 ' 二")
    apps = tmp_path / "應用 ' 程式"
    assert mac.add(a, apps)["added"]
    assert not mac.state(b, apps)["added"]
    (apps / ".openaver-launch.sh").unlink()
    assert not mac.state(a, apps)["added"]


def test_trash_copy_leaves_bundle_untouched(tmp_path):
    root = make_root(tmp_path)
    apps = tmp_path / "應用 ' 程式"
    before = snapshot(root)
    assert mac.add(root, apps)["added"]
    shutil.rmtree(apps / "OpenAver.app")
    assert not mac.state(root, apps)["added"]
    assert mac.remove(root, apps)["ok"]
    assert snapshot(root) == before and not (apps / ".openaver-launch.sh").exists()


@pytest.mark.parametrize("case", ["readd_A_to_B", "add_failure_cleanup", "same_site_refused"])
def test_readd_and_same_site_never_break_entry(tmp_path, monkeypatch, case):
    root = make_root(tmp_path)
    apps = tmp_path / "應用 ' 程式"
    before = snapshot(root)
    if case == "readd_A_to_B":
        other = make_root(tmp_path, "根 ' 二")
        assert mac.add(root, apps)["added"]
        assert snapshot(apps / "OpenAver.app") == snapshot(root / "OpenAver.app")
        assert mac.add(other, apps)["added"]
        assert mac.state(other, apps)["added"] and not mac.state(root, apps)["added"]
        assert (apps / ".openaver-launch.sh").read_text() == mac._script(other)
        (apps / "OpenAver.app" / "Contents" / "MacOS" / "applet").unlink()
        assert not mac.state(other, apps)["added"]
        assert mac.add(other, apps)["added"]
    elif case == "add_failure_cleanup":
        assert mac.add(root, apps)["added"]
        for obj, attr in ((mac.shutil, "copytree"), (mac.os, "rename"), (mac, "atomic_write")):
            with monkeypatch.context() as patch:
                def fail(*args, **kwargs):
                    raise OSError("injected")
                patch.setattr(obj, attr, fail)
                assert mac.add(root, apps)["reason"] == "write_failed"
            assert not (apps / ".OpenAver.app.oa-tmp").exists()
            assert mac.state(root, apps)["added"] == ((apps / "OpenAver.app" / "Contents" / "MacOS" / "applet").exists() and (apps / ".openaver-launch.sh").exists())
        assert snapshot(root) == before
    else:
        nested = root / "內 ' apps"
        nested.mkdir()
        link = tmp_path / "連結 ' 根"
        link.symlink_to(root, target_is_directory=True)
        alias_apps = tmp_path / "別 ' apps"
        alias_apps.mkdir()
        (alias_apps / "OpenAver.app").symlink_to(root, target_is_directory=True)
        for directory in (root, tmp_path, link, nested, alias_apps):
            before_all = snapshot(root)
            assert mac.state(root, directory)["supported"] is False
            assert mac.add(root, directory)["reason"] == "unsupported"
            assert mac.remove(root, directory)["reason"] == "unsupported"
            assert snapshot(root) == before_all
