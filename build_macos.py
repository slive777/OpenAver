"""
OpenAver macOS 打包腳本
在 macOS 環境下打包出 Apple Silicon (arm64) 可用的 ZIP

使用方式：
    python build_macos.py

原理：
    1. 下載 python-build-standalone (aarch64-apple-darwin)
    2. 用 pip install 安裝依賴套件
    3. 複製專案檔案
    4. 打包成 ZIP
"""
import fnmatch
import os
import sys
import shutil
import tarfile
import urllib.request
import subprocess
import platform
import plistlib
import zipfile
import tempfile
from pathlib import Path

# ============ 配置 ============

# python-build-standalone 版本 (從 GitHub releases 獲取)
PYTHON_VERSION = "3.12"
PYTHON_BUILD_DATE = "20241016"  # 發布日期
PYTHON_STANDALONE_URL = f"https://github.com/indygreg/python-build-standalone/releases/download/{PYTHON_BUILD_DATE}/cpython-{PYTHON_VERSION}.7+{PYTHON_BUILD_DATE}-aarch64-apple-darwin-install_only.tar.gz"

# 備用 URL（如果上面的不行）
PYTHON_STANDALONE_URL_ALT = "https://github.com/indygreg/python-build-standalone/releases/download/20240909/cpython-3.12.6+20240909-aarch64-apple-darwin-install_only.tar.gz"

# 專案結構
PROJECT_ROOT = Path(__file__).parent
BUILD_DIR = PROJECT_ROOT / "build_macos"
DIST_DIR = PROJECT_ROOT / "dist"
CACHE_DIR = PROJECT_ROOT / ".build_cache_macos"

# 需要複製的專案目錄/檔案
COPY_ITEMS = [
    "web",
    "core",
    "windows",  # 包含 standalone.py
    "locales",
    "maker_mapping.json",
    "dmm_prefix_table.json",
]

# macOS 專用套件
# 跨平台依賴（含 pywebview）統一由 requirements.txt 安裝（exact-pin，可重現）。
# 此處只留 pyobjc-*：macOS-only，不在 requirements.txt（Linux 裝不了故無從 freeze
# 取版）→ 維持不 pin（與現狀一致），於 macOS build 時額外安裝。
PACKAGES_MACOS = [
    "pyobjc-core",
    "pyobjc-framework-Cocoa",
    "pyobjc-framework-WebKit",
]

# 打包時要移除的套件目錄（開發工具，不需要運行）
REMOVE_PACKAGES = [
    'pip', 'pip-*',
    'setuptools', 'setuptools-*', '_distutils_hack',
    'wheel', 'wheel-*',
    'pkg_resources',
    'rich', 'rich-[0-9]*',
    'pygments', 'pygments-[0-9]*',
    'markdown_it', 'markdown_it_py-[0-9]*',
    'mdurl', 'mdurl-[0-9]*',
    'PyObjCTest',
]


MACHO_MAGICS = (
    b"\xca\xfe\xba\xbe",  # fat (big-endian header)
    b"\xca\xfe\xba\xbf",  # fat64
    b"\xcf\xfa\xed\xfe",  # thin 64-bit (little-endian: arm64 / x86_64)
    b"\xce\xfa\xed\xfe",  # thin 32-bit
)
MACHO_MIN_COUNT = 50


LAUNCH_SCRIPT_NAME = ".openaver-launch.sh"
LAUNCHER_APPLESCRIPT = r'''set appPath to POSIX path of (path to me)
do shell script "d=$(/usr/bin/dirname " & quoted form of appPath & "); /bin/bash \"$d/.openaver-launch.sh\" >/dev/null 2>&1 &"
'''


