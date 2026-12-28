"""TASK-231-T9: install.sh Mac 分支（先備好再換、失敗換回、中斷重跑還原、403/429 訊息）。"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import pty
import select
import shutil
import signal
import stat
import subprocess
import termios
import time
import zipfile
from pathlib import Path
from typing import Callable

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "install.sh"

# 乾淨更新一次的 mv 次數（依 install.sh 附錄 A 與本檔 zip/舊安裝樣板算出）
CLEAN_MV_COUNT = 22

NEW_VER = "0.21.0"
OLD_VER = "0.20.11"


def _write_exec(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path, *, exclude_top: tuple[str, ...] = (".up", "logs", ".update-pending.d")) -> dict[str, tuple]:
    """回傳 root 底下所有項目的清單（涵蓋檔案 sha256、符號連結目標、資料夾含空夾），不跟進連結。"""
    out: dict[str, tuple] = {}

    def _walk(cur: Path) -> None:
        for entry in sorted(os.scandir(cur), key=lambda e: e.name):
            p = Path(entry.path)
            rel = p.relative_to(root).as_posix()
            top = rel.split("/", 1)[0]
            if top in exclude_top:
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("link", os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("dir",)
                _walk(p)
            else:
                out[rel] = ("file", _sha256_bytes(p.read_bytes()))

    if root.exists():
        _walk(root)
    return out


def _old_pending_nonempty(root: Path) -> bool:
    """等同 mac_old_pending：.up/old 或 .up/old/app 底下有除了 old/app 以外的項目。"""
    old = root / ".up" / "old"
    if not old.is_dir() or old.is_symlink():
        return False
    for p in old.iterdir():
        if p.name == "app":
            continue
        return True
    old_app = old / "app"
    if old_app.is_dir() and not old_app.is_symlink():
        for _p in old_app.iterdir():
            return True
    return False


def _make_mac_zip(zip_path: Path) -> tuple[int, str]:
    """建立測試用 macOS arm64 zip，前綴 OpenAver/，create_system=3。"""
    files: dict[str, tuple[bytes, bool]] = {
        "python/bin/python3": (b"#!/bin/sh\necho new-py\n", True),
        "app/core/version.py": (f'__version__ = "{NEW_VER}"\n'.encode(), False),
        "app/windows/standalone.py": (b"# new standalone\n", False),
        "app/web/static.js": (b"// new static\n", False),
        "app/newmod/n.py": (b"# new module only in new\n", False),
        "app/web/sub/x.js": (b"// sub dir only in new\n", False),
        "app/maker_mapping.json": (b'{"v": "new"}\n', False),
        "app/output/placeholder": (b"must-be-ignored\n", False),
        ".openaver-launch.sh": (b"#!/bin/sh\necho new-launch\n", True),
        "OpenAver_Debug.command": (b"#!/bin/sh\necho new-debug\n", True),
        "README.txt": (b"README new\n", False),
        "README_zh.txt": (b"README zh new\n", False),
        "OpenAver.app/Contents/MacOS/applet": (b"#!/bin/sh\necho new-applet\n", True),
        "OpenAver.app/Contents/Resources/Scripts/main.scpt": (b"new-scpt", False),
        "教學檔案/a.mp4": (b"new-sample-a", False),
        "教學檔案/new.mp4": (b"new-sample-new", False),
    }
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, (content, is_exec) in files.items():
            info = zipfile.ZipInfo(f"OpenAver/{rel}")
            info.create_system = 3
            mode = 0o100755 if is_exec else 0o100644
            info.external_attr = mode << 16
            zf.writestr(info, content)
    raw = zip_path.read_bytes()
    return len(raw), _sha256_bytes(raw)


def _write_release_json(path: Path, *, size: int, sha256_hex: str) -> None:
    """release JSON：先放一個 Windows asset（不同 size/digest），再放 macOS-arm64.zip。"""
    payload = {
        "tag_name": f"v{NEW_VER}",
        "assets": [
            {
                "size": size + 12345,
                "digest": "sha256:" + ("0" * 64),
                "browser_download_url": f"https://dl.invalid/OpenAver-v{NEW_VER}-Windows-x64.zip",
            },
            {
                "size": size,
                "digest": f"sha256:{sha256_hex}",
                "browser_download_url": f"https://dl.invalid/OpenAver-v{NEW_VER}-macOS-arm64.zip",
            },
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _build_old_install(root: Path, outside_target: Path) -> None:
    """建立舊安裝樣板（含使用者檔案、符號連結、空夾、含換行檔名、前導 -、點檔）。"""
    def _put(rel: str, data: bytes, *, is_exec: bool = False) -> None:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if is_exec:
            p.chmod(0o755)

    # 舊版程式檔
    _put("python/bin/python3", b"#!/bin/sh\necho old-py\n", is_exec=True)
    _put("python/stale.py", b"# stale file in old python\n")
    (root / "python" / "bin" / "python").symlink_to("python3")

    _put("app/core/version.py", f'__version__ = "{OLD_VER}"\n'.encode())
    _put("app/windows/standalone.py", b"# old standalone\n")
    _put("app/web/static.js", b"// old static\n")
    _put("app/maker_mapping.json", b'{"v": "old"}\n')
    _put(".openaver-launch.sh", b"#!/bin/sh\necho old-launch\n", is_exec=True)
    _put("OpenAver_Debug.command", b"#!/bin/sh\necho old-debug\n", is_exec=True)
    _put("README.txt", b"README old\n")
    _put("README_zh.txt", b"README zh old\n")
    _put("OpenAver.app/Contents/MacOS/applet", b"#!/bin/sh\necho old-applet\n", is_exec=True)
    _put("OpenAver.app/Contents/Resources/Scripts/main.scpt", b"old-scpt")
    _put("OpenAver.command", b"#!/bin/sh\necho legacy-launcher\n", is_exec=True)
    _put("教學檔案/a.mp4", b"user-modified-a")

    # 使用者資料
    _put("app/web/config.json", b'{"user": true}\n')
    _put("app/web/自放 檔.txt", "自放內容\n".encode("utf-8"))
    _put("app/web/-dash", b"dash-file\n")
    _put("app/web/.hidden", b"hidden-file\n")
    _put("app/web/line1\nline2.txt", b"newline-name\n")
    (root / "app" / "web" / "userdir" / "empty").mkdir(parents=True, exist_ok=True)
    ro_dir = root / "app" / "web" / "ro_dir"
    ro_dir.mkdir(parents=True, exist_ok=True)
    (ro_dir / "keep.txt").write_bytes(b"readonly-keep\n")
    ro_dir.chmod(0o555)
    _put("app/output/openaver.db", b"SQLite-user-db\x00\x01")
    (root / "app" / "output" / "link").symlink_to(outside_target)
    _put("app/dmm_content_ids.json", b'{"ids": [1]}\n')
    _put("logs/debug.log", b"old log\n")
    _put("window_state.json", b'{"w": 1200}\n')
    _put("myfile.txt", b"user root file\n")
    _put("教學檔案/mine.txt", b"user sample\n")


APP_CMD = "./python/bin/python3 -c import sys from windows.standalone import main"


def _spawn_detached_sleep() -> int:
    out = subprocess.check_output(
        ["bash", "-c", "sleep 90 </dev/null >/dev/null 2>&1 & echo $!"],
        text=True,
    )
    return int(out.strip())


def _write_fake_procs(path: Path, rows: list[tuple[int, Path, str]]) -> None:
    lines = [f"{pid}\t{root}\t{cmd}\n" for pid, root, cmd in rows]
    path.write_text("".join(lines), encoding="utf-8")


def _kill_fake_procs(path: Path, extra_pids: list[int] | None = None) -> None:
    pids: set[int] = set(extra_pids or [])
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t", 2)
            if parts and parts[0].isdigit():
                pids.add(int(parts[0]))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _proc_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _make_fakebin(fakebin: Path, *, zip_path: Path, release_json: Path, xattr_log: Path, mv_log: Path) -> None:
    fakebin.mkdir(parents=True, exist_ok=True)
    for stale in fakebin.iterdir():
        stale.unlink()

    real_ps = shutil.which("ps")
    assert real_ps is not None

    _write_exec(
        fakebin / "uname",
        "#!/bin/bash\n"
        'if [ "${1:-}" = "-m" ]; then printf "arm64\\n"; else printf "Darwin\\n"; fi\n',
    )
    _write_exec(
        fakebin / "codesign",
        "#!/bin/bash\n"
        'last=""\n'
        'for a in "$@"; do last="$a"; done\n'
        '[ -e "$last/Contents/Resources/Scripts/main.scpt" ]\n',
    )
    _write_exec(
        fakebin / "xattr",
        "#!/bin/bash\n"
        f'printf "%s\\n" "$*" >> "{xattr_log}"\n'
        "exit 0\n",
    )
    _write_exec(
        fakebin / "ps",
        "#!/bin/bash\n"
        'case "$*" in\n'
        "  *command=*)\n"
        '    if [ -n "${FAKE_PROCS:-}" ] && [ -f "$FAKE_PROCS" ]; then\n'
        '      while IFS=$\'\\t\' read -r pid root cmd || [ -n "$pid" ]; do\n'
        '        [ -n "$pid" ] || continue\n'
        '        if kill -0 "$pid" 2>/dev/null; then\n'
        '          printf "%s 1 %s\\n" "$pid" "$cmd"\n'
        "        fi\n"
        '      done < "$FAKE_PROCS"\n'
        "    fi\n"
        "    exit 0\n"
        "    ;;\n"
        "  *)\n"
        f'    exec "{real_ps}" "$@"\n'
        "    ;;\n"
        "esac\n",
    )
    _write_exec(
        fakebin / "lsof",
        "#!/bin/bash\n"
        'plist=""; prev=""\n'
        'for a in "$@"; do\n'
        '  if [ "$prev" = "-p" ]; then plist="$a"; fi\n'
        '  prev="$a"\n'
        "done\n"
        'if [ -n "${FAKE_PROCS:-}" ] && [ -f "$FAKE_PROCS" ] && [ -n "$plist" ]; then\n'
        '  while IFS=$\'\\t\' read -r pid root cmd || [ -n "$pid" ]; do\n'
        '    [ -n "$pid" ] || continue\n'
        '    case ",$plist," in\n'
        '      *,"$pid",*)\n'
        '        printf "p%s\\nftxt\\nn%s/python/bin/python3\\n" "$pid" "$root"\n'
        "        ;;\n"
        "    esac\n"
        '  done < "$FAKE_PROCS"\n'
        "fi\n"
        "exit 0\n",
    )
    _write_exec(
        fakebin / "osascript",
        "#!/bin/bash\n"
        'pid="$(printf "%s" "$*" | sed -n \'s/.*runningApplicationWithProcessIdentifier(\\([0-9][0-9]*\\)).*/\\1/p\')"\n'
        'if [ -n "$pid" ]; then\n'
        '  if [ -n "${FAKE_OSA_LOG:-}" ]; then\n'
        '    printf "%s\\n" "$pid" >> "$FAKE_OSA_LOG"\n'
        "  fi\n"
        '  kill "$pid" 2>/dev/null || true\n'
        "fi\n"
        "exit 0\n",
    )
    _write_exec(
        fakebin / "open",
        "#!/bin/bash\n"
        'target="$1"\n'
        'if [ -n "${FAKE_OPEN_LOG:-}" ]; then\n'
        '  printf "%s\\n" "$target" >> "$FAKE_OPEN_LOG"\n'
        "fi\n"
        "sleep 90 </dev/null >/dev/null 2>&1 &\n"
        "npid=$!\n"
        'root="${target%/OpenAver.app}"\n'
        'if [ -n "${FAKE_PROCS:-}" ]; then\n'
        f'  printf "%s\\t%s\\t%s\\n" "$npid" "$root" "{APP_CMD}" >> "$FAKE_PROCS"\n'
        "fi\n"
        "exit 0\n",
    )
    _write_exec(
        fakebin / "curl",
        "#!/bin/bash\n"
        'if [ -n "${FAKE_CURL_LOG:-}" ]; then\n'
        '  printf "%s\\n" "$*" >> "$FAKE_CURL_LOG"\n'
        "fi\n"
        'out=""; prev=""; url=""\n'
        'for a in "$@"; do\n'
        '  if [ "$prev" = "-o" ]; then out="$a"; fi\n'
        '  prev="$a"\n'
        '  url="$a"\n'
        "done\n"
        'case "$url" in\n'
        "  *api.github.com*)\n"
        '    if [ -n "${FAKE_API_CODE:-}" ]; then\n'
        '      printf "{}\\n%s" "$FAKE_API_CODE"\n'
        "      exit 22\n"
        "    fi\n"
        f'    cat "{release_json}"\n'
        '    printf "\\n200"\n'
        "    exit 0\n"
        "    ;;\n"
        "  *)\n"
        '    if [ "${FAKE_DL:-}" = "fail" ]; then\n'
        '      printf "partial" > "$out"\n'
        "      exit 18\n"
        "    fi\n"
        f'    cp "{zip_path}" "$out"\n'
        "    exit 0\n"
        "    ;;\n"
        "esac\n",
    )
    real_mv = shutil.which("mv")
    assert real_mv is not None
    _write_exec(
        fakebin / "mv",
        "#!/bin/bash\n"
        'args="$*"\n'
        'if [ -n "${MV_COUNT_FILE:-}" ]; then\n'
        '  n=$(( $(cat "$MV_COUNT_FILE" 2>/dev/null || echo 0) + 1 ))\n'
        '  printf "%s" "$n" > "$MV_COUNT_FILE"\n'
        "else\n"
        '  n=0\n'
        "fi\n"
        f'printf "%s\\t%s\\n" "$PPID" "$args" >> "{mv_log}"\n'
        'if [ -n "${MV_KILL_AT:-}" ] && [ "$n" = "$MV_KILL_AT" ]; then\n'
        '  kill -9 "$PPID"\n'
        "  exit 1\n"
        "fi\n"
        'if [ -n "${MV_KILL_MATCH:-}" ]; then\n'
        '  case "$args" in\n'
        '    $MV_KILL_MATCH)\n'
        '      kill -9 "$PPID"\n'
        "      exit 1\n"
        "      ;;\n"
        "  esac\n"
        "fi\n"
        'if [ -n "${MV_FAIL_MATCH:-}" ] && [ -n "${MV_FAIL_FLAG:-}" ] && [ ! -e "$MV_FAIL_FLAG" ]; then\n'
        '  case "$args" in\n'
        '    $MV_FAIL_MATCH)\n'
        '      : > "$MV_FAIL_FLAG"\n'
        "      exit 1\n"
        "      ;;\n"
        "  esac\n"
        "fi\n"
        'if [ -n "${MV_LATE_MATCH:-}" ]; then\n'
        '  case "$args" in\n'
        '    $MV_LATE_MATCH)\n'
        "      printf 'added-before-move' > \"$MV_LATE_FILE\"\n"
        "      ;;\n"
        "  esac\n"
        "fi\n"
        f'"{real_mv}" "$@"\n'
        'rc=$?\n'
        'if [ -n "${MV_KILL_AFTER:-}" ] && [ "$n" = "$MV_KILL_AFTER" ]; then\n'
        '  kill -9 "$PPID"\n'
        "  exit 1\n"
        "fi\n"
        "exit $rc\n",
    )
    real_ln = shutil.which("ln")
    assert real_ln is not None
    _write_exec(
        fakebin / "ln",
        "#!/bin/bash\n"
        'args="$*"\n'
        'if [ -n "${LN_KILL_MATCH:-}" ]; then\n'
        '  case "$args" in\n'
        '    $LN_KILL_MATCH)\n'
        '      kill -9 "$PPID"\n'
        "      exit 1\n"
        "      ;;\n"
        "  esac\n"
        "fi\n"
        f'exec "{real_ln}" "$@"\n',
    )


@pytest.fixture(scope="module")
def mac_artifacts(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("mac-t9-art")
    zip_path = base / f"OpenAver-v{NEW_VER}-macOS-arm64.zip"
    size, digest = _make_mac_zip(zip_path)
    release_json = base / "release.json"
    _write_release_json(release_json, size=size, sha256_hex=digest)
    outside = base / "outside-secret.txt"
    outside.write_text("outside\n", encoding="utf-8")
    template = base / "my lib [x]" / "OpenAver 舊"
    _build_old_install(template, outside)
    yield {
        "zip": zip_path,
        "release_json": release_json,
        "template": template,
        "outside": outside,
    }
    ro_dir = template / "app" / "web" / "ro_dir"
    if ro_dir.exists():
        ro_dir.chmod(0o755)


@pytest.fixture(autouse=True)
def _restore_ro_dirs(tmp_path: Path):
    yield
    for p in tmp_path.rglob("ro_dir"):
        if p.is_dir() and not p.is_symlink():
            try:
                p.chmod(0o755)
            except OSError:
                pass


def _make_env(base: Path, home: Path, art: dict[str, Path], extra: dict[str, str] | None = None) -> tuple[dict[str, str], Path, Path]:
    fakebin = base / "fakebin"
    xattr_log = base / "xattr.log"
    mv_log = base / "mv.log"
    xattr_log.unlink(missing_ok=True)
    mv_log.unlink(missing_ok=True)
    _make_fakebin(fakebin, zip_path=art["zip"], release_json=art["release_json"], xattr_log=xattr_log, mv_log=mv_log)
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["PATH"] = f"{fakebin}{os.pathsep}{env.get('PATH', '')}"
    env["OPENAVER_INSTALL_LANG"] = "zh-TW"
    env["LC_ALL"] = "C.UTF-8"
    for k in (
        "OPENAVER_UPDATE_TARGET",
        "OPENAVER_TARBALL",
        "FAKE_API_CODE",
        "FAKE_DL",
        "FAKE_PROCS",
        "FAKE_OSA_LOG",
        "FAKE_OPEN_LOG",
        "FAKE_CURL_LOG",
        "MV_LATE_MATCH",
        "MV_LATE_FILE",
        "LN_KILL_MATCH",
        "MV_COUNT_FILE",
        "MV_KILL_AT",
        "MV_KILL_AFTER",
        "MV_KILL_MATCH",
        "MV_FAIL_MATCH",
        "MV_FAIL_FLAG",
    ):
        env.pop(k, None)
    if extra:
        env.update(extra)
    return env, xattr_log, mv_log


def _run_mac(
    base: Path,
    home: Path,
    art: dict[str, Path],
    extra: dict[str, str] | None = None,
    *,
    timeout: float = 60,
) -> tuple[subprocess.Popen[str], str, str, Path, Path]:
    home.mkdir(parents=True, exist_ok=True)
    env, xattr_log, mv_log = _make_env(base, home, art, extra)
    proc = subprocess.Popen(
        ["bash", "-s"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
        start_new_session=True,
    )
    stdout, stderr = proc.communicate(INSTALL_SH.read_text(encoding="utf-8"), timeout=timeout)
    return proc, stdout, stderr, xattr_log, mv_log


def _run_mac_pty(
    base: Path,
    home: Path,
    art: dict[str, Path],
    extra: dict[str, str] | None = None,
    *,
    answers: tuple[tuple[str, bytes | Callable[[], bytes]], ...] | list[tuple[str, bytes | Callable[[], bytes]]] = (),
    timeout: float = 60,
) -> tuple[int, str]:
    """以 pty 當控制終端機執行 install.sh，依序等待提示並送出對應答案。"""
    home.mkdir(parents=True, exist_ok=True)
    env, _xattr_log, _mv_log = _make_env(base, home, art, extra)
    master, slave = pty.openpty()

    def _preexec() -> None:
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

    proc = subprocess.Popen(
        ["bash", "-s"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        preexec_fn=_preexec,
        pass_fds=(slave,),
    )
    os.close(slave)
    try:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(INSTALL_SH.read_text(encoding="utf-8").encode("utf-8"))
        proc.stdin.close()

        stdout_fd = proc.stdout.fileno()
        encoded_answers = [(want.encode("utf-8"), send) for want, send in answers]
        ans_idx = 0
        search_pos = 0
        out_buf = bytearray()
        read_stdout = True
        read_master = True
        deadline = time.monotonic() + timeout

        while read_stdout:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                proc.kill()
                proc.wait()
                waiting = answers[ans_idx][0] if ans_idx < len(answers) else "<EOF>"
                pytest.fail(
                    f"_run_mac_pty timed out after {timeout}s; waiting for "
                    f"{waiting!r} (idx={ans_idx}); output so far:\n"
                    f"{out_buf.decode('utf-8', errors='replace')}"
                )
            fds = [stdout_fd]
            if read_master:
                fds.append(master)
            ready, _, _ = select.select(fds, [], [], min(remaining, 0.2))
            if stdout_fd in ready:
                chunk = os.read(stdout_fd, 4096)
                if not chunk:
                    read_stdout = False
                else:
                    out_buf.extend(chunk)
                    if ans_idx < len(encoded_answers):
                        want_bytes, send_spec = encoded_answers[ans_idx]
                        found = out_buf.find(want_bytes, search_pos)
                        if found >= 0:
                            send_bytes = send_spec() if callable(send_spec) else send_spec
                            os.write(master, send_bytes)
                            search_pos = found + len(want_bytes)
                            ans_idx += 1
            if read_master and master in ready:
                try:
                    data = os.read(master, 4096)
                    if not data:
                        read_master = False
                except OSError:
                    read_master = False

        remaining = max(0.0, deadline - time.monotonic())
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            pytest.fail(
                f"_run_mac_pty wait timed out after {timeout}s; output so far:\n"
                f"{out_buf.decode('utf-8', errors='replace')}"
            )
    finally:
        os.close(master)
    return proc.returncode, out_buf.decode("utf-8", errors="replace")


def _combined(proc: subprocess.CompletedProcess[str]) -> str:
    return (proc.stdout or "") + (proc.stderr or "")


def _pointer_dir(home: Path) -> Path:
    return home / "OpenAver" / ".update-pending.d"


def _pointer_file(home: Path, target: Path) -> Path:
    real = os.path.realpath(target)
    return _pointer_dir(home) / _sha256_bytes(real.encode("utf-8"))


def test_mac_update_keeps_user_data(tmp_path: Path, mac_artifacts: dict[str, Path]) -> None:
    home = tmp_path / "home"
    other = home / "OpenAver"
    target = tmp_path / "my lib [x]" / "OpenAver 舊"
    shutil.copytree(mac_artifacts["template"], other, symlinks=True)
    shutil.copytree(mac_artifacts["template"], target, symlinks=True)

    other_before = _tree(other)
    target_before = _tree(target)
    output_before = _tree(target / "app" / "output")
    db_inode_before = os.stat(target / "app" / "output" / "openaver.db").st_ino
    old_app_before = _tree(target / "OpenAver.app")

    # ① app/web/link 符號連結 → 拒絕更新、不動樹、無 .up
    bad_link = target / "app" / "web" / "link"
    bad_link.symlink_to(mac_artifacts["outside"])
    bad_tree_1 = _tree(target)
    proc, out, err, _xl, _ml = _run_mac(tmp_path / "r1", home, mac_artifacts, {"OPENAVER_UPDATE_TARGET": str(target)})
    out = out + err
    assert proc.returncode != 0, out
    assert "符號連結" in out and str(bad_link) in out, out
    assert _tree(target) == bad_tree_1
    assert not (target / ".up").exists()
    bad_link.unlink()

    # ② app/web/sub 是檔案（包內是資料夾）→ 換位中帶過失敗、已回到更新前、無 .up 與指標目錄
    bad_sub = target / "app" / "web" / "sub"
    bad_sub.write_text("file blocking dir\n", encoding="utf-8")
    bad_tree_2 = _tree(target)
    proc, out, err, _xl, _ml = _run_mac(tmp_path / "r2", home, mac_artifacts, {"OPENAVER_UPDATE_TARGET": str(target)})
    out = out + err
    assert proc.returncode != 0, out
    assert "已回到更新前的狀態" in out and str(bad_sub) in out, out
    assert _tree(target) == bad_tree_2
    assert not (target / ".up").exists()
    assert not _pointer_dir(home).exists()
    bad_sub.unlink()

    # ③ 正常更新
    ro_file = target / "app" / "web" / "唯讀.txt"
    ro_file.write_bytes(b"readonly-file\n")
    ro_file.chmod(0o444)
    late_file = target / "app" / "web" / "搬走前放的.txt"
    proc, out, err, xattr_log, _ml = _run_mac(
        tmp_path / "r3",
        home,
        mac_artifacts,
        {
            "OPENAVER_UPDATE_TARGET": str(target),
            "MV_LATE_MATCH": "*/app/web */.up/old/app/web",
            "MV_LATE_FILE": str(late_file),
        },
    )
    out = out + err
    assert proc.returncode == 0, out
    assert late_file.read_bytes() == b"added-before-move"
    assert ro_file.read_bytes() == b"readonly-file\n"
    assert stat.S_IMODE(ro_file.stat().st_mode) == 0o444
    target_after = _tree(target)

    # 使用者檔案雜湊不變、空夾在
    for rel in (
        "app/web/config.json",
        "app/web/自放 檔.txt",
        "app/web/-dash",
        "app/web/.hidden",
        "app/web/line1\nline2.txt",
        "app/web/userdir/empty",
        "app/web/ro_dir/keep.txt",
        "app/dmm_content_ids.json",
        "window_state.json",
        "myfile.txt",
    ):
        assert target_after.get(rel) == target_before[rel], f"changed/missing: {rel}"

    # app/output 完全相同（沒有 placeholder，link 還在），openaver.db inode 不變
    assert _tree(target / "app" / "output") == output_before
    assert not (target / "app" / "output" / "placeholder").exists()
    assert (target / "app" / "output" / "link").is_symlink()
    assert os.stat(target / "app" / "output" / "openaver.db").st_ino == db_inode_before

    # python/ 等於包內（stale.py 沒了）
    assert not (target / "python" / "stale.py").exists()
    assert (target / "python" / "bin" / "python3").read_bytes() == b"#!/bin/sh\necho new-py\n"

    # 版本與 README 是新的；app/newmod、app/web/sub/x.js 存在
    assert f'__version__ = "{NEW_VER}"' in (target / "app" / "core" / "version.py").read_text(encoding="utf-8")
    assert (target / "README.txt").read_bytes() == b"README new\n"
    assert (target / "README_zh.txt").read_bytes() == b"README zh new\n"
    assert (target / "app" / "newmod" / "n.py").is_file()
    assert (target / "app" / "web" / "sub" / "x.js").is_file()

    # OpenAver.app 保留舊內容；OpenAver.command 沒了
    assert _tree(target / "OpenAver.app") == old_app_before
    assert not (target / "OpenAver.command").exists()

    # 教學檔案：舊檔沒被蓋、mine.txt 在、new.mp4 補上
    assert (target / "教學檔案" / "a.mp4").read_bytes() == b"user-modified-a"
    assert (target / "教學檔案" / "mine.txt").read_bytes() == b"user sample\n"
    assert (target / "教學檔案" / "new.mp4").read_bytes() == b"new-sample-new"

    # 沒有 .up、沒有指標檔
    assert not (target / ".up").exists()
    assert not _pointer_dir(home).exists()

    # xattr 收到的路徑都在 /.up/new
    xattr_lines = xattr_log.read_text(encoding="utf-8").splitlines()
    assert xattr_lines, "xattr was never called"
    for line in xattr_lines:
        assert "/.up/new" in line, f"xattr touched outside /.up/new: {line}"

    # 另一份 HOME/OpenAver 完全相同
    assert _tree(other) == other_before


@pytest.mark.parametrize(
    "fail_match",
    [
        "*/.up/old/app/web",
        "*/.up/new/python *",
        "*/.up/trash",
    ],
    ids=["phase1_mid", "phase2_last", "commit"],
)
def test_mac_failed_swap_restores_old(tmp_path: Path, mac_artifacts: dict[str, Path], fail_match: str) -> None:
    home = tmp_path / "home"
    target = tmp_path / "my lib [x]" / "OpenAver 舊"
    shutil.copytree(mac_artifacts["template"], target, symlinks=True)
    before = _tree(target)
    flag = tmp_path / "fail.flag"

    proc, out, err, _xl, _ml = _run_mac(
        tmp_path / "run",
        home,
        mac_artifacts,
        {
            "OPENAVER_UPDATE_TARGET": str(target),
            "MV_FAIL_MATCH": fail_match,
            "MV_FAIL_FLAG": str(flag),
        },
    )
    out = out + err
    assert proc.returncode != 0, out
    assert flag.exists(), f"MV_FAIL_MATCH did not trigger: {fail_match}"
    assert "回到更新前" in out, out
    assert _tree(target) == before
    assert not (target / "app" / "newmod").exists()
    assert not (target / "教學檔案" / "new.mp4").exists()
    assert not (target / ".up").exists()
    assert not _pointer_dir(home).exists()


def _check_not_mixed(root: Path) -> str:
    """驗證不混版：python/bin/python3 若存在，與核心檔必須全是舊或全是新。"""
    py = root / "python" / "bin" / "python3"
    if not py.exists():
        return "missing_python"
    pairs = {
        "python/bin/python3": (b"#!/bin/sh\necho old-py\n", b"#!/bin/sh\necho new-py\n"),
        "app/core/version.py": (f'__version__ = "{OLD_VER}"\n'.encode(), f'__version__ = "{NEW_VER}"\n'.encode()),
        "app/web/static.js": (b"// old static\n", b"// new static\n"),
        ".openaver-launch.sh": (b"#!/bin/sh\necho old-launch\n", b"#!/bin/sh\necho new-launch\n"),
        "README.txt": (b"README old\n", b"README new\n"),
    }
    states = set()
    for rel, (old_b, new_b) in pairs.items():
        cur = (root / rel).read_bytes()
        if cur == old_b:
            states.add("old")
        elif cur == new_b:
            states.add("new")
        else:
            raise AssertionError(f"unexpected content for {rel}: {cur!r}")
    assert len(states) == 1, f"mixed version detected: {states}"
    return next(iter(states))


def _assert_old_with_new_extras(before: dict[str, tuple], after: dict[str, tuple], new_only_prefixes: tuple[str, ...]) -> None:
    for k, v in before.items():
        assert after.get(k) == v, f"missing or changed from old tree: {k}"
    extras = sorted(set(after) - set(before))
    for k in extras:
        assert any(k == p or k.startswith(p + "/") for p in new_only_prefixes), f"unexpected extra: {k}"


@pytest.mark.parametrize("mode", ["env", "pointer", "kept"])
def test_mac_rerun_after_kill_restores(tmp_path: Path, mac_artifacts: dict[str, Path], mode: str) -> None:
    if mode == "kept":
        for rname in ("r1", "r2"):
            base = tmp_path / f"kept_{rname}"
            home = base / "home"
            target = base / "my lib [x]" / "OpenAver 舊"
            shutil.copytree(mac_artifacts["template"], target, symlinks=True)

            # 1. 全部換完、收尾前被 kill -9
            proc, out, err, _xl, _ml = _run_mac(
                base / "k1",
                home,
                mac_artifacts,
                {
                    "OPENAVER_UPDATE_TARGET": str(target),
                    "MV_KILL_MATCH": "*/.up/old */.up/trash",
                },
            )
            assert proc.returncode == -9, f"{rname}: expected -9, got {proc.returncode}\n{out + err}"
            assert f'__version__ = "{NEW_VER}"' in (target / "app" / "core" / "version.py").read_text(encoding="utf-8")

            # 2. 模擬使用者在中斷後新增與修改檔案
            added_file = target / "app" / "web" / "新放 影片.mp4"
            edited_file = target / "app" / "web" / "自放 檔.txt"
            orig_bytes = edited_file.read_bytes()
            added_file.write_bytes(b"added-after-kill")
            tmp_edit = edited_file.with_name(".edit.tmp")
            tmp_edit.write_bytes(b"edited-after-kill")
            os.replace(tmp_edit, edited_file)
            dash_file = target / "app" / "web" / "-dash"
            dash_file.write_bytes(b"inplace-after-kill")

            kept1 = target / ".up" / "kept1"
            kept1_real = os.path.realpath(kept1)

            if rname == "r1":
                # 3. 第一輪：重跑但下載失敗 → 應還原舊版、現位資料夾搬進 kept1
                proc, out, err, _xl, _ml = _run_mac(
                    base / "fail_rerun",
                    home,
                    mac_artifacts,
                    {"OPENAVER_UPDATE_TARGET": str(target), "FAKE_DL": "fail"},
                )
                out = out + err
                assert proc.returncode != 0, out
                assert edited_file.read_bytes() == orig_bytes
                assert not added_file.exists()
                assert (kept1 / "app" / "web" / "新放 影片.mp4").read_bytes() == b"added-after-kill"
                assert (kept1 / "app" / "web" / "自放 檔.txt").read_bytes() == b"edited-after-kill"
                # 帶過用硬連結，原地改寫兩邊同一個檔，內容不遺失
                assert dash_file.read_bytes() == b"inplace-after-kill"
                assert (kept1 / "app" / "web" / "-dash").read_bytes() == b"inplace-after-kill"
                assert kept1_real in out, out
                kept_dirs = [
                    p for p in sorted((target / ".up").glob("kept*"))
                    if p.is_dir() and any(True for _ in p.iterdir())
                ]
                assert kept_dirs, out
                for kd in kept_dirs:
                    assert os.path.realpath(kd) in out, out
                assert not (target / ".up" / "back").exists()

                # 再正常重跑 → 新版、kept1 還在
                proc, out, err, _xl, _ml = _run_mac(
                    base / "ok_rerun",
                    home,
                    mac_artifacts,
                    {"OPENAVER_UPDATE_TARGET": str(target)},
                )
                out = out + err
                assert proc.returncode == 0, out
                assert f'__version__ = "{NEW_VER}"' in (target / "app" / "core" / "version.py").read_text(encoding="utf-8")
                assert (kept1 / "app" / "web" / "新放 影片.mp4").read_bytes() == b"added-after-kill"
                assert (kept1 / "app" / "web" / "自放 檔.txt").read_bytes() == b"edited-after-kill"
            else:
                # 4. 第二輪：還原途中被殺 → kept1 已收進兩個檔
                proc, out, err, _xl, _ml = _run_mac(
                    base / "kill_restore",
                    home,
                    mac_artifacts,
                    {
                        "OPENAVER_UPDATE_TARGET": str(target),
                        "MV_KILL_MATCH": "*/.up/old/app/web */app/web",
                    },
                )
                assert proc.returncode == -9, f"{rname}: expected -9, got {proc.returncode}\n{out + err}"
                assert (kept1 / "app" / "web" / "新放 影片.mp4").read_bytes() == b"added-after-kill"
                assert (kept1 / "app" / "web" / "自放 檔.txt").read_bytes() == b"edited-after-kill"

                # 使用者又往現位放檔（此時 app/web 還在 .up/old）
                late = target / "app" / "web" / "第二次放的.txt"
                late.parent.mkdir(parents=True, exist_ok=True)
                late.write_bytes(b"added-again")

                # 再正常重跑 → 新版、kept1 與 kept2 內容都還在、輸出含兩個完整路徑
                proc, out, err, _xl, _ml = _run_mac(
                    base / "ok_rerun",
                    home,
                    mac_artifacts,
                    {"OPENAVER_UPDATE_TARGET": str(target)},
                )
                out = out + err
                assert proc.returncode == 0, out
                assert f'__version__ = "{NEW_VER}"' in (target / "app" / "core" / "version.py").read_text(encoding="utf-8")
                assert (kept1 / "app" / "web" / "新放 影片.mp4").read_bytes() == b"added-after-kill"
                assert (kept1 / "app" / "web" / "自放 檔.txt").read_bytes() == b"edited-after-kill"
                # 帶過用硬連結，原地改寫兩邊同一個檔，內容不遺失
                assert dash_file.read_bytes() == b"inplace-after-kill"
                assert (kept1 / "app" / "web" / "-dash").read_bytes() == b"inplace-after-kill"
                kept2 = target / ".up" / "kept2"
                assert (kept2 / "app" / "web" / "第二次放的.txt").read_bytes() == b"added-again"
                assert not late.exists()
                assert kept1_real in out, out
                assert os.path.realpath(kept2) in out, out
                kept_dirs = [
                    p for p in sorted((target / ".up").glob("kept*"))
                    if p.is_dir() and any(True for _ in p.iterdir())
                ]
                assert kept_dirs, out
                for kd in kept_dirs:
                    assert os.path.realpath(kd) in out, out
        return

    if mode == "pointer":
        home = tmp_path / "home"
        inst_a = home / "OpenAver"
        inst_b = tmp_path / "my lib [x]" / "OpenAver 舊"
        shutil.copytree(mac_artifacts["template"], inst_a, symlinks=True)
        shutil.copytree(mac_artifacts["template"], inst_b, symlinks=True)
        before_a = _tree(inst_a)
        before_b = _tree(inst_b)

        # 中斷 B
        proc, out, err, _xl, _ml = _run_mac(
            tmp_path / "kill_b",
            home,
            mac_artifacts,
            {
                "OPENAVER_UPDATE_TARGET": str(inst_b),
                "MV_KILL_MATCH": "*/.up/new/app/web *",
            },
        )
        assert proc.returncode == -9, out + err
        assert _pointer_dir(home).is_dir() and list(_pointer_dir(home).iterdir())

        # 更新 A（帶 target）成功
        proc, out, err, _xl, _ml = _run_mac(
            tmp_path / "upd_a",
            home,
            mac_artifacts,
            {"OPENAVER_UPDATE_TARGET": str(inst_a)},
        )
        assert proc.returncode == 0, out + err
        after_a = _tree(inst_a)
        assert after_a != before_a
        # B 的指標檔還在
        assert _pointer_dir(home).is_dir() and list(_pointer_dir(home).iterdir())

        # 不帶 target、清單直接按 Enter → 應印「現在可能打不開」且不印「沒有被改動」，B 與指標檔不動
        b_before_n = _tree(inst_b)
        rc_n, out_n = _run_mac_pty(tmp_path / "pick_b_no", home, mac_artifacts, answers=[("請輸入編號", b"\n")])
        assert rc_n == 0, out_n
        assert "現在可能打不開" in out_n, out_n
        assert "沒有被改動" not in out_n, out_n
        assert _tree(inst_b) == b_before_n
        assert _old_pending_nonempty(inst_b)
        assert _pointer_dir(home).is_dir() and list(_pointer_dir(home).iterdir())

        # 不帶 target、清單選 [2]（B）→ 應該撿起 B 裝好
        rc, out = _run_mac_pty(tmp_path / "pick_b", home, mac_artifacts, answers=[("請輸入編號", b"2\n")])
        assert rc == 0, out
        assert f'__version__ = "{NEW_VER}"' in (inst_b / "app" / "core" / "version.py").read_text(encoding="utf-8")
        assert _tree(inst_b)["app/web/config.json"] == before_b["app/web/config.json"]
        assert _tree(inst_b)["app/output/openaver.db"] == before_b["app/output/openaver.db"]
        assert _tree(inst_a) == after_a
        assert not _pointer_dir(home).exists()
        return

    # mode == "env": 乾淨跑一次取得 mv 次數與 after_tree
    home_c = tmp_path / "clean_home"
    target_c = tmp_path / "clean" / "my lib [x]" / "OpenAver 舊"
    shutil.copytree(mac_artifacts["template"], target_c, symlinks=True)
    before_tree = _tree(target_c)
    count_c = tmp_path / "clean.count"
    proc, out, err, _xl, mv_log_c = _run_mac(
        tmp_path / "clean_run",
        home_c,
        mac_artifacts,
        {"OPENAVER_UPDATE_TARGET": str(target_c), "MV_COUNT_FILE": str(count_c)},
    )
    assert proc.returncode == 0, out + err
    mv_lines = mv_log_c.read_text(encoding="utf-8").splitlines()
    assert len(mv_lines) == CLEAN_MV_COUNT, f"expected {CLEAN_MV_COUNT} mvs, got {len(mv_lines)}: {mv_lines}"
    assert {ln.split("\t", 1)[0] for ln in mv_lines} == {str(proc.pid)}, mv_lines
    after_tree = _tree(target_c)

    new_only_prefixes = ("app/newmod", "app/web/sub", "教學檔案/new.mp4")
    rounds_with_old = 0
    cases: list[tuple[str, dict[str, str]]] = [
        (f"at_{n}", {"MV_KILL_AT": str(n)}) for n in range(1, CLEAN_MV_COUNT + 1)
    ] + [
        (f"after_{CLEAN_MV_COUNT}", {"MV_KILL_AFTER": str(CLEAN_MV_COUNT)}),
        ("carry", {"LN_KILL_MATCH": "*/.up/old/app/web/*"}),
    ]

    for tag, kill_env in cases:
        base = tmp_path / tag
        home = base / "home"
        target = base / "my lib [x]" / "OpenAver 舊"
        shutil.copytree(mac_artifacts["template"], target, symlinks=True)
        cnt = base / "mv.count"

        proc, out, err, _xl, _ml = _run_mac(
            base / "k",
            home,
            mac_artifacts,
            {"OPENAVER_UPDATE_TARGET": str(target), "MV_COUNT_FILE": str(cnt), **kill_env},
        )
        assert proc.returncode == -9, f"{tag}: expected -9, got {proc.returncode}\n{out + err}"
        _check_not_mixed(target)
        had_old = _old_pending_nonempty(target)
        if had_old:
            rounds_with_old += 1

        # 帶 FAKE_DL=fail 重跑（應先還原舊版再失敗）
        proc, _out, _err, _xl, _ml = _run_mac(
            base / "fail_rerun",
            home,
            mac_artifacts,
            {"OPENAVER_UPDATE_TARGET": str(target), "FAKE_DL": "fail"},
        )
        assert proc.returncode != 0, f"{tag}: expected fail rerun rc!=0"
        mid_tree = _tree(target)
        if had_old:
            _assert_old_with_new_extras(before_tree, mid_tree, new_only_prefixes)
        elif mid_tree != after_tree:
            if tag == f"after_{CLEAN_MV_COUNT}":
                # 換位完成（old 已改名為 trash）後、刪 OpenAver.command 前被殺
                allowed = dict(after_tree)
                if "OpenAver.command" in before_tree:
                    allowed["OpenAver.command"] = before_tree["OpenAver.command"]
                assert mid_tree == allowed, f"{tag}: unexpected mid tree"
            else:
                _assert_old_with_new_extras(before_tree, mid_tree, new_only_prefixes)

        # 正常重跑 → 等於更新後，無 .up 與指標檔
        proc, out, err, _xl, _ml = _run_mac(
            base / "ok_rerun",
            home,
            mac_artifacts,
            {"OPENAVER_UPDATE_TARGET": str(target)},
        )
        assert proc.returncode == 0, f"{tag}: {out + err}"
        assert _tree(target) == after_tree, f"{tag}: final tree mismatch"
        up_left = [p.name for p in (target / ".up").iterdir()] if (target / ".up").exists() else []
        assert all(name.startswith("kept") for name in up_left), f"{tag}: .up leftover: {up_left}"
        assert not _pointer_file(home, target).exists(), f"{tag}: pointer leftover"

    assert rounds_with_old > 0, "no kill round observed non-empty .up/old"


def test_mac_logs_only_default_is_fresh(tmp_path: Path, mac_artifacts: dict[str, Path]) -> None:
    home = tmp_path / "home"
    target = home / "OpenAver"
    (target / "logs").mkdir(parents=True)
    log_file = target / "logs" / "debug.log"
    log_file.write_text("existing log line\n", encoding="utf-8")

    proc, out, err, _xl, _ml = _run_mac(tmp_path / "run", home, mac_artifacts)
    out = out + err
    assert proc.returncode == 0, out
    assert "已偵測到" not in out, out
    assert f'__version__ = "{NEW_VER}"' in (target / "app" / "core" / "version.py").read_text(encoding="utf-8")
    assert log_file.read_text(encoding="utf-8") == "existing log line\n"
    assert not (target / ".up").exists()
    assert not _pointer_dir(home).exists()


@pytest.mark.parametrize("code", ["403", "429"])
def test_mac_rate_limit_message(tmp_path: Path, mac_artifacts: dict[str, Path], code: str) -> None:
    home = tmp_path / "home"
    proc, out, err, _xl, _ml = _run_mac(
        tmp_path / "run",
        home,
        mac_artifacts,
        {"FAKE_API_CODE": code},
    )
    out = out + err
    assert proc.returncode != 0, out
    assert "暫時限制" in out, out
    assert "檢查網路" not in out, out
    assert list(home.rglob("*")) == [], f"HOME should be empty: {list(home.rglob('*'))}"


def test_mac_only_the_chosen_copy_is_updated(tmp_path: Path, mac_artifacts: dict[str, Path]) -> None:
    home = tmp_path / "home"
    inst_a = home / "OpenAver"
    inst_b = tmp_path / "my lib [x]" / "OpenAver 舊"
    shutil.copytree(mac_artifacts["template"], inst_a, symlinks=True)
    shutil.copytree(mac_artifacts["template"], inst_b, symlinks=True)

    other_root = tmp_path / "other"
    (other_root / "python" / "bin").mkdir(parents=True, exist_ok=True)
    locked_root = tmp_path / "locked"
    (locked_root / "python" / "bin").mkdir(parents=True, exist_ok=True)

    procs_file = tmp_path / "procs.tsv"
    osa_log = tmp_path / "osa.log"
    open_log = tmp_path / "open.log"
    curl_log = tmp_path / "curl.log"

    spawned: list[int] = []
    try:
        pid_b = _spawn_detached_sleep()
        spawned.append(pid_b)
        pid_other = _spawn_detached_sleep()
        spawned.append(pid_other)
        pid_locked = _spawn_detached_sleep()
        spawned.append(pid_locked)

        base_extra = {
            "FAKE_PROCS": str(procs_file),
            "FAKE_OSA_LOG": str(osa_log),
            "FAKE_OPEN_LOG": str(open_log),
            "FAKE_CURL_LOG": str(curl_log),
        }

        # 0. 有查不出根的 App 行程 → 停下，不動 A/B，不連網，所有行程都活著
        a_before = _tree(inst_a)
        b_before = _tree(inst_b)
        _write_fake_procs(
            procs_file,
            [
                (pid_b, inst_b, APP_CMD),
                (pid_other, other_root, "python3 server.py"),
                (pid_locked, locked_root, APP_CMD),
            ],
        )
        rc0, out0 = _run_mac_pty(tmp_path / "r0", home, mac_artifacts, base_extra, answers=())
        assert rc0 != 0, out0
        assert "查不出它是不是這一份" in out0, out0
        assert str(locked_root) in out0, out0
        assert "請輸入編號" not in out0, out0
        assert _tree(inst_a) == a_before
        assert _tree(inst_b) == b_before
        assert not (inst_a / ".up").exists()
        assert not (inst_b / ".up").exists()
        assert not curl_log.exists() or curl_log.read_text(encoding="utf-8") == ""
        assert _proc_alive(pid_b) and _proc_alive(pid_other) and _proc_alive(pid_locked)

        # 移除 locked 行程，接第 1 步
        os.kill(pid_locked, signal.SIGKILL)
        _write_fake_procs(
            procs_file,
            [
                (pid_b, inst_b, APP_CMD),
                (pid_other, other_root, "python3 server.py"),
            ],
        )

        # 1. 選 [2]（A）；執行中的 B 排 [1]
        rc1, out1 = _run_mac_pty(
            tmp_path / "r1",
            home,
            mac_artifacts,
            base_extra,
            answers=[("請輸入編號", b"2\n")],
        )
        assert rc1 == 0, out1
        assert f'__version__ = "{NEW_VER}"' in (inst_a / "app" / "core" / "version.py").read_text(encoding="utf-8")
        assert _tree(inst_b) == b_before
        assert not osa_log.exists() or osa_log.read_text(encoding="utf-8") == ""
        assert _proc_alive(pid_b) and _proc_alive(pid_other)
        lines1 = out1.splitlines()
        b_lines = [ln for ln in lines1 if str(inst_b) in ln or os.path.realpath(inst_b) in ln]
        a_lines = [ln for ln in lines1 if "[2]" in ln and (str(inst_a) in ln or os.path.realpath(inst_a) in ln)]
        assert b_lines and any("執行中" in ln for ln in b_lines), out1
        assert a_lines and all("執行中" not in ln for ln in a_lines), out1
        after_a = _tree(inst_a)

        # 2. 選 [1]（執行中的舊版 B），解壓後才問「繼續嗎」→ 答 y
        rc2, out2 = _run_mac_pty(
            tmp_path / "r2",
            home,
            mac_artifacts,
            base_extra,
            answers=[("請輸入編號", b"1\n"), ("繼續嗎", b"y\n")],
        )
        assert rc2 == 0, out2
        assert f'__version__ = "{NEW_VER}"' in (inst_b / "app" / "core" / "version.py").read_text(encoding="utf-8")
        assert _tree(inst_a) == after_a
        assert osa_log.read_text(encoding="utf-8").splitlines() == [str(pid_b)]
        assert _proc_alive(pid_other)
        assert open_log.read_text(encoding="utf-8").splitlines() == [f"{os.path.realpath(inst_b)}/OpenAver.app"]
        assert "已經直接更新好" in out2, out2
        assert out2.index("下載") < out2.index("繼續嗎"), out2

        # 3. 提問「要強制關閉嗎」停著時新開的 App，不得被第一次回答 y 殺掉
        inst_c = tmp_path / "my lib [c]" / "OpenAver C"
        shutil.copytree(mac_artifacts["template"], inst_c, symlinks=True)
        child_pid = _spawn_detached_sleep()
        spawned.append(child_pid)
        _write_fake_procs(procs_file, [(child_pid, inst_c, "./python/bin/python3 child.py")])
        new_app_pids: list[int] = []
        second_seen_alive: list[bool] = []

        def first() -> bytes:
            pid = _spawn_detached_sleep()
            spawned.append(pid)
            new_app_pids.append(pid)
            _write_fake_procs(
                procs_file,
                [
                    (child_pid, inst_c, "./python/bin/python3 child.py"),
                    (pid, inst_c, APP_CMD),
                ],
            )
            return b"y\n"

        def second() -> bytes:
            second_seen_alive.append(bool(new_app_pids) and _proc_alive(new_app_pids[0]))
            return b"y\n"

        extra_c = dict(base_extra)
        extra_c["OPENAVER_UPDATE_TARGET"] = str(inst_c)
        rc3, out3 = _run_mac_pty(
            tmp_path / "r3",
            home,
            mac_artifacts,
            extra_c,
            answers=[("要強制關閉嗎", first), ("要強制關閉嗎", second)],
            timeout=90,
        )
        assert rc3 == 0, out3
        assert not _proc_alive(child_pid), out3
        assert second_seen_alive == [True], out3
        assert f'__version__ = "{NEW_VER}"' in (inst_c / "app" / "core" / "version.py").read_text(encoding="utf-8")
    finally:
        _kill_fake_procs(procs_file, spawned)


def test_mac_no_terminal_changes_nothing(tmp_path: Path, mac_artifacts: dict[str, Path]) -> None:
    home = tmp_path / "home"
    target = home / "OpenAver"
    shutil.copytree(mac_artifacts["template"], target, symlinks=True)
    before = _tree(target)
    curl_log = tmp_path / "curl.log"

    proc, out, err, _xl, _ml = _run_mac(
        tmp_path / "run",
        home,
        mac_artifacts,
        {"FAKE_CURL_LOG": str(curl_log)},
    )
    out = out + err
    assert proc.returncode != 0, out
    assert "沒辦法回答問題" in out, out
    assert _tree(target) == before
    assert not (target / ".up").exists()
    assert not curl_log.exists() or curl_log.read_text(encoding="utf-8") == ""

    # 下載項目權限被關：可 stat、可建 .up，但讀不了既有檔或列不了既有資料夾
    dl_target = tmp_path / "Downloads" / "OpenAver"
    shutil.copytree(mac_artifacts["template"], dl_target, symlinks=True)
    dl_before = _tree(dl_target)
    for idx, (rel, mode) in enumerate(
        [("app/windows/standalone.py", 0o000), ("app/core", 0o111)]
    ):
        victim = dl_target / rel
        orig_mode = stat.S_IMODE(victim.stat().st_mode)
        case_curl_log = tmp_path / f"curl-dl-{idx}.log"
        victim.chmod(mode)
        try:
            proc, out, err, _xl, _ml = _run_mac(
                tmp_path / f"run-dl-{idx}",
                home,
                mac_artifacts,
                {
                    "OPENAVER_UPDATE_TARGET": str(dl_target),
                    "FAKE_CURL_LOG": str(case_curl_log),
                },
            )
            out = out + err
        finally:
            victim.chmod(orig_mode)
        assert proc.returncode != 0, out
        assert "準備新版時發生錯誤" in out, out
        assert os.path.realpath(victim) in out, out
        assert "檔案與檔案夾" in out, out
        assert not case_curl_log.exists() or case_curl_log.read_text(encoding="utf-8") == ""
        assert _tree(dl_target) == dl_before
        assert not (dl_target / ".up").exists()
