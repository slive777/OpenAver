"""macOS launcher filename contracts."""

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("build_macos", REPO_ROOT / "build_macos.py")
build_macos = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_macos)


def test_applet_calls_the_launch_script_build_writes(monkeypatch, tmp_path):
    monkeypatch.setattr(build_macos, "BUILD_DIR", tmp_path)
    root = tmp_path / "OpenAver"
    root.mkdir()
    build_macos.create_launcher_scripts()
    assert (root / build_macos.LAUNCH_SCRIPT_NAME).is_file()
    assert build_macos.LAUNCH_SCRIPT_NAME in build_macos.LAUNCHER_APPLESCRIPT


def test_build_does_not_write_openaver_command(monkeypatch, tmp_path):
    monkeypatch.setattr(build_macos, "BUILD_DIR", tmp_path)
    root = tmp_path / "OpenAver"
    root.mkdir()
    build_macos.create_launcher_scripts()
    assert not (root / "OpenAver.command").exists()
    assert (root / "OpenAver_Debug.command").is_file()