README_EN = '''===============================================
  OpenAver macOS Setup Guide
===============================================

Option 1: One-Line Install (Recommended)

  Open Terminal (Cmd + Space -> type "Terminal" -> Enter), paste:

  curl -fsSL https://raw.githubusercontent.com/slive777/OpenAver/main/install.sh | bash

  After install, run open ~/OpenAver/OpenAver.app to launch.

===============================================

Option 2: Manual Install

[Step 1] Download ZIP
  - Safari auto-extracts it to your Downloads folder

[Step 2] Open Terminal
  - Press Cmd + Space to open Spotlight
  - Type "Terminal" and press Enter

[Step 3] Navigate to the folder (copy & paste)
  cd ~/Downloads/OpenAver

[Step 4] Remove security quarantine (required)
  xattr -dr com.apple.quarantine .

[Step 5] Launch
  open OpenAver.app

===============================================

After initial setup, you can double-click OpenAver.app directly.

[Startup Scripts]

OpenAver.app           — Normal launch (runs in background)
OpenAver_Debug.command — Debug mode, logs to Terminal and ~/OpenAver/logs/debug.log

[Troubleshooting]

If the app won't start, use OpenAver_Debug.command:
  1. Double-click OpenAver_Debug.command (or run in Terminal)
  2. Terminal shows live logs, also saved to ~/OpenAver/logs/debug.log
  3. Attach the log content to your GitHub Issue

[Upgrading]
- To upgrade, click "Update" on the app's Help page, or keep OpenAver open and run the one-line install command again. No need to delete folders or copy files yourself.
- Extracting over an existing installation replaces OpenAver.app and may prompt for permissions again; one-line upgrades do not.
- Only if you upgrade by extracting the ZIP yourself: Delete ~/OpenAver/python/ before extracting a new version. Delete only python, not app (your library and settings are inside).
- Your settings and logs are preserved automatically

[Requirements]
- macOS 13+ (Ventura or later)
- Apple Silicon (M1/M2/M3/M4) only
- Internet connection (required on first run to fetch metadata)

[Report Issues]
GitHub: https://github.com/slive777/OpenAver/issues
Telegram: https://t.me/+J-U2l96gv0FjZTBl
'''

README_ZH = '''===============================================
  OpenAver macOS 安裝指南
===============================================

方法一：一行指令安裝（推薦）

  打開 Terminal（⌘ + 空白鍵 → 輸入 Terminal → Enter），貼上：

  curl -fsSL https://raw.githubusercontent.com/slive777/OpenAver/main/install.sh | bash

  安裝完成後執行 open ~/OpenAver/OpenAver.app 啟動。

===============================================

方法二：手動安裝

[步驟 1] 下載 ZIP
  - Safari 會自動解壓縮，檔案在「下載項目」資料夾

[步驟 2] 開啟終端機
  - 按 ⌘ + 空白鍵 開啟 Spotlight
  - 輸入 Terminal 並按 Enter

[步驟 3] 進入資料夾（複製貼上以下指令）
  cd ~/Downloads/OpenAver

[步驟 4] 解除安全封鎖（必做）
  xattr -dr com.apple.quarantine .

[步驟 5] 啟動程式
  open OpenAver.app

===============================================

設定完成後，之後可直接雙擊 OpenAver.app 執行。

[啟動腳本說明]

OpenAver.app           — 正常啟動，無日誌輸出（程式在背景運行）
OpenAver_Debug.command — 調試模式，Terminal 顯示完整日誌，同時輸出到 ~/OpenAver/logs/debug.log

[故障排除]

如果程式無法啟動，請使用 OpenAver_Debug.command 查看詳細日誌：
  1. 雙擊 OpenAver_Debug.command（或在 Terminal 執行）
  2. Terminal 會即時顯示日誌，同時寫入 ~/OpenAver/logs/debug.log
  3. 將日誌內容附加到 GitHub Issue

[升級注意]
- 一般升級：在 App「說明」頁按「更新」；或先開著 OpenAver，再跑一次上面的安裝指令。不用自己刪資料夾，也不用複製檔案
- 解壓覆蓋會替換 OpenAver.app，系統可能再次詢問權限；一行指令升級則不會。
- 只有自己解壓縮包升級時才需要：升級前請先刪除 ~/OpenAver/python/ 資料夾（只刪 python，不要刪 app，片庫和設定在裡面）
- 設定檔和記錄檔會自動保留

[注意事項]
- 未經 Apple 簽名（首次執行會有安全警告）
- 僅支援 Apple Silicon (M1/M2/M3/M4)
- 網路連線（首次執行需連線外部服務取得資料）

[回報問題]
GitHub: https://github.com/slive777/OpenAver/issues
Telegram: https://t.me/+J-U2l96gv0FjZTBl
'''


# ============ 工具函數 ============

