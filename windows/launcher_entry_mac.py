"""Manage the macOS Applications copy of the OpenAver launcher."""

import os
import plistlib
import shlex
import shutil
from pathlib import Path

from core.atomic_write import atomic_write
from core.logger import get_logger

logger = get_logger(__name__)
BUNDLE_ID = "io.github.slive777.openaver"


def _paths(root, apps_dir):
    return Path(root).absolute(), Path(apps_dir) if apps_dir is not None else Path.home() / "Applications"


def same_site(root, apps_dir):
    root = Path(os.path.realpath(root))
    apps = Path(os.path.realpath(apps_dir))
    target = Path(os.path.realpath(apps / "OpenAver.app"))
    return root == apps or root in apps.parents or apps in root.parents or target == root or root in target.parents


def _bundle_id(app):
    try:
        with (app / "Contents" / "Info.plist").open("rb") as stream:
            return plistlib.load(stream).get("CFBundleIdentifier")
    except (OSError, ValueError, plistlib.InvalidFileException, TypeError, AttributeError):
        return None


def _is_ours(app):
    return _bundle_id(app) == BUNDLE_ID


def _script(root):
    return ("#!/bin/bash\n"
            "# OpenAver: written by Settings. Safe to delete together with OpenAver.app.\n"
            f"exec /bin/bash {shlex.quote(str(root))}/.openaver-launch.sh\n")


def _result(ok, reason=None, added=False):
    return {"ok": ok, "reason": reason, "added": added}


def state(root, apps_dir=None):
    root, apps = _paths(root, apps_dir)
    if same_site(root, apps):
        return {**_result(True), "supported": False}
    app = apps / "OpenAver.app"
    if app.exists() and not _is_ours(app):
        return {**_result(True), "foreign": True}
    try:
        added = (_is_ours(app) and (app / "Contents/MacOS/applet").is_file()
                 and (apps / ".openaver-launch.sh").read_text() == _script(root))
        return _result(True, added=added)
    except OSError:
        return _result(True)


def _clean_tmp(apps):
    tmp = apps / ".OpenAver.app.oa-tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    (apps / ".openaver-launch.sh.oa-tmp").unlink(missing_ok=True)


def _write_script(root, apps):
    with atomic_write(apps / ".openaver-launch.sh", mode="w", encoding="utf-8") as stream:
        stream.write(_script(root))


def add(root, apps_dir=None):
    root, apps = _paths(root, apps_dir)
    if same_site(root, apps):
        return _result(False, "unsupported")
    app = apps / "OpenAver.app"
    try:
        apps.mkdir(parents=True, exist_ok=True)
        _clean_tmp(apps)
        if app.exists():
            if not _is_ours(app):
                return _result(False, "foreign")
            shutil.rmtree(app)
        shutil.copytree(root / "OpenAver.app", apps / ".OpenAver.app.oa-tmp", symlinks=True)
        os.rename(apps / ".OpenAver.app.oa-tmp", app)
        _write_script(root, apps)
        return _result(True, added=True)
    except OSError:
        logger.exception("Unable to add macOS launcher")
        try:
            _clean_tmp(apps)
        except OSError:
            logger.exception("Unable to clean macOS launcher temporary files")
        return _result(False, "write_failed")


def remove(root, apps_dir=None):
    root, apps = _paths(root, apps_dir)
    if same_site(root, apps):
        return _result(False, "unsupported")
    app = apps / "OpenAver.app"
    try:
        if app.exists():
            if not _is_ours(app):
                return _result(False, "foreign")
            shutil.rmtree(apps / "OpenAver.app")
        (apps / ".openaver-launch.sh").unlink(missing_ok=True)
        _clean_tmp(apps)
        return _result(True)
    except OSError:
        logger.exception("Unable to remove macOS launcher")
        return _result(False, "write_failed")
