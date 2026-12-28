# OpenAver Windows 安裝程式
# 設計重點：
#   1. 解壓不依賴 Microsoft.PowerShell.Archive 模組（Expand-Archive）
#      —— 改用 .NET ZipFile 逐 entry 解壓，相容 Windows Sandbox / 精簡映像。
#   2. 自動偵測並靜默安裝 Microsoft Edge WebView2 Runtime（缺它必開不了）。
#   3. 強制 TLS 1.2，相容預設停用 TLS1.2 的乾淨系統。
#   4. 偵測 OpenAver 是否執行中（下載前提早擋 + 清舊版時 retry），提醒關閉、不強殺。
#   5. zip-slip 防護：entry 必須落在安裝目錄內。
$ErrorActionPreference = "Stop"
$Repo = "slive777/OpenAver"

function Exit-WithPause {
    param([int]$Code = 0)
    Write-Host ""
    Write-Host $(if ($T) { $T.exit_prompt } else { "Press Enter to close this window" })
    try { $Host.UI.RawUI.FlushInputBuffer() } catch {}
    Read-Host | Out-Null
    exit $Code
}

# 位置約束補寫（CD-120d-10）：真正的硬約束是 Exit-WithPause 函式必須在任何
# 可能出錯的程式碼之前定義——實測把函式定義移到錯誤點之後，trap 有觸發
# 但死在 CommandNotFoundException，而且沒有停住。至於 trap 本身，PowerShell
# 在 scope 內會提升它，寫在檔案最後一行仍然接得到前面的錯誤（所以「trap
# 必須擺在所有工作之前」這個常見說法是錯的）。現行「函式定義 → trap →
# 工作」的順序同時滿足兩者，且仍是最省事的表達方式，故守衛的位置斷言維持不變。
trap {
    Write-Host ""
    Write-Host $(if ($T) { $T.trap_error_header } else { "An unexpected error occurred during installation" }) -ForegroundColor Red
    Write-Host "$_" -ForegroundColor Red
    try {
        if ($_.InvocationInfo) {
            Write-Host "$($_.InvocationInfo.PositionMessage)" -ForegroundColor Red
        }
    } catch {}
    Exit-WithPause 1
}

# ============ 關閉 QuickEdit（CD-145b-9）============
# QuickEdit 模式下，滑鼠在主控台視窗裡點一下會讓下一次 Write-Host 卡住，
# 直到按 Enter/Esc 才放行——這正是 F1 要修的「安裝視窗停在半路等人按 Enter」。
# 只清這一個視窗自己的 console mode，不寫登錄檔，關掉視窗即失效（CD-145b-1）。
# 失敗必須吞掉，不能讓 trap 觸發——非互動情境（無真實 console handle）下
# GetConsoleMode 會回 False，安靜跳過，這是已知且允許的降級，不是 bug。
try {
    $sig = @'
using System;
using System.Runtime.InteropServices;
public static class OpenAverConsole {
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern IntPtr GetStdHandle(int nStdHandle);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool GetConsoleMode(IntPtr hConsoleHandle, out uint lpMode);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool SetConsoleMode(IntPtr hConsoleHandle, uint dwMode);
}
'@
    Add-Type -TypeDefinition $sig -ErrorAction Stop
    $STD_INPUT_HANDLE = -10
    $ENABLE_QUICK_EDIT_MODE = 0x0040
    $ENABLE_EXTENDED_FLAGS = 0x0080
    $hStdIn = [OpenAverConsole]::GetStdHandle($STD_INPUT_HANDLE)
    [uint32]$mode = 0
    if ([OpenAverConsole]::GetConsoleMode($hStdIn, [ref]$mode)) {
        # 兩個 flag 必須一起設：只清 QUICK_EDIT 不加 EXTENDED_FLAGS 不會生效
        # （Win32 文件：SetConsoleMode 要求 ENABLE_EXTENDED_FLAGS 開著，
        #  ENABLE_INSERT_MODE/ENABLE_QUICK_EDIT_MODE 的寫入才會被採用）。
        $newMode = ($mode -band (-bnot $ENABLE_QUICK_EDIT_MODE)) -bor $ENABLE_EXTENDED_FLAGS
        [OpenAverConsole]::SetConsoleMode($hStdIn, $newMode) | Out-Null
    }
} catch {}

# ============ 語言判定與訊息表（CD-145b-8b／CD-145b-10）============
function Get-InstallerLang {
    # CD-145b-8b：環境變數覆寫優先於系統顯示語言，值不合法就忽略、退回系統判定。
    $o = $env:OPENAVER_INSTALL_LANG
    if ($o -in 'zh-TW', 'zh-CN', 'ja', 'en') { return $o }

    $name = (Get-UICulture).Name
    if ($name -match '^zh-(TW|HK|MO|Hant)') { return 'zh-TW' }
    if ($name -match '^zh-(CN|SG|Hans)') { return 'zh-CN' }
    if ($name -match '^ja') { return 'ja' }
    return 'en'
}