def download_file(url: str, dest: Path) -> bool:
    """下載檔案"""
    print(f"  下載: {url}")
    try:
        urllib.request.urlretrieve(url, dest)
        print(f"  完成: {dest.name}")
        return True
    except Exception as e:
        print(f"  失敗: {e}")
        return False


def extract_tar_gz(tar_path: Path, dest_dir: Path) -> None:
    """解壓 tar.gz"""
    print(f"  解壓: {tar_path.name}")
    with tarfile.open(tar_path, 'r:gz') as tf:
        tf.extractall(dest_dir)


# ============ 打包步驟 ============

def ensure_vendor_files():
    result = subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts" / "fetch_vendor.py"), "--check"])
    if result.returncode != 0:
        print("\n[BUILD ERROR] third-party frontend files are missing or modified; run: python scripts/fetch_vendor.py", file=sys.stderr)
        sys.exit(1)


def clean_build():
    """清理舊的建置目錄"""
    print("\n[1/7] 清理舊建置...")
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    BUILD_DIR.mkdir(parents=True)
    # 清 source __pycache__ 避免 stale .pyc：若 Edit 同字數同秒寫入，Python
    # import 時 .pyc header (mtime+size) 與 .py 完全 match 會直接信任 cache，
    # 導致 build_macos.py `from core.version import VERSION` 拿到舊版號當 zip filename
    # （內容是新的，只是檔名錯）。一次曾遇 0.8.8→0.8.9 同字數翻車。
    for pycache in PROJECT_ROOT.rglob("__pycache__"):
        # 只清 source 目錄下的 __pycache__，跳 venv / build / dist / node_modules
        rel = pycache.relative_to(PROJECT_ROOT)
        if rel.parts[0] in ("venv", "build", "dist", "node_modules", ".git"):
            continue
        shutil.rmtree(pycache, ignore_errors=True)


def download_python_standalone():
    """下載 python-build-standalone"""
    print("\n[2/7] 準備 Python (python-build-standalone)...")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_tar = CACHE_DIR / f"python-{PYTHON_VERSION}-aarch64-apple-darwin.tar.gz"

    if cached_tar.exists():
        print(f"  使用緩存: {cached_tar.name}")
    else:
        print("  下載中（首次會較慢）...")
        if not download_file(PYTHON_STANDALONE_URL, cached_tar):
            print("  嘗試備用 URL...")
            if not download_file(PYTHON_STANDALONE_URL_ALT, cached_tar):
                raise RuntimeError("無法下載 python-build-standalone")

    # 解壓到 build 目錄
    python_extract_dir = BUILD_DIR / "OpenAver"
    python_extract_dir.mkdir(parents=True)
    extract_tar_gz(cached_tar, python_extract_dir)

    # python-build-standalone 解壓後的結構是 python/bin/python3
    python_dir = python_extract_dir / "python"
    if not python_dir.exists():
        raise RuntimeError(f"解壓後找不到 python 目錄: {python_dir}")

    print(f"  Python 已準備: {python_dir}")
    return python_dir


def install_packages(python_dir: Path):
    """安裝依賴套件"""
    print("\n[3/7] 安裝依賴套件...")

    python_path = python_dir / "bin" / "python3"

    # 確保 pip 可用
    print("  確保 pip 可用...")
    subprocess.run([str(python_path), "-m", "ensurepip", "--upgrade"], capture_output=True)
    subprocess.run([str(python_path), "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"], capture_output=True)

    # 跨平台 pinned 依賴來自 requirements.txt（== exact-pin，可重現）；
    # macOS-only pyobjc-* 額外安裝（不在 requirements.txt）。
    # 不加 --upgrade：會蓋掉 requirements.txt 的 == pin。
    requirements_txt = PROJECT_ROOT / "requirements.txt"
    print(f"  從 requirements.txt 安裝跨平台依賴 + {len(PACKAGES_MACOS)} 個 macOS-only 套件")

    # 使用 python -m pip install 安裝所有套件
    cmd = [
        str(python_path), "-m", "pip", "install",
        "-r", str(requirements_txt),
        "--no-warn-script-location",
    ] + PACKAGES_MACOS

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print("  警告: 部分套件安裝失敗")
        print(result.stderr[:500])
    else:
        print("  所有套件安裝完成")


def copy_project_files():
    """複製專案檔案"""
    print("\n[4/7] 複製專案檔案...")

    app_dir = BUILD_DIR / "OpenAver" / "app"
    app_dir.mkdir(parents=True)

    for item in COPY_ITEMS:
        src = PROJECT_ROOT / item
        dst = app_dir / item

        if src.is_dir():
            print(f"  複製目錄: {item}")
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", ".git", ".gitignore", "config.json"
            ))
        elif src.is_file():
            print(f"  複製檔案: {item}")
            shutil.copy2(src, dst)

    # 複製範例檔案
    samples_src = PROJECT_ROOT / "tests" / "samples" / "basic"
    samples_dst = BUILD_DIR / "OpenAver" / "教學檔案"
    if samples_src.exists():
        shutil.copytree(samples_src, samples_dst)
        print("  複製目錄: 教學檔案")


def create_launcher_scripts():
    """建立啟動腳本"""
    print("\n[5/7] 建立啟動腳本...")

    root_dir = BUILD_DIR / "OpenAver"

    # 隱藏啟動腳本（無日誌輸出）
    command_content = '''#!/bin/bash
cd "$(dirname "$0")"

# 設置 PYTHONPATH
export PYTHONPATH="$(pwd)/app:$PYTHONPATH"

# 使用 PyWebView 啟動（nohup 完全脫離 tty，避免 Terminal 殘留輸出）
nohup ./python/bin/python3 -c "
import sys
sys.path.insert(0, 'app')
from windows.standalone import main
main()
" >/dev/null 2>&1 &
exit 0
'''

    # OpenAver_Debug.command - 調試版本（顯示日誌 + debug 環境變數）
    debug_command_content = '''#!/bin/bash
cd "$(dirname "$0")"

# 建立日誌目錄
mkdir -p "$HOME/OpenAver/logs"
LOG_FILE="$HOME/OpenAver/logs/debug.log"

echo "=============================="
echo "   OpenAver Debug Mode"
echo "=============================="
echo "日誌位置: $LOG_FILE"
echo ""

# 設置 PYTHONPATH
export PYTHONPATH="$(pwd)/app:$PYTHONPATH"

# Debug 環境變數：啟用 console debug level + unbuffered output + pywebview 日誌
export OPENAVER_DEBUG=1
export PYTHONUNBUFFERED=1
export PYWEBVIEW_LOG=debug

# 使用 PyWebView 啟動（前台執行，記錄日誌）
./python/bin/python3 -c "
import sys
sys.path.insert(0, 'app')
from windows.standalone import main
main()
" 2>&1 | tee "$LOG_FILE"
'''

    # 寫入檔案
    launch_file = root_dir / LAUNCH_SCRIPT_NAME
    launch_file.write_text(command_content, encoding='utf-8')
    os.chmod(launch_file, 0o755)

    debug_command_file = root_dir / "OpenAver_Debug.command"
    debug_command_file.write_text(debug_command_content, encoding='utf-8')
    os.chmod(debug_command_file, 0o755)

    (root_dir / "README.txt").write_text(README_EN, encoding='utf-8')
    (root_dir / "README_zh.txt").write_text(README_ZH, encoding='utf-8')

    print("  Created: .openaver-launch.sh, OpenAver_Debug.command, README.txt, README_zh.txt")


def create_launcher_app():
    """編譯、準備並簽署 macOS 啟動 applet。"""
    app = BUILD_DIR / "OpenAver" / "OpenAver.app"
    with tempfile.TemporaryDirectory() as temp_dir:
        source = Path(temp_dir) / "launcher.applescript"
        source.write_text(LAUNCHER_APPLESCRIPT, encoding="utf-8")
        subprocess.run(["osacompile", "-o", str(app), str(source)], check=True)
        binary = app / "Contents/MacOS/applet"
        thin = Path(temp_dir) / "applet"
        subprocess.run(["lipo", "-thin", "arm64", "-output", str(thin), str(binary)], check=True)
        shutil.copymode(binary, thin)
        shutil.copyfile(thin, binary)
    resources = app / "Contents/Resources"
    shutil.copyfile(PROJECT_ROOT / "web/static/openaver.icns", resources / "applet.icns")
    (resources / "Assets.car").unlink(missing_ok=True)
    plist = app / "Contents/Info.plist"
    with plist.open("rb") as source:
        info = plistlib.load(source)
    info.pop("CFBundleIconName", None)
    info["CFBundleIdentifier"] = "io.github.slive777.openaver"
    with plist.open("wb") as dest:
        plistlib.dump(info, dest)
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)