$L = @{
    'zh-TW' = @{
        exit_prompt = "請按 Enter 關閉此視窗"
        trap_error_header = "❌ 安裝過程發生未預期錯誤"
        title_banner = "   OpenAver 安裝程式"
        app_running_warning = "⚠️  OpenAver 目前正在執行，無法覆蓋安裝。"
        app_running_close_continue_prompt = "   請關閉 OpenAver 視窗後，按 Enter 繼續（或輸入 q 取消）"
        install_cancelled = "取消安裝"
        webview2_progress_fmt = "`r   下載並安裝中 {0}  {1}s   "
        checking_latest_version = "🔍 查詢最新版本..."
        github_connect_failed = "❌ 無法連線到 GitHub，請檢查網路"
        download_link_not_found = "❌ 找不到 Windows 下載連結"
        latest_version_fmt = "   最新版本: {0}"
        existing_install_detected_fmt = "⚠️  已偵測到現有安裝: {0}"
        overwrite_confirm_prompt = "   是否覆蓋安裝？(y/N)"
        downloading_fmt = "📦 下載 {0}..."
        target_invalid_fmt = "❌ 這個資料夾不是 OpenAver，沒有做任何變動：{0}`n   請打開你平常用的 OpenAver，再按一次更新。"
        update_already_running = "⚠️  已經有一個更新視窗正在處理這個 OpenAver，這個視窗不會做任何事。請到那個視窗查看。"
        restoring_previous = "🔁 上次的更新沒有做完，先換回原本的版本..."
        restore_done = "   ✅ 已換回原本的版本"
        restore_failed_fmt = "❌ 換回原本的版本沒有成功：{0}`n   OpenAver 暫時可能打不開，片庫和設定沒有被動到。`n   請關掉開著 OpenAver 資料夾的視窗或重新開機，再執行一次安裝。`n   請不要刪掉裡面的 .up 資料夾。"
        rate_limited = "❌ GitHub 暫時限制查詢，請過一陣子再試。"
        download_failed = "❌ 下載中斷了。請確認網路後再執行一次。"
        download_corrupt = "❌ 下載到的檔案不完整或已損壞。請再執行一次。"
        disk_full_fmt = "❌ {0} 磁碟空間不足。請清出至少 500 MB，再執行一次。"
        prepare_failed_fmt = "❌ 準備新版時發生錯誤：{0}`n   請關掉開著 OpenAver 資料夾的視窗，再執行一次。"
        carry_failed_fmt = "❌ 資料夾裡有檔案複製不了：{0}`n   請關掉正在使用它的程式，再執行一次。"
        link_blocked_fmt = "❌ OpenAver 資料夾裡有「連結」（junction 或 symlink）：{0}`n   為了避免弄丟東西，這次不更新。請先把這個連結移出 OpenAver 資料夾，再執行一次。"
        swapping = "🔄 正在換上新版，請不要關閉這個視窗..."
        swap_failed_restored_fmt = "❌ 換上新版時失敗：{0}`n   已回到更新前的狀態。請關掉開著 OpenAver 資料夾的視窗，再執行一次。"
        old_untouched = "   原本的 OpenAver 沒有被改動。"
        pending_left = "   上次的更新沒有做完，OpenAver 現在可能打不開。再執行一次並回答 y，就會恢復。"
        installing_to_fmt = "📂 安裝到 {0}..."
        removing_security_restrictions = "🔓 解除 Windows 安全限制..."
        webview2_installing = "🌐 偵測到系統未安裝 WebView2 Runtime，正在自動安裝（視網速約 1–3 分鐘）..."
        webview2_install_success = "   ✅ WebView2 安裝完成"
        webview2_install_incomplete_header = "✅ OpenAver 本體已安裝完成，只差 WebView2。"
        webview2_manual_required = "   WebView2 自動安裝未完成，OpenAver 需要它才能開啟視窗。"
        webview2_manual_instruction = "   請手動安裝："
        webview2_after_install_instruction = "   裝好後雙擊桌面 OpenAver 捷徑即可啟動。"
        desktop_shortcut_created = "🖥️  桌面捷徑已建立"
        desktop_shortcut_failed = "   (桌面捷徑建立失敗，可手動執行)"
        install_complete = "✅ 安裝完成！"
        launch_instructions_header = "   啟動方式："
        launch_instruction_1 = "   1. 雙擊桌面上的 OpenAver 捷徑"
        launch_instruction_2_fmt = "   2. 或執行 {0}\OpenAver.bat"
    }
    'zh-CN' = @{
        exit_prompt = "请按 Enter 关闭此窗口"
        trap_error_header = "❌ 安装过程中发生意外错误"
        title_banner = "   OpenAver 安装程序"
        app_running_warning = "⚠️  OpenAver 当前正在运行，无法覆盖安装。"
        app_running_close_continue_prompt = "   请关闭 OpenAver 窗口后，按 Enter 继续（或输入 q 取消）"
        install_cancelled = "取消安装"
        webview2_progress_fmt = "`r   正在下载安装 {0}  {1}s   "
        checking_latest_version = "🔍 正在查询最新版本..."
        github_connect_failed = "❌ 无法连接到 GitHub，请检查网络"
        download_link_not_found = "❌ 找不到 Windows 下载链接"
        latest_version_fmt = "   最新版本: {0}"
        existing_install_detected_fmt = "⚠️  检测到已存在的安装: {0}"
        overwrite_confirm_prompt = "   是否覆盖安装？(y/N)"
        downloading_fmt = "📦 正在下载 {0}..."
        target_invalid_fmt = "❌ 这个文件夹不是 OpenAver，没有做任何改动：{0}`n   请打开你平时用的 OpenAver，再按一次更新。"
        update_already_running = "⚠️  已经有一个更新窗口正在处理这个 OpenAver，这个窗口不会做任何事。请到那个窗口查看。"
        restoring_previous = "🔁 上次的更新没有做完，先换回原来的版本..."
        restore_done = "   ✅ 已换回原来的版本"
        restore_failed_fmt = "❌ 换回原来的版本没有成功：{0}`n   OpenAver 暂时可能打不开，片库和设置没有被改动。`n   请关掉打开着 OpenAver 文件夹的窗口或重启电脑，再运行一次安装。`n   请不要删掉里面的 .up 文件夹。"
        rate_limited = "❌ GitHub 暂时限制查询，请过一阵子再试。"
        download_failed = "❌ 下载中断了。请确认网络后再运行一次。"
        download_corrupt = "❌ 下载到的文件不完整或已损坏。请再运行一次。"
        disk_full_fmt = "❌ {0} 磁盘空间不足。请清出至少 500 MB，再运行一次。"
        prepare_failed_fmt = "❌ 准备新版时发生错误：{0}`n   请关掉打开着 OpenAver 文件夹的窗口，再运行一次。"
        carry_failed_fmt = "❌ 文件夹里有文件复制不了：{0}`n   请关掉正在使用它的程序，再运行一次。"
        link_blocked_fmt = "❌ OpenAver 文件夹里有「链接」（junction 或 symlink）：{0}`n   为了避免弄丢东西，这次不更新。请先把这个链接移出 OpenAver 文件夹，再运行一次。"
        swapping = "🔄 正在换上新版，请不要关闭这个窗口..."
        swap_failed_restored_fmt = "❌ 换上新版时失败：{0}`n   已回到更新前的状态。请关掉打开着 OpenAver 文件夹的窗口，再运行一次。"
        old_untouched = "   原来的 OpenAver 没有被改动。"
        pending_left = "   上次的更新没有做完，OpenAver 现在可能打不开。再运行一次并回答 y，就会恢复。"
        installing_to_fmt = "📂 正在安装到 {0}..."
        removing_security_restrictions = "🔓 正在解除 Windows 安全限制..."
        webview2_installing = "🌐 检测到系统未安装 WebView2 Runtime，正在自动安装（视网速约 1–3 分钟）..."
        webview2_install_success = "   ✅ WebView2 安装完成"
        webview2_install_incomplete_header = "✅ OpenAver 本体已安装完成，只差 WebView2。"
        webview2_manual_required = "   WebView2 自动安装未完成，OpenAver 需要它才能打开窗口。"
        webview2_manual_instruction = "   请手动安装："
        webview2_after_install_instruction = "   安装完成后，双击桌面上的 OpenAver 快捷方式即可启动。"
        desktop_shortcut_created = "🖥️  桌面快捷方式已创建"
        desktop_shortcut_failed = "   (桌面快捷方式创建失败，可手动运行)"
        install_complete = "✅ 安装完成！"
        launch_instructions_header = "   启动方式："
        launch_instruction_1 = "   1. 双击桌面上的 OpenAver 快捷方式"
        launch_instruction_2_fmt = "   2. 或运行 {0}\OpenAver.bat"
    }
    'ja' = @{
        exit_prompt = "Enter キーを押してこのウィンドウを閉じてください"
        trap_error_header = "❌ インストール中に予期しないエラーが発生しました"
        title_banner = "   OpenAver インストーラー"
        app_running_warning = "⚠️  OpenAver が実行中のため、上書きインストールできません。"
        app_running_close_continue_prompt = "   OpenAver のウィンドウを閉じてから Enter キーを押して続行してください（キャンセルする場合は q を入力）"
        install_cancelled = "インストールをキャンセルしました"
        webview2_progress_fmt = "`r   ダウンロードとインストール中 {0}  {1}秒   "
        checking_latest_version = "🔍 最新バージョンを確認中..."
        github_connect_failed = "❌ GitHub に接続できません。ネットワークを確認してください"
        download_link_not_found = "❌ Windows 用のダウンロードリンクが見つかりません"
        latest_version_fmt = "   最新バージョン: {0}"
        existing_install_detected_fmt = "⚠️  既存のインストールを検出しました: {0}"
        overwrite_confirm_prompt = "   上書きインストールしますか？(y/N)"
        downloading_fmt = "📦 {0} をダウンロード中..."
        target_invalid_fmt = "❌ このフォルダーは OpenAver ではないため、何も変更していません：{0}`n   いつも使っている OpenAver を開いて、もう一度「更新」を押してください。"
        update_already_running = "⚠️  別の更新ウィンドウがこの OpenAver を処理中です。このウィンドウは何もしません。そちらのウィンドウを確認してください。"
        restoring_previous = "🔁 前回の更新が完了していないため、先に元のバージョンに戻します..."
        restore_done = "   ✅ 元のバージョンに戻しました"
        restore_failed_fmt = "❌ 元のバージョンに戻せませんでした：{0}`n   OpenAver は一時的に起動できない可能性があります。ライブラリと設定は変更されていません。`n   OpenAver フォルダーを開いているウィンドウを閉じるか PC を再起動して、もう一度インストーラーを実行してください。`n   中にある .up フォルダーは削除しないでください。"
        rate_limited = "❌ GitHub が一時的に問い合わせを制限しています。しばらくしてからもう一度お試しください。"
        download_failed = "❌ ダウンロードが中断されました。ネットワークを確認して、もう一度実行してください。"
        download_corrupt = "❌ ダウンロードしたファイルが不完全か破損しています。もう一度実行してください。"
        disk_full_fmt = "❌ {0} の空き容量が足りません。500 MB 以上空けてから、もう一度実行してください。"
        prepare_failed_fmt = "❌ 新しいバージョンの準備中にエラーが発生しました：{0}`n   OpenAver フォルダーを開いているウィンドウを閉じて、もう一度実行してください。"
        carry_failed_fmt = "❌ フォルダー内のファイルをコピーできません：{0}`n   そのファイルを使っているプログラムを閉じて、もう一度実行してください。"
        link_blocked_fmt = "❌ OpenAver フォルダー内に「リンク」（junction または symlink）があります：{0}`n   データを失わないように、今回は更新しません。このリンクを OpenAver フォルダーの外に移してから、もう一度実行してください。"
        swapping = "🔄 新しいバージョンに入れ替えています。このウィンドウは閉じないでください..."
        swap_failed_restored_fmt = "❌ 新しいバージョンへの入れ替えに失敗しました：{0}`n   更新前の状態に戻しました。OpenAver フォルダーを開いているウィンドウを閉じて、もう一度実行してください。"
        old_untouched = "   元の OpenAver は変更されていません。"
        pending_left = "   前回の更新が完了していないため、OpenAver が起動しない可能性があります。もう一度実行して y と答えると元に戻ります。"
        installing_to_fmt = "📂 {0} にインストール中..."
        removing_security_restrictions = "🔓 Windows のセキュリティ制限を解除中..."
        webview2_installing = "🌐 WebView2 Runtime が未インストールのため、自動的にインストールしています（回線速度により約 1～3 分かかります）..."
        webview2_install_success = "   ✅ WebView2 のインストールが完了しました"
        webview2_install_incomplete_header = "✅ OpenAver 本体のインストールは完了しました。あとは WebView2 だけです。"
        webview2_manual_required = "   WebView2 の自動インストールが完了しませんでした。OpenAver の起動には WebView2 が必要です。"
        webview2_manual_instruction = "   手動でインストールしてください："
        webview2_after_install_instruction = "   インストール後、デスクトップの OpenAver ショートカットをダブルクリックすると起動できます。"
        desktop_shortcut_created = "🖥️  デスクトップショートカットを作成しました"
        desktop_shortcut_failed = "   (デスクトップショートカットの作成に失敗しました。手動で実行してください)"
        install_complete = "✅ インストールが完了しました！"
        launch_instructions_header = "   起動方法："
        launch_instruction_1 = "   1. デスクトップの OpenAver ショートカットをダブルクリック"
        launch_instruction_2_fmt = "   2. または {0}\OpenAver.bat を実行"
    }
    'en' = @{
        exit_prompt = "Press Enter to close this window"
        trap_error_header = "An unexpected error occurred during installation"
        title_banner = "   OpenAver Installer"
        app_running_warning = "⚠️  OpenAver is currently running, cannot overwrite the installation."
        app_running_close_continue_prompt = "   Please close OpenAver, then press Enter to continue (or type q to cancel)"
        install_cancelled = "Installation cancelled"
        webview2_progress_fmt = "`r   Downloading and installing {0}  {1}s   "
        checking_latest_version = "🔍 Checking for the latest version..."
        github_connect_failed = "❌ Could not connect to GitHub, please check your network connection"
        download_link_not_found = "❌ Could not find the Windows download link"
        latest_version_fmt = "   Latest version: {0}"
        existing_install_detected_fmt = "⚠️  Existing installation detected: {0}"
        overwrite_confirm_prompt = "   Overwrite the existing installation? (y/N)"
        downloading_fmt = "📦 Downloading {0}..."
        target_invalid_fmt = "❌ This folder is not an OpenAver install, nothing was changed: {0}`n   Open the OpenAver you normally use and click Update again."
        update_already_running = "⚠️  Another update window is already working on this OpenAver. This window will not do anything. Please check the other window."
        restoring_previous = "🔁 The last update did not finish. Putting the previous version back first..."
        restore_done = "   ✅ The previous version is back"
        restore_failed_fmt = "❌ Could not put the previous version back: {0}`n   OpenAver may not open for now. Your library and settings were not touched.`n   Close any windows showing the OpenAver folder, or restart your PC, then run the installer again.`n   Do not delete the .up folder inside it."
        rate_limited = "❌ GitHub is temporarily limiting requests. Please try again later."
        download_failed = "❌ The download was interrupted. Check your network and run the installer again."
        download_corrupt = "❌ The downloaded file is incomplete or damaged. Please run the installer again."
        disk_full_fmt = "❌ Not enough disk space on {0}. Free at least 500 MB and run the installer again."
        prepare_failed_fmt = "❌ Something went wrong while preparing the new version: {0}`n   Close any windows showing the OpenAver folder and run the installer again."
        carry_failed_fmt = "❌ A file in the folder could not be copied: {0}`n   Close the program that is using it and run the installer again."
        link_blocked_fmt = "❌ There is a link (junction or symlink) inside the OpenAver folder: {0}`n   Nothing was updated, to avoid losing anything. Move the link out of the OpenAver folder and run the installer again."
        swapping = "🔄 Switching to the new version. Please do not close this window..."
        swap_failed_restored_fmt = "❌ Could not switch to the new version: {0}`n   Everything is back to how it was. Close any windows showing the OpenAver folder and run the installer again."
        old_untouched = "   Your existing OpenAver was not changed."
        pending_left = "   The last update did not finish, so OpenAver may not open right now. Run the installer again and answer y to restore it."
        installing_to_fmt = "📂 Installing to {0}..."
        removing_security_restrictions = "🔓 Removing Windows security restrictions..."
        webview2_installing = "🌐 WebView2 Runtime not detected, installing it automatically (this may take 1-3 minutes depending on your connection speed)..."
        webview2_install_success = "   ✅ WebView2 installed successfully"
        webview2_install_incomplete_header = "✅ OpenAver itself has been installed, only WebView2 is missing."
        webview2_manual_required = "   WebView2 automatic installation did not complete. OpenAver needs it to open its window."
        webview2_manual_instruction = "   Please install it manually:"
        webview2_after_install_instruction = "   After installing it, double-click the OpenAver shortcut on your desktop to launch it."
        desktop_shortcut_created = "🖥️  Desktop shortcut created"
        desktop_shortcut_failed = "   (Failed to create the desktop shortcut, you can launch it manually)"
        install_complete = "✅ Installation complete!"
        launch_instructions_header = "   How to launch:"
        launch_instruction_1 = "   1. Double-click the OpenAver shortcut on your desktop"
        launch_instruction_2_fmt = "   2. Or run {0}\OpenAver.bat"
    }
}
$Lang = Get-InstallerLang
$T = $L[$Lang]