def verify_launcher_app():
    """驗證 applet 與啟動檔案的打包契約。"""
    root = BUILD_DIR / "OpenAver"
    app = root / "OpenAver.app"
    binary = app / "Contents/MacOS/applet"
    failures = []
    result = subprocess.run(
        ["codesign", "--verify", "--strict", "--deep", str(app)], capture_output=True, text=True
    )
    if result.returncode:
        failures.append(f"簽章驗證失敗: {result.stderr.strip()}")
    try:
        archs = macho_archs(binary)
        if archs != ["arm64"]:
            failures.append(f"applet 架構為 {archs}")
    except RuntimeError as error:
        failures.append(str(error))
    if not binary.is_file() or not binary.stat().st_mode & 0o111:
        failures.append("applet 缺少執行權限")
    try:
        with (app / "Contents/Info.plist").open("rb") as source:
            info = plistlib.load(source)
        if info.get("CFBundleIdentifier") != "io.github.slive777.openaver":
            failures.append("CFBundleIdentifier 不正確")
        if "CFBundleIconName" in info:
            failures.append("CFBundleIconName 未移除")
    except (OSError, plistlib.InvalidFileException) as error:
        failures.append(f"Info.plist 讀取失敗: {error}")
    try:
        if (app / "Contents/Resources/applet.icns").read_bytes() != (PROJECT_ROOT / "web/static/openaver.icns").read_bytes():
            failures.append("applet 圖示不符")
    except OSError as error:
        failures.append(f"applet 圖示讀取失敗: {error}")
    if not (root / LAUNCH_SCRIPT_NAME).is_file():
        failures.append("啟動腳本不存在")
    if (root / "OpenAver.command").exists():
        failures.append("舊啟動腳本仍存在")
    if failures:
        raise RuntimeError(f"啟動 applet 驗證失敗 {len(failures)} 項:\n" + "\n".join(failures))


def optimize_package():
    """優化打包體積"""
    print("\n[6/7] 優化打包體積...")

    app_dir = BUILD_DIR / "OpenAver"
    site_packages = app_dir / "python" / "lib" / f"python{PYTHON_VERSION}" / "site-packages"

    # 刪除 __pycache__ 和 .pyc
    pycache_count = 0
    for pycache in app_dir.rglob("__pycache__"):
        if pycache.is_dir():
            shutil.rmtree(pycache)
            pycache_count += 1

    # 不刪 .dist-info：curl_cffi 等 import 當下讀自身 metadata，缺 dist-info
    # 會拋 PackageNotFoundError 導致 released 版該功能靜默失效（spec-97 根因）。

    # 刪除不需要的開發工具套件
    removed_packages = []
    if site_packages.exists():
        for item in site_packages.iterdir():
            for pattern in REMOVE_PACKAGES:
                if fnmatch.fnmatch(item.name, pattern) or fnmatch.fnmatch(item.name.lower(), pattern):
                    if item.is_dir():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
                    removed_packages.append(item.name)
                    break

    print(f"  刪除 {pycache_count} 個 __pycache__（保留 .dist-info）")
    if removed_packages:
        print(f"  移除 {len(removed_packages)} 個開發工具: {', '.join(removed_packages[:5])}{'...' if len(removed_packages) > 5 else ''}")


def is_macho_file(path: Path) -> bool:
    """以檔頭判定 Mach-O。"""
    with path.open("rb") as source:
        return source.read(4) in MACHO_MAGICS


def iter_macho_files(python_dir: Path):
    for path in python_dir.rglob("*"):
        if path.is_file() and not path.is_symlink() and is_macho_file(path):
            yield path


def macho_archs(path: Path):
    try:
        result = subprocess.run(
            ["lipo", "-archs", str(path)], check=True, capture_output=True, text=True
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"{path}: lipo -archs 失敗: {error.stderr}") from error
    return result.stdout.split()


def remove_dsym_directories(python_dir: Path):
    count = 0
    for path in python_dir.rglob("*.dSYM"):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
            count += 1
    print(f"  已移除 {count} 個 dSYM 目錄")