# 乾淨映像 / 舊系統的 PowerShell 5.1 預設可能用 TLS1.0，GitHub 會拒連
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

Write-Host ""
Write-Host "=============================="
Write-Host $T.title_banner
Write-Host "=============================="
Write-Host ""

# ============ 工具函數 ============

function Test-Win32Error {          # 例外鏈裡有沒有指定的 Win32 錯誤碼
    param($Err, [int[]]$Codes)      # 鎖被占＝32,33；磁碟滿＝112,39
    $ex = $Err.Exception
    while ($ex) {
        if ($ex -is [System.IO.IOException] -and ($Codes -contains ($ex.HResult -band 0xFFFF))) { return $true }
        $ex = $ex.InnerException
    }
    return $false
}

function Get-NormalDir {
    param([string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    if ($full.Length -gt 3) { $full = $full.TrimEnd('\') }
    return $full
}

function Test-IsLink {
    param([string]$Path)
    $attr = [System.IO.File]::GetAttributes($Path)
    if (($attr -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) { return $false }
    $type = (Get-Item -LiteralPath $Path -Force).LinkType
    return ($type -eq 'Junction' -or $type -eq 'SymbolicLink')
}

function Find-Link {                # 回傳第一個連結的路徑；沒有就什麼都不輸出
    param([string]$Path)
    foreach ($p in [System.IO.Directory]::GetFileSystemEntries($Path)) {
        $isDir = [System.IO.Directory]::Exists($p)
        if ($isDir -and [System.IO.Path]::GetFileName($p) -eq '__pycache__') { continue }
        if (Test-IsLink $p) { return $p }
        if ($isDir) { $hit = Find-Link $p; if ($hit) { return $hit } }
    }
}

function Move-WithRetry {           # 目的地已存在＝丟例外，絕不覆蓋、絕不搬進資料夾裡
    param([string]$From, [string]$To)
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($To))
    for ($i = 1; ; $i++) {
        try {
            if ([System.IO.Directory]::Exists($From)) { [System.IO.Directory]::Move($From, $To) }
            else { [System.IO.File]::Move($From, $To) }
            return
        } catch {
            if ($i -ge 10) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Remove-TreeNoFollow {
    param([string]$Path)
    $attr = [System.IO.File]::GetAttributes($Path)
    $isDir = ($attr -band [System.IO.FileAttributes]::Directory) -ne 0
    if (Test-IsLink $Path) {
        if ($isDir) { [System.IO.Directory]::Delete($Path, $false) } else { [System.IO.File]::Delete($Path) }
        return
    }
    if ($isDir) {
        foreach ($child in [System.IO.Directory]::GetFileSystemEntries($Path)) { Remove-TreeNoFollow $child }
        [System.IO.File]::SetAttributes($Path, [System.IO.FileAttributes]::Normal)
        [System.IO.Directory]::Delete($Path, $false)
    } else {
        [System.IO.File]::SetAttributes($Path, [System.IO.FileAttributes]::Normal)
        [System.IO.File]::Delete($Path)
    }
}

function Remove-UpEntry {           # 盡力刪，失敗吞掉
    param([string]$Dir, [string]$Name)
    if ($Name -notmatch '^(dl\.zip|new|rm[0-9]+)$') { return }
    try {
        $up = [System.IO.Path]::GetFullPath((Join-Path $Dir '.up'))
        $target = [System.IO.Path]::GetFullPath((Join-Path $up $Name))
        if (-not $target.StartsWith($up + '\', [System.StringComparison]::OrdinalIgnoreCase)) { return }
        if ((Test-Path -LiteralPath $target) -and -not (Test-IsLink $up)) { Remove-TreeNoFollow $target }
    } catch {}
}

function Clear-UpTemp {             # 只在持鎖時呼叫；old 與 lock 不符合名稱，不會被刪
    param([string]$Dir)
    $up = Join-Path $Dir '.up'
    if (-not (Test-Path -LiteralPath $up)) { return }
    foreach ($p in [System.IO.Directory]::GetFileSystemEntries($up)) { Remove-UpEntry $Dir ([System.IO.Path]::GetFileName($p)) }
}

function Get-TrashDir {             # <根>\.up\rm<n>，第一個不存在的 n
    param([string]$Dir)
    $n = 1
    while (Test-Path -LiteralPath (Join-Path $Dir ".up\rm$n")) { $n++ }
    return (Join-Path $Dir ".up\rm$n")
}

function Get-OldItems {             # 相對路徑清單；呼叫端一律 @(...)
    param([string]$Dir)
    $old = Join-Path $Dir '.up\old'
    if (-not (Test-Path -LiteralPath $old)) { return }
    foreach ($p in [System.IO.Directory]::GetFileSystemEntries($old)) {
        $n = [System.IO.Path]::GetFileName($p)
        if ($n -ne 'app') { $n; continue }
        foreach ($c in [System.IO.Directory]::GetFileSystemEntries($p)) { 'app\' + [System.IO.Path]::GetFileName($c) }
    }
}

function Test-ValidInstall {
    param([string]$Dir)
    if (Test-Path -LiteralPath (Join-Path $Dir 'app\core\version.py') -PathType Leaf) { return $true }
    return (@(Get-OldItems $Dir).Count -gt 0)
}

function Enter-UpdateLock {
    param([string]$Dir)
    $up = Join-Path $Dir '.up'
    [void][System.IO.Directory]::CreateDirectory($up)
    $lockPath = Join-Path $up 'lock'
    try {
        return [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    } catch {
        if (Test-Win32Error $_ @(32, 33)) { return $null }
        throw
    }
}

function Get-PointerPath {
    param([string]$Dir)
    $norm = (Get-NormalDir $Dir).ToLowerInvariant()
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($norm)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($bytes)
    } finally {
        $sha.Dispose()
    }
    $hex = ([System.BitConverter]::ToString($hash) -replace '-', '').ToLowerInvariant().Substring(0, 16)
    return (Join-Path $HOME "OpenAver\.update-pending.d\$hex")
}

function Write-Pointer {
    param([string]$Dir)
    $ptrPath = Get-PointerPath $Dir
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($ptrPath))
    $enc = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($ptrPath, (Get-NormalDir $Dir), $enc)
}

function Remove-Pointer {
    param([string]$Dir)
    try {
        $ptrPath = Get-PointerPath $Dir
        if ([System.IO.File]::Exists($ptrPath)) { [System.IO.File]::Delete($ptrPath) }
    } catch {}
}

function Get-PendingInstalls {
    $ptrDir = Join-Path $HOME 'OpenAver\.update-pending.d'
    if (-not (Test-Path -LiteralPath $ptrDir)) { return }
    $found = New-Object System.Collections.ArrayList
    foreach ($f in [System.IO.Directory]::GetFiles($ptrDir)) {
        try {
            $p = [System.IO.File]::ReadAllText($f, [System.Text.Encoding]::UTF8).Trim()
            if ($p -and @(Get-OldItems $p).Count -gt 0) { [void]$found.Add($p) }
        } catch {}
    }
    if ($found.Count -gt 0) { $found | Sort-Object -Unique }
}

function Stop-Update {
    param([int]$Code, [string]$Message, [switch]$Untouched)
    if ($Code -ne 0) { Write-Host $Message -ForegroundColor Red }
    else { Write-Host $Message }
    if ($Untouched -and $WasInstalled) {
        if (@(Get-OldItems $InstallDir).Count -gt 0) { Write-Host $T.pending_left }
        else { Write-Host $T.old_untouched }
    }
    if ($Lock) {
        try { Clear-UpTemp $InstallDir } catch {}
        $Lock.Close()
    }
    Exit-WithPause $Code
}

function Save-Asset {
    param([string]$Url, [string]$Dest, [long]$Size)
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.UserAgent = 'OpenAver-Installer'
    $req.Timeout = 30000
    $req.ReadWriteTimeout = 60000
    $resp = $null
    $rs = $null
    $fs = $null
    try {
        $resp = $req.GetResponse()
        $total = if ($Size -gt 0) { $Size } else { $resp.ContentLength }
        $rs = $resp.GetResponseStream()
        $fs = [System.IO.File]::Create($Dest)
        $buf = New-Object byte[] 65536
        $readTotal = [long]0
        $lastPct = -1
        while (($n = $rs.Read($buf, 0, $buf.Length)) -gt 0) {
            $fs.Write($buf, 0, $n)
            $readTotal += $n
            if ($total -gt 0) {
                $pct = [int][Math]::Floor(($readTotal * 100.0) / $total)
                if ($pct -gt 100) { $pct = 100 }
                if ($pct -ne $lastPct) {
                    Write-Host ("`r   {0}%" -f $pct) -NoNewline
                    $lastPct = $pct
                }
            }
        }
    } finally {
        if ($fs) { $fs.Dispose() }
        if ($rs) { $rs.Dispose() }
        if ($resp) { $resp.Close() }
        Write-Host ""
    }
}

function Test-AssetFile {
    param([string]$Path, [long]$Size, [string]$Digest)
    $fi = New-Object System.IO.FileInfo $Path
    if ($Size -gt 0 -and $fi.Length -ne $Size) { return $false }
    if ($Digest -and $Digest.StartsWith('sha256:', [System.StringComparison]::OrdinalIgnoreCase)) {
        $expected = $Digest.Substring(7)
        $sha = [System.Security.Cryptography.SHA256]::Create()
        $fs = [System.IO.File]::OpenRead($Path)
        try {
            $hash = $sha.ComputeHash($fs)
        } finally {
            $fs.Dispose()
            $sha.Dispose()
        }
        $actual = ([System.BitConverter]::ToString($hash) -replace '-', '')
        if (-not $actual.Equals($expected, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    }
    return $true
}

# 不依賴 Expand-Archive 的解壓（逐 entry，去 OpenAver\ 前綴）
function Expand-ZipRobust {
    param([string]$ZipPath, [string]$Destination)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $confine = [System.IO.Path]::GetFullPath($Destination).TrimEnd([System.IO.Path]::DirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    $zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        foreach ($entry in $zip.Entries) {
            $rel = $entry.FullName -replace '/', '\'
            if (-not $rel.StartsWith('OpenAver\', [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "ZIP entry 缺少 OpenAver\ 前綴（已中止）: $($entry.FullName)"
            }
            $rel = $rel.Substring(9)
            if ([string]::IsNullOrEmpty($rel)) { continue }
            $target = Join-Path $Destination $rel
            $full = [System.IO.Path]::GetFullPath($target)
            $probe = $full.TrimEnd([System.IO.Path]::DirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
            if (-not $probe.StartsWith($confine, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "ZIP entry 逸出安裝目錄（已中止）: $($entry.FullName)"
            }
            if ([string]::IsNullOrEmpty($entry.Name)) {
                [void][System.IO.Directory]::CreateDirectory($full)
                continue
            }
            $parent = [System.IO.Path]::GetDirectoryName($full)
            if (-not [System.IO.Directory]::Exists($parent)) {
                [void][System.IO.Directory]::CreateDirectory($parent)
            }
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $full, $true)
        }
    } finally {
        $zip.Dispose()
    }
}

function Test-NewPackage {
    param([string]$NewDir, [string]$Tag)
    foreach ($rel in @('python\pythonw.exe', 'app\windows\standalone.py', 'OpenAver.bat', 'app\core\version.py')) {
        if (-not (Test-Path -LiteralPath (Join-Path $NewDir $rel) -PathType Leaf)) { return $false }
    }
    $verText = [System.IO.File]::ReadAllText((Join-Path $NewDir 'app\core\version.py'), [System.Text.Encoding]::UTF8)
    if ($verText -notmatch '__version__\s*=\s*"([^"]+)"') { return $false }
    $expected = $Tag -replace '^v', ''
    return ($Matches[1] -eq $expected)
}

function Get-SwapItems {            # python 一定第一個
    param([string]$NewDir)
    'python'
    [System.IO.Directory]::GetFileSystemEntries((Join-Path $NewDir 'app')) | ForEach-Object { [System.IO.Path]::GetFileName($_) } | Where-Object { $_ -ne 'output' } | Sort-Object | ForEach-Object { 'app\' + $_ }
    [System.IO.Directory]::GetFiles($NewDir) | ForEach-Object { [System.IO.Path]::GetFileName($_) } | Where-Object { $_ -eq 'OpenAver.bat' -or $_ -eq 'OpenAver_Debug.bat' -or $_ -like 'README*.txt' } | Sort-Object
}

function Copy-UserExtras {          # 只寫 $NewPath（在 .up\new 底下）
    param([string]$LivePath, [string]$NewPath)
    foreach ($src in [System.IO.Directory]::GetFileSystemEntries($LivePath)) {
        $name = [System.IO.Path]::GetFileName($src)
        $dst = Join-Path $NewPath $name
        if ([System.IO.Directory]::Exists($src)) {
            if ($name -eq '__pycache__') { continue }
            if ([System.IO.File]::Exists($dst)) { throw $src }
            [void][System.IO.Directory]::CreateDirectory($dst)
            Copy-UserExtras $src $dst
        } elseif (-not [System.IO.File]::Exists($dst)) {
            [System.IO.File]::Copy($src, $dst)
        }
    }
}

function Invoke-Swap {              # 失敗丟例外，由呼叫端還原
    param([string]$Dir, [string[]]$Items, [System.Collections.ArrayList]$Added)
    $new = Join-Path $Dir '.up\new'
    $old = Join-Path $Dir '.up\old'
    [void][System.IO.Directory]::CreateDirectory($old)
    $fresh = @{}
    foreach ($rel in $Items) {
        $livePath = Join-Path $Dir $rel
        $bakPath = Join-Path $old $rel
        if (-not (Test-Path -LiteralPath $livePath)) { $fresh[$rel] = $true; continue }
        Move-WithRetry $livePath $bakPath   # swap-out
    }
    $order = @($Items | Where-Object { $_ -ne 'python' }) + 'python'
    foreach ($rel in $order) {
        $newPath = Join-Path $new $rel
        $livePath = Join-Path $Dir $rel
        Move-WithRetry $newPath $livePath   # swap-in
        if ($fresh[$rel]) { [void]$Added.Add($rel) }
    }
}

function Restore-Old {              # 可重複執行；中途被殺再跑一次即可
    param([string]$Dir, [string[]]$Added = @())
    $old = Join-Path $Dir '.up\old'
    $items = @(Get-OldItems $Dir)
    $trash = Get-TrashDir $Dir
    $pyLive = Join-Path $Dir 'python'
    if ((($items -contains 'python') -or ($Added -contains 'python')) -and (Test-Path -LiteralPath $pyLive)) {
        Move-WithRetry $pyLive (Join-Path $trash 'python')
    }
    foreach ($rel in $Added) {
        $addedPath = Join-Path $Dir $rel
        if ($rel -ne 'python' -and (Test-Path -LiteralPath $addedPath)) { Move-WithRetry $addedPath (Join-Path $trash $rel) }
    }
    $order = @($items | Where-Object { $_ -ne 'python' }) + @($items | Where-Object { $_ -eq 'python' })
    foreach ($rel in $order) {
        $targetPath = Join-Path $Dir $rel
        $savedPath = Join-Path $old $rel
        if (Test-Path -LiteralPath $targetPath) { Move-WithRetry $targetPath (Join-Path $trash $rel) }
        Move-WithRetry $savedPath $targetPath   # restore-back
    }
    foreach ($empty in @((Join-Path $old 'app'), $old)) { try { [System.IO.Directory]::Delete($empty, $false) } catch {} }
}

function Copy-MissingGuides {
    param([string]$NewGuides, [string]$LiveGuides)
    try {
        if (-not [System.IO.Directory]::Exists($NewGuides)) { return }
        if ([System.IO.File]::Exists($LiveGuides)) { return }
        if ((Test-Path -LiteralPath $LiveGuides) -and (Test-IsLink $LiveGuides)) { return }
        if (-not [System.IO.Directory]::Exists($LiveGuides)) {
            [void][System.IO.Directory]::CreateDirectory($LiveGuides)
        }
        foreach ($src in [System.IO.Directory]::GetFileSystemEntries($NewGuides)) {
            try {
                $name = [System.IO.Path]::GetFileName($src)
                $dst = Join-Path $LiveGuides $name
                if ([System.IO.Directory]::Exists($src)) {
                    if ((Test-Path -LiteralPath $dst) -and (Test-IsLink $dst)) { continue }
                    if ([System.IO.File]::Exists($dst)) { continue }
                    Copy-MissingGuides $src $dst
                } elseif (-not (Test-Path -LiteralPath $dst)) {
                    [System.IO.File]::Copy($src, $dst)
                }
            } catch {}
        }
    } catch {}
}

function Resolve-InstallTarget {
    $t = $env:OPENAVER_UPDATE_TARGET
    if ($t) {
        $d = Get-NormalDir $t
        return @{ Dir = $d; FromApp = $true; Invalid = -not (Test-ValidInstall $d) }
    }
    $pending = @(Get-PendingInstalls)
    if ($pending.Count -ge 1) { $d = $pending[0] } else { $d = Join-Path $HOME 'OpenAver' }
    return @{ Dir = $d; FromApp = $false; Invalid = $false }
}

function Confirm-Update {
    param([string]$Dir, [bool]$FromApp, [bool]$WasInstalled)
    if ($FromApp -or -not $WasInstalled) { return }
    Write-Host ""
    Write-Host ($T.existing_install_detected_fmt -f $Dir) -ForegroundColor Yellow
    $Reply = Read-Host $T.overwrite_confirm_prompt
    if ($Reply -ne "y" -and $Reply -ne "Y") {
        Stop-Update 0 $T.install_cancelled -Untouched
    }
}

function Close-OpenAver {
    param([string]$Dir)
    Wait-OpenAverClosed -Check { Test-OpenAverRunning -Dir $Dir }
}

# 偵測 WebView2 Runtime 是否已安裝（HKLM 64/32 + HKCU per-user）
function Test-WebView2 {
    $guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    $paths = @(
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$guid",
        "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$guid",
        "HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$guid"
    )
    foreach ($p in $paths) {
        try {
            $pv = (Get-ItemProperty -Path $p -Name pv -ErrorAction Stop).pv
            if ($pv -and $pv -ne '0.0.0.0') { return $true }
        } catch {}
    }
    return $false
}

# 偵測 OpenAver 是否正在執行（有 process 的執行檔路徑落在安裝目錄底下）
# 自家 app 以當前 user 身分跑，pythonw.exe 的 .Path 可讀；他人 process 的
# .Path 會丟 UnauthorizedAccessException，內層 try 吞掉視為非 OpenAver。
function Test-OpenAverRunning {
    param([string]$Dir)
    $root = $Dir.TrimEnd('\') + '\'
    $procs = Get-Process -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and $_.Path.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase) } catch { $false }
    }
    return [bool]$procs
}

# 提醒用戶關閉 OpenAver 並等待（按 Enter 重試 / q 取消）；不強殺
# $Check 是回傳 $true=仍在執行 的 scriptblock，讓 proactive / reactive 共用同一互動流程
function Wait-OpenAverClosed {
    param([scriptblock]$Check)
    while (& $Check) {
        Write-Host ""
        Write-Host $T.app_running_warning -ForegroundColor Yellow
        Write-Host $T.app_running_close_continue_prompt -ForegroundColor Yellow
        $r = Read-Host
        if ($r -eq 'q' -or $r -eq 'Q') { Stop-Update 0 $T.install_cancelled -Untouched }
    }
}

# 下載官方 Evergreen bootstrapper 並靜默安裝
# 下載到的 exe 只是 ~2MB bootstrapper，它跑起來才去 Microsoft 抓完整 runtime
# (~150MB) 再裝 —— 慢的是這段，silent 模式不吐可解析的百分比，故只能顯示
# spinner + 已經過秒數，並設 timeout 避免無限等待。
function Install-WebView2 {
    param([int]$TimeoutSec = 300)
    $url = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
    $setup = Join-Path $env:TEMP 'MicrosoftEdgeWebview2Setup.exe'
    $prevProgress = $ProgressPreference
    try {
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -Uri $url -OutFile $setup -UseBasicParsing
        $proc = Start-Process -FilePath $setup -ArgumentList '/silent', '/install' -PassThru
        $spin = '|/-\'; $i = 0; $t0 = Get-Date
        while (-not $proc.HasExited) {
            $el = [int]((Get-Date) - $t0).TotalSeconds
            Write-Host ($T.webview2_progress_fmt -f $spin[$i % 4], $el) -NoNewline
            if ($el -ge $TimeoutSec) { try { $proc.Kill() } catch {}; break }
            Start-Sleep -Milliseconds 250; $i++
        }
        Write-Host ("`r" + (' ' * 40) + "`r") -NoNewline
        return ($proc.HasExited -and $proc.ExitCode -eq 0)
    } catch {
        return $false
    } finally {
        $ProgressPreference = $prevProgress
        Remove-Item $setup -Force -ErrorAction SilentlyContinue
    }
}

# ============ 主流程：目標判定、鎖、恢復 ============
try { Set-Location -LiteralPath $env:TEMP; [Environment]::CurrentDirectory = $env:TEMP } catch {}
$Lock = $null
$WasInstalled = $false
$target = Resolve-InstallTarget
$InstallDir = $target.Dir
if ($target.Invalid) { Stop-Update 1 ($T.target_invalid_fmt -f $InstallDir) }
$Lock = Enter-UpdateLock $InstallDir
if (-not $Lock) { Stop-Update 1 $T.update_already_running }
$WasInstalled = Test-ValidInstall $InstallDir
Confirm-Update $InstallDir $target.FromApp $WasInstalled

if (@(Get-OldItems $InstallDir).Count -gt 0) {
    Close-OpenAver $InstallDir
    Write-Host $T.restoring_previous
    try {
        Restore-Old $InstallDir
    } catch {
        Stop-Update 1 ($T.restore_failed_fmt -f $_.Exception.GetBaseException().Message)
    }
    Write-Host $T.restore_done
}
Remove-Pointer $InstallDir
Clear-UpTemp $InstallDir
$upDir = Join-Path $InstallDir '.up'
$newDir = Join-Path $upDir 'new'
$zip = Join-Path $upDir 'dl.zip'
if (Test-Path -LiteralPath $newDir) { Stop-Update 1 ($T.prepare_failed_fmt -f $newDir) -Untouched }

# ============ 查詢最新版本 ============
Write-Host $T.checking_latest_version
try {
    $Release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest"
} catch {
    $code = 0
    try { $code = [int]$_.Exception.Response.StatusCode } catch {}
    if ($code -eq 403 -or $code -eq 429) {
        Stop-Update 1 $T.rate_limited -Untouched
    }
    Stop-Update 1 $T.github_connect_failed -Untouched
}

$Version = $Release.tag_name
$Asset = $Release.assets | Where-Object { $_.name -match "Windows-x64\.zip$" } | Select-Object -First 1

if (-not $Asset) {
    Stop-Update 1 $T.download_link_not_found -Untouched
}

Write-Host ($T.latest_version_fmt -f $Version)
Write-Host ""
Write-Host ($T.downloading_fmt -f $Version)

# ============ 下載與驗證 ============
try {
    Save-Asset $Asset.browser_download_url $zip ([long]$Asset.size)
} catch {
    if (Test-Win32Error $_ @(112, 39)) {
        Stop-Update 1 ($T.disk_full_fmt -f ([System.IO.Path]::GetPathRoot($InstallDir))) -Untouched
    }
    Stop-Update 1 $T.download_failed -Untouched
}
if (-not (Test-AssetFile $zip ([long]$Asset.size) ([string]$Asset.digest))) {
    Stop-Update 1 $T.download_corrupt -Untouched
}

# ============ 解壓到暫存區並驗證 ============
Write-Host ($T.installing_to_fmt -f $InstallDir)
$ok = $false
try {
    [void][System.IO.Directory]::CreateDirectory($newDir)
    Expand-ZipRobust $zip $newDir
    $ok = Test-NewPackage $newDir $Version
} catch {
    if (Test-Win32Error $_ @(112, 39)) {
        Stop-Update 1 ($T.disk_full_fmt -f ([System.IO.Path]::GetPathRoot($InstallDir))) -Untouched
    }
    Stop-Update 1 ($T.prepare_failed_fmt -f $_.Exception.GetBaseException().Message) -Untouched
}
if (-not $ok) {
    Stop-Update 1 $T.download_corrupt -Untouched
}

# ============ 解除 Windows 安全限制 ============
Write-Host $T.removing_security_restrictions
Get-ChildItem -LiteralPath $newDir -Recurse -Force | Unblock-File -ErrorAction SilentlyContinue

# ============ 確認關閉並帶過舊檔 ============
Close-OpenAver $InstallDir

$items = @(Get-SwapItems $newDir)
try {
    $appDir = Join-Path $InstallDir 'app'
    if ((Test-Path -LiteralPath $appDir) -and (Test-IsLink $appDir)) {
        Stop-Update 1 ($T.link_blocked_fmt -f $appDir) -Untouched
    }
    foreach ($rel in $items) {
        $live = Join-Path $InstallDir $rel
        if (-not (Test-Path -LiteralPath $live)) { continue }
        if (Test-IsLink $live) {
            Stop-Update 1 ($T.link_blocked_fmt -f $live) -Untouched
        }
        $liveIsDir = [System.IO.Directory]::Exists($live)
        $newIsDir = [System.IO.Directory]::Exists((Join-Path $newDir $rel))
        if ($liveIsDir -ne $newIsDir) {
            Stop-Update 1 ($T.carry_failed_fmt -f $live) -Untouched
        }
        if ($rel.StartsWith('app\', [System.StringComparison]::OrdinalIgnoreCase) -and $liveIsDir) {
            $hit = Find-Link $live
            if ($hit) {
                Stop-Update 1 ($T.link_blocked_fmt -f $hit) -Untouched
            }
        }
    }
    foreach ($rel in $items) {
        $live = Join-Path $InstallDir $rel
        if ($rel.StartsWith('app\', [System.StringComparison]::OrdinalIgnoreCase) -and [System.IO.Directory]::Exists($live)) {
            Copy-UserExtras $live (Join-Path $newDir $rel)
        }
    }
} catch {
    if (Test-Win32Error $_ @(112, 39)) {
        Stop-Update 1 ($T.disk_full_fmt -f ([System.IO.Path]::GetPathRoot($InstallDir))) -Untouched
    }
    Stop-Update 1 ($T.carry_failed_fmt -f $_.Exception.GetBaseException().Message) -Untouched
}

# ============ 寫指標、換位、補教學檔、完成 ============
try {
    Write-Pointer $InstallDir
} catch {
    Stop-Update 1 ($T.prepare_failed_fmt -f $_.Exception.GetBaseException().Message) -Untouched
}
$added = New-Object System.Collections.ArrayList
Write-Host $T.swapping
try {
    Invoke-Swap $InstallDir $items $added
    Copy-MissingGuides (Join-Path $newDir '教學檔案') (Join-Path $InstallDir '教學檔案')
    $oldDir = Join-Path $upDir 'old'
    $doneDir = Get-TrashDir $InstallDir
    Move-WithRetry $oldDir $doneDir   # commit
} catch {
    $why = $_.Exception.GetBaseException().Message
    try {
        Restore-Old $InstallDir $added
    } catch {
        Stop-Update 1 ($T.restore_failed_fmt -f $_.Exception.GetBaseException().Message)
    }
    Remove-Pointer $InstallDir
    Stop-Update 1 ($T.swap_failed_restored_fmt -f $why)
}
Remove-Pointer $InstallDir
Clear-UpTemp $InstallDir
$Lock.Close()
$Lock = $null

# ============ WebView2 Runtime（缺它必開不了）============
if (-not (Test-WebView2)) {
    Write-Host ""
    Write-Host $T.webview2_installing -ForegroundColor Yellow
    if ((Install-WebView2) -and (Test-WebView2)) {
        Write-Host $T.webview2_install_success -ForegroundColor Green
    } else {
        Write-Host ""
        Write-Host $T.webview2_install_incomplete_header -ForegroundColor Green
        Write-Host $T.webview2_manual_required -ForegroundColor Yellow
        Write-Host $T.webview2_manual_instruction -ForegroundColor Yellow
        Write-Host "   https://go.microsoft.com/fwlink/p/?LinkId=2124703" -ForegroundColor Cyan
        Write-Host $T.webview2_after_install_instruction -ForegroundColor Yellow
    }
}

# ============ 建立桌面捷徑 ============
try {
    $Desktop = [Environment]::GetFolderPath("Desktop")
    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut("$Desktop\OpenAver.lnk")
    $Shortcut.TargetPath = "$InstallDir\OpenAver.bat"
    $Shortcut.WorkingDirectory = $InstallDir
    $Shortcut.Description = "OpenAver"
    $Shortcut.IconLocation = "$InstallDir\app\web\static\openaver.ico,0"
    $Shortcut.Save()
    Write-Host $T.desktop_shortcut_created
} catch {
    Write-Host $T.desktop_shortcut_failed -ForegroundColor Yellow
}

# ============ 完成 ============
Write-Host ""
Write-Host $T.install_complete -ForegroundColor Green
Write-Host ""
Write-Host $T.launch_instructions_header
Write-Host $T.launch_instruction_1
Write-Host ($T.launch_instruction_2_fmt -f $InstallDir)
Write-Host ""
Exit-WithPause 0