def thin_macho_to_arm64(python_dir: Path):
    print("\n  瘦身 Mach-O 並重新簽章...")
    tmp_dir = BUILD_DIR / "_thin_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for path in iter_macho_files(python_dir):
        archs = macho_archs(path)
        if "x86_64" not in archs:
            continue
        if "arm64" not in archs:
            raise RuntimeError(f"{path}: 沒有 arm64 架構: {archs}")
        with tempfile.NamedTemporaryFile(dir=tmp_dir, delete=False) as temp:
            tmp = Path(temp.name)
        try:
            subprocess.run(["lipo", "-thin", "arm64", "-output", str(tmp), str(path)], check=True)
            shutil.copymode(path, tmp)
            os.replace(tmp, path)
            subprocess.run(["codesign", "--force", "--sign", "-", str(path)], check=True)
        finally:
            tmp.unlink(missing_ok=True)
        count += 1
    print(f"  已瘦身並簽章 {count} 個 Mach-O")
    return count


def verify_macho_tree(python_dir: Path):
    print("\n  驗證 Mach-O 架構與簽章...")
    failures = []
    count = 0
    for path in iter_macho_files(python_dir):
        count += 1
        try:
            archs = macho_archs(path)
            if archs != ["arm64"]:
                failures.append(f"{path}: 架構為 {archs}")
        except RuntimeError as error:
            failures.append(str(error))
        result = subprocess.run(
            ["codesign", "--verify", "--strict", str(path)], capture_output=True, text=True
        )
        if result.returncode:
            failures.append(f"{path}: 簽章驗證失敗: {result.stderr.strip()}")
    if count < MACHO_MIN_COUNT:
        failures.append(f"Mach-O 筆數不足: {count} < {MACHO_MIN_COUNT}")
    if failures:
        raise RuntimeError(f"Mach-O 驗證失敗 {len(failures)} 項:\n" + "\n".join(failures[:20]))
    print(f"  已驗證 {count} 個 Mach-O")


def create_zip_package():
    """打包成 ZIP"""
    print("\n[7/7] 打包成 ZIP...")

    # 讀取版本號
    sys.path.insert(0, str(PROJECT_ROOT))
    from core.version import VERSION

    DIST_DIR.mkdir(parents=True, exist_ok=True)

    zip_name = f"OpenAver-v{VERSION}-macOS-arm64"
    zip_path = DIST_DIR / f"{zip_name}.zip"

    # 刪除舊的 ZIP
    if zip_path.exists():
        zip_path.unlink()

    # 建立 ZIP
    shutil.make_archive(
        str(DIST_DIR / zip_name),
        'zip',
        BUILD_DIR,
        "OpenAver"
    )

    with zipfile.ZipFile(zip_path) as archive:
        try:
            applet = archive.getinfo("OpenAver/OpenAver.app/Contents/MacOS/applet")
        except KeyError as error:
            raise RuntimeError("ZIP 缺少 applet") from error
        if not (applet.external_attr >> 16) & 0o111:
            raise RuntimeError("ZIP 中的 applet 缺少執行權限")

    # 計算檔案大小
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"  完成: {zip_path.name} ({size_mb:.1f} MB)")

    return zip_path


def main():
    """主程序"""
    print("=" * 50)
    print("OpenAver macOS 打包工具")
    print("=" * 50)

    # 檢查是否在 macOS 上執行
    if sys.platform != 'darwin':
        print("\n錯誤: 此腳本只能在 macOS 上執行")
        sys.exit(1)

    # 檢查架構
    if platform.machine() != 'arm64':
        print(f"\n錯誤: 此腳本只支援 Apple Silicon (arm64)，目前: {platform.machine()}")
        sys.exit(1)

    try:
        ensure_vendor_files()
        clean_build()
        python_dir = download_python_standalone()
        install_packages(python_dir)
        copy_project_files()
        create_launcher_scripts()
        create_launcher_app()
        verify_launcher_app()
        optimize_package()
        remove_dsym_directories(python_dir)
        thin_macho_to_arm64(python_dir)
        verify_macho_tree(python_dir)
        zip_path = create_zip_package()

        print("\n" + "=" * 50)
        print("打包完成！")
        print(f"輸出檔案: {zip_path}")
        print("=" * 50)

    except Exception as e:
        print(f"\n錯誤: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
