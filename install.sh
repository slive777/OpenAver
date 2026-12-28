#!/bin/bash
set -e

REPO="slive777/OpenAver"
INSTALL_DIR="$HOME/OpenAver"

# ============ 語言判定與訊息表（CD-145b-8b／CD-145b-17）============
detect_installer_lang() {
    # CD-145b-8b：環境變數覆寫優先於系統語言，值不合法就忽略、退回系統判定。
    # 先用 tr 正規化成小寫再比對（bash 3.2 相容，禁用 bash 4 大小寫展開），
    # 讓 EN／Zh-TW 等與 PowerShell -in（大小寫不敏感）行為一致；回傳訊息表用的正規大小寫。
    local _override
    _override=$(printf '%s' "${OPENAVER_INSTALL_LANG:-}" | tr '[:upper:]' '[:lower:]')
    case "$_override" in
        zh-tw) echo "zh-TW"; return ;;
        zh-cn) echo "zh-CN"; return ;;
        ja)    echo "ja"; return ;;
        en)    echo "en"; return ;;
    esac

    local _lc="${LC_ALL:-$LANG}"
    case "$_lc" in
        zh_TW*|zh_HK*|zh_MO*) echo "zh-TW" ;;
        zh_CN*|zh_SG*)        echo "zh-CN" ;;
        ja*)                   echo "ja" ;;
        *)                      echo "en" ;;
    esac
}

LANG_KEY="$(detect_installer_lang)"

t() {
    case "${LANG_KEY}:$1" in
        zh-TW:title_banner) echo "   OpenAver 安裝程式" ;;
        zh-CN:title_banner) echo "   OpenAver 安装程序" ;;
        ja:title_banner) echo "   OpenAver インストーラー" ;;
        en:title_banner) echo "   OpenAver Installer" ;;

        zh-TW:unsupported_os) echo "❌ 此腳本僅支援 macOS 與 Linux" ;;
        zh-CN:unsupported_os) echo "❌ 此脚本仅支持 macOS 与 Linux" ;;
        ja:unsupported_os) echo "❌ このスクリプトは macOS と Linux のみ対応しています" ;;
        en:unsupported_os) echo "❌ This script only supports macOS and Linux" ;;

        zh-TW:install_usage) echo "用法：bash install.sh [--version vX.Y.Z] [--yes] [--update]" ;;
        zh-CN:install_usage) echo "用法：bash install.sh [--version vX.Y.Z] [--yes] [--update]" ;;
        ja:install_usage) echo "使い方：bash install.sh [--version vX.Y.Z] [--yes] [--update]" ;;
        en:install_usage) echo "Usage: bash install.sh [--version vX.Y.Z] [--yes] [--update]" ;;

        zh-TW:arch_unsupported_fmt) echo "❌ 不支援的架構：%s" ;;
        zh-CN:arch_unsupported_fmt) echo "❌ 不支持的架构：%s" ;;
        ja:arch_unsupported_fmt) echo "❌ 未対応のアーキテクチャ：%s" ;;
        en:arch_unsupported_fmt) echo "❌ Unsupported architecture: %s" ;;

        zh-TW:libc_musl_unsupported) echo "❌ 不支援 musl（例如 Alpine）；請使用 glibc 發行版" ;;
        zh-CN:libc_musl_unsupported) echo "❌ 不支持 musl（例如 Alpine）；请使用 glibc 发行版" ;;
        ja:libc_musl_unsupported) echo "❌ musl は未対応です（Alpine など）。glibc ディストリビューションを使ってください" ;;
        en:libc_musl_unsupported) echo "❌ musl is not supported (e.g. Alpine); please use a glibc-based distro" ;;

        zh-TW:glibc_too_old_fmt) echo "❌ glibc 版本過舊（偵測到 %s，需要 %s 以上）" ;;
        zh-CN:glibc_too_old_fmt) echo "❌ glibc 版本过旧（检测到 %s，需要 %s 以上）" ;;
        ja:glibc_too_old_fmt) echo "❌ glibc が古すぎます（検出 %s、必要 %s 以上）" ;;
        en:glibc_too_old_fmt) echo "❌ glibc is too old (detected %s, need %s or newer)" ;;

        zh-TW:glibc_unknown) echo "❌ 無法判定 glibc 版本" ;;
        zh-CN:glibc_unknown) echo "❌ 无法判定 glibc 版本" ;;
        ja:glibc_unknown) echo "❌ glibc バージョンを判定できません" ;;
        en:glibc_unknown) echo "❌ Could not determine the glibc version" ;;

        zh-TW:root_reminder) echo "⚠️  目前以 root 執行；之後寫出的 NFO、封面，你自己的帳號可能改不動，建議改用一般使用者帳號" ;;
        zh-CN:root_reminder) echo "⚠️  当前以 root 执行；之后写出的 NFO、封面，你自己的帐号可能改不动，建议改用普通用户帐号" ;;
        ja:root_reminder) echo "⚠️  root で実行中です。今後書き出される NFO やカバー画像を、ご自身のアカウントでは変更できなくなる場合があります。一般ユーザーでの実行を推奨します" ;;
        en:root_reminder) echo "⚠️  Running as root; NFO files and covers written later may not be editable by your own account. A normal user account is recommended" ;;

        zh-TW:no_linux_asset_fmt) echo "❌ 這個版本（%s）沒有 Linux 版" ;;
        zh-CN:no_linux_asset_fmt) echo "❌ 这个版本（%s）没有 Linux 版" ;;
        ja:no_linux_asset_fmt) echo "❌ このバージョン（%s）には Linux 版がありません" ;;
        en:no_linux_asset_fmt) echo "❌ This version (%s) has no Linux build" ;;

        zh-TW:tarball_not_found_fmt) echo "❌ 找不到壓縮檔：%s" ;;
        zh-CN:tarball_not_found_fmt) echo "❌ 找不到压缩包：%s" ;;
        ja:tarball_not_found_fmt) echo "❌ アーカイブが見つかりません：%s" ;;
        en:tarball_not_found_fmt) echo "❌ Tarball not found: %s" ;;

        zh-TW:update_not_installed) echo "❌ 這台機器還沒有安裝 OpenAver，沒有動任何檔案。請直接執行安裝指令" ;;
        zh-CN:update_not_installed) echo "❌ 这台机器还没有安装 OpenAver，没有改动任何文件。请直接运行安装命令" ;;
        ja:update_not_installed) echo "❌ このマシンには OpenAver がインストールされていません。ファイルは一切触っていません。インストールコマンドを直接実行してください" ;;
        en:update_not_installed) echo "❌ OpenAver is not installed on this machine; no files were touched. Run the install command instead" ;;

        zh-TW:already_latest_fmt) echo "已是最新版本（%s），沒有需要更新的" ;;
        zh-CN:already_latest_fmt) echo "已是最新版本（%s），没有需要更新的" ;;
        ja:already_latest_fmt) echo "すでに最新バージョン（%s）です。更新するものはありません" ;;
        en:already_latest_fmt) echo "Already up to date (%s); nothing to update" ;;

        zh-TW:update_stop_failed) echo "❌ 無法停止目前執行中的 OpenAver，升級沒有進行，也沒有動任何檔案" ;;
        zh-CN:update_stop_failed) echo "❌ 无法停止当前运行的 OpenAver，升级没有进行，也没有改动任何文件" ;;
        ja:update_stop_failed) echo "❌ 実行中の OpenAver を停止できませんでした。アップグレードは行われず、ファイルも変更していません" ;;
        en:update_stop_failed) echo "❌ Could not stop the running OpenAver; the upgrade did not proceed and no files were changed" ;;

        zh-TW:upgrade_rolled_back) echo "❌ 這次沒有完成，已還原成這次之前的版本與服務狀態。原因請看上面的訊息，或 ~/OpenAver/logs/server.log" ;;
        zh-CN:upgrade_rolled_back) echo "❌ 这次没有完成，已还原成这次之前的版本与服务状态。原因请看上面的信息，或 ~/OpenAver/logs/server.log" ;;
        ja:upgrade_rolled_back) echo "❌ 今回は完了せず、以前のバージョンとサービス状態に戻しました。原因は上のメッセージか ~/OpenAver/logs/server.log を確認してください" ;;
        en:upgrade_rolled_back) echo "❌ This run did not finish; the previous version and service state were restored. See the messages above or ~/OpenAver/logs/server.log for the cause" ;;

        zh-TW:rollback_incomplete_fmt) echo "❌ 還原沒有完全成功。請檢查 %s，舊版的檔案可能還在其中的 .prev 或 .old-install 資料夾裡，請先不要刪除，處理好之後再重新執行安裝指令" ;;
        zh-CN:rollback_incomplete_fmt) echo "❌ 还原没有完全成功。请检查 %s，旧版的文件可能还在其中的 .prev 或 .old-install 文件夹里，请先不要删除，处理好之后再重新运行安装命令" ;;
        ja:rollback_incomplete_fmt) echo "❌ 元に戻す処理が完全には成功しませんでした。%s を確認してください。古いバージョンのファイルがその中の .prev または .old-install フォルダーに残っている可能性があります。削除せず、対処してからインストールコマンドを再実行してください" ;;
        en:rollback_incomplete_fmt) echo "❌ The restore did not fully succeed. Check %s: the old version's files may still be in its .prev or .old-install folder - do not delete it, fix things up, then rerun the install command" ;;

        zh-TW:leftover_notice_fmt) echo "提示：~/OpenAver/ 裡有上次升級的殘留（%s），安裝程式不會動它們，確認沒問題可自行刪除" ;;
        zh-CN:leftover_notice_fmt) echo "提示：~/OpenAver/ 里有上次升级的残留（%s），安装程序不会动它们，确认没问题可自行删除" ;;
        ja:leftover_notice_fmt) echo "ヒント：~/OpenAver/ に前回のアップグレードの残骸があります（%s）。インストーラーは触りません。問題がなければご自身で削除してください" ;;
        en:leftover_notice_fmt) echo "Note: ~/OpenAver/ holds leftovers from a previous upgrade (%s). The installer leaves them alone - delete them yourself once you have confirmed everything works" ;;

        zh-TW:swapping_notice) echo "正在換版，約需一分鐘，請勿中斷" ;;
        zh-CN:swapping_notice) echo "正在换版，约需一分钟，请勿中断" ;;
        ja:swapping_notice) echo "バージョンを切り替えています。約 1 分かかります。中断しないでください" ;;
        en:swapping_notice) echo "Switching versions, this takes about a minute. Please do not interrupt" ;;

        zh-TW:retrofit_pre_layout) echo "❌ 這是 0.16 以前的舊安裝，資料夾還沒升級成新版的資料版面，沒有動任何檔案。請先用原本的手動安裝方式把 OpenAver 更新到 0.16 以後並啟動一次，再執行這行改裝" ;;
        zh-CN:retrofit_pre_layout) echo "❌ 这是 0.16 以前的旧安装，文件夹还没升级成新版的数据布局，没有改动任何文件。请先用原本的手动安装方式把 OpenAver 更新到 0.16 以后并启动一次，再运行这行改装" ;;
        ja:retrofit_pre_layout) echo "❌ 0.16 より前の古いインストールで、フォルダーがまだ新しいデータ配置になっていません。ファイルは一切触っていません。先に従来の手動インストール方法で OpenAver を 0.16 以降に更新して一度起動してから、この切り替えコマンドを実行してください" ;;
        en:retrofit_pre_layout) echo "❌ This is a pre-0.16 install whose folder has not been upgraded to the new data layout; no files were touched. First update OpenAver to 0.16 or later with your original manual method and start it once, then run this switch command again" ;;

        zh-TW:already_latest_idle) echo "OpenAver 目前沒在執行：要開機自動啟動請執行 openaver autostart on，現在啟動請執行 openaver start" ;;
        zh-CN:already_latest_idle) echo "OpenAver 当前没在运行：要开机自动启动请运行 openaver autostart on，现在启动请运行 openaver start" ;;
        ja:already_latest_idle) echo "OpenAver は現在実行されていません。起動時に自動起動するには openaver autostart on、今すぐ起動するには openaver start を実行してください" ;;
        en:already_latest_idle) echo "OpenAver is not running: run openaver autostart on to start it on boot, or openaver start to start it now" ;;

        zh-TW:download_failed) echo "❌ 下載失敗" ;;
        zh-CN:download_failed) echo "❌ 下载失败" ;;
        ja:download_failed) echo "❌ ダウンロードに失敗しました" ;;
        en:download_failed) echo "❌ Download failed" ;;

        zh-TW:archive_invalid) echo "❌ 壓縮檔內容無效" ;;
        zh-CN:archive_invalid) echo "❌ 压缩包内容无效" ;;
        ja:archive_invalid) echo "❌ アーカイブの内容が無効です" ;;
        en:archive_invalid) echo "❌ Archive contents are invalid" ;;

        zh-TW:verify_failed) echo "❌ 安裝包自檢失敗" ;;
        zh-CN:verify_failed) echo "❌ 安装包自检失败" ;;
        ja:verify_failed) echo "❌ パッケージの自己検査に失敗しました" ;;
        en:verify_failed) echo "❌ Package self-check failed" ;;

        zh-TW:place_failed_fmt) echo "❌ 無法就位：%s" ;;
        zh-CN:place_failed_fmt) echo "❌ 无法就位：%s" ;;
        ja:place_failed_fmt) echo "❌ 配置に失敗しました：%s" ;;
        en:place_failed_fmt) echo "❌ Failed to place: %s" ;;

        zh-TW:retrofit_notice_fmt) echo "偵測到舊的手動安裝。output/ 保留（片庫與設定不會丟）；venv/ 與其他舊程式檔會搬到 ~/OpenAver/%s/，你自己放的檔不動；之後改用內附的 Python 執行。" ;;
        zh-CN:retrofit_notice_fmt) echo "检测到旧的手动安装。output/ 保留（片库与设置不会丢）；venv/ 与其他旧程序文件会搬到 ~/OpenAver/%s/，你自己放的文件不动；之后改用内附的 Python 运行。" ;;
        ja:retrofit_notice_fmt) echo "古い手動インストールを検出しました。output/ は保持されます（ライブラリと設定は失われません）。venv/ とその他の古いプログラムファイルは ~/OpenAver/%s/ へ移動します。ご自身で置いたファイルには触りません。今後は同梱の Python で動作します。" ;;
        en:retrofit_notice_fmt) echo "An old manual install was detected. output/ is kept (your library and settings are not lost); venv/ and other old program files will be moved to ~/OpenAver/%s/ and files you put there yourself are left alone. It will then run on the bundled Python." ;;

        zh-TW:retrofit_confirm_prompt) echo "要繼續改裝嗎？(y/N) " ;;
        zh-CN:retrofit_confirm_prompt) echo "要继续改装吗？(y/N) " ;;
        ja:retrofit_confirm_prompt) echo "続行して切り替えますか？(y/N) " ;;
        en:retrofit_confirm_prompt) echo "Continue with the switch? (y/N) " ;;

        zh-TW:retrofit_needs_yes) echo "❌ 偵測到舊的手動安裝，需要你確認才能改裝，但目前沒有終端機可以詢問，沒有動任何檔案。要同意的話，請加上環境變數 OPENAVER_YES=1（或參數 --yes）重新執行" ;;
        zh-CN:retrofit_needs_yes) echo "❌ 检测到旧的手动安装，需要你确认才能改装，但当前没有终端可以询问，没有改动任何文件。如同意，请加上环境变量 OPENAVER_YES=1（或参数 --yes）重新运行" ;;
        ja:retrofit_needs_yes) echo "❌ 古い手動インストールを検出しました。切り替えには確認が必要ですが、端末がなく確認できないため、ファイルは一切触っていません。同意する場合は環境変数 OPENAVER_YES=1（または --yes）を付けて再実行してください" ;;
        en:retrofit_needs_yes) echo "❌ An old manual install was detected and switching needs your confirmation, but there is no terminal to ask on; no files were touched. To agree, rerun with OPENAVER_YES=1 (or --yes)" ;;

        zh-TW:retrofit_done_fmt) echo "舊的程式檔都在 ~/OpenAver/%s/，確認沒問題可自行刪除" ;;
        zh-CN:retrofit_done_fmt) echo "旧的程序文件都在 ~/OpenAver/%s/，确认没问题可自行删除" ;;
        ja:retrofit_done_fmt) echo "古いプログラムファイルは ~/OpenAver/%s/ にあります。問題がなければご自身で削除してください" ;;
        en:retrofit_done_fmt) echo "Old program files are in ~/OpenAver/%s/ - delete them yourself once you have confirmed everything works" ;;

        zh-TW:archive_member_unexpected_fmt) echo "❌ 壓縮檔含有不該有的項目：%s" ;;
        zh-CN:archive_member_unexpected_fmt) echo "❌ 压缩包含有不该有的项目：%s" ;;
        ja:archive_member_unexpected_fmt) echo "❌ アーカイブに想定外の項目が含まれています：%s" ;;
        en:archive_member_unexpected_fmt) echo "❌ Archive contains an unexpected entry: %s" ;;

        zh-TW:extract_failed) echo "❌ 解壓縮失敗（可能是磁碟空間不足）" ;;
        zh-CN:extract_failed) echo "❌ 解压缩失败（可能是磁盘空间不足）" ;;
        ja:extract_failed) echo "❌ 展開に失敗しました（ディスク容量不足の可能性があります）" ;;
        en:extract_failed) echo "❌ Extraction failed (the disk may be full)" ;;

        zh-TW:running_foreign_no_tty) echo "❌ 偵測到舊的 OpenAver 服務還在執行，沒有終端機可以等你關閉。請先關閉它再重新執行安裝指令，沒有動任何檔案" ;;
        zh-CN:running_foreign_no_tty) echo "❌ 检测到旧的 OpenAver 服务仍在运行，没有终端可以等你关闭。请先关闭它再重新运行安装命令，没有改动任何文件" ;;
        ja:running_foreign_no_tty) echo "❌ 古い OpenAver サービスが実行中です。端末がなく待機できません。先に停止してからインストールコマンドを再実行してください。ファイルは一切触っていません" ;;
        en:running_foreign_no_tty) echo "❌ An old OpenAver service is still running and there is no terminal to wait on. Stop it first, then rerun the install command; no files were touched" ;;

        zh-TW:local_bin_exists_fmt) echo "⚠️  ~/.local/bin/openaver 已存在且不是符號連結，略過：%s" ;;
        zh-CN:local_bin_exists_fmt) echo "⚠️  ~/.local/bin/openaver 已存在且不是符号链接，跳过：%s" ;;
        ja:local_bin_exists_fmt) echo "⚠️  ~/.local/bin/openaver が既にありシンボリックリンクではないためスキップ：%s" ;;
        en:local_bin_exists_fmt) echo "⚠️  ~/.local/bin/openaver already exists and is not a symlink, skipping: %s" ;;

        zh-TW:local_bin_path_hint) echo "提示：請把 ~/.local/bin 加入 PATH" ;;
        zh-CN:local_bin_path_hint) echo "提示：请把 ~/.local/bin 加入 PATH" ;;
        ja:local_bin_path_hint) echo "ヒント：~/.local/bin を PATH に追加してください" ;;
        en:local_bin_path_hint) echo "Hint: add ~/.local/bin to your PATH" ;;

        zh-TW:ask_autostart) echo "要設定開機自動啟動嗎？(Y/n) " ;;
        zh-CN:ask_autostart) echo "要设置开机自动启动吗？(Y/n) " ;;
        ja:ask_autostart) echo "起動時に自動起動しますか？(Y/n) " ;;
        en:ask_autostart) echo "Enable start on boot? (Y/n) " ;;

        zh-TW:no_tty_default) echo "沒有終端機，預設開啟自動啟動" ;;
        zh-CN:no_tty_default) echo "没有终端机，默认开启自动启动" ;;
        ja:no_tty_default) echo "端末がないため、自動起動を既定で有効にします" ;;
        en:no_tty_default) echo "No terminal available; enabling autostart by default" ;;

        zh-TW:apple_silicon_only) echo "❌ 目前僅支援 Apple Silicon (M1/M2/M3/M4)" ;;
        zh-CN:apple_silicon_only) echo "❌ 目前仅支持 Apple Silicon (M1/M2/M3/M4)" ;;
        ja:apple_silicon_only) echo "❌ 現在は Apple Silicon (M1/M2/M3/M4) のみ対応しています" ;;
        en:apple_silicon_only) echo "❌ Currently only Apple Silicon (M1/M2/M3/M4) is supported" ;;

        zh-TW:detected_arch_fmt) echo "   偵測到架構: %s" ;;
        zh-CN:detected_arch_fmt) echo "   检测到的架构: %s" ;;
        ja:detected_arch_fmt) echo "   検出したアーキテクチャ: %s" ;;
        en:detected_arch_fmt) echo "   Detected architecture: %s" ;;

        zh-TW:app_running_warning) echo "⚠️  OpenAver 目前正在執行，無法覆蓋安裝。" ;;
        zh-CN:app_running_warning) echo "⚠️  OpenAver 当前正在运行，无法覆盖安装。" ;;
        ja:app_running_warning) echo "⚠️  OpenAver が実行中のため、上書きインストールできません。" ;;
        en:app_running_warning) echo "⚠️  OpenAver is currently running, cannot overwrite the installation." ;;

        zh-TW:app_running_close_continue_prompt) echo "   請關閉 OpenAver 後，按 Enter 繼續（或輸入 q 取消）" ;;
        zh-CN:app_running_close_continue_prompt) echo "   请关闭 OpenAver 后，按 Enter 继续（或输入 q 取消）" ;;
        ja:app_running_close_continue_prompt) echo "   OpenAver を終了してから Enter キーを押して続行してください（キャンセルする場合は q を入力）" ;;
        en:app_running_close_continue_prompt) echo "   Please close OpenAver, then press Enter to continue (or type q to cancel)" ;;

        zh-TW:install_cancelled) echo "取消安裝" ;;
        zh-CN:install_cancelled) echo "取消安装" ;;
        ja:install_cancelled) echo "インストールをキャンセルしました" ;;
        en:install_cancelled) echo "Installation cancelled" ;;

        zh-TW:checking_latest_version) echo "🔍 查詢最新版本..." ;;
        zh-CN:checking_latest_version) echo "🔍 正在查询最新版本..." ;;
        ja:checking_latest_version) echo "🔍 最新バージョンを確認中..." ;;
        en:checking_latest_version) echo "🔍 Checking for the latest version..." ;;

        zh-TW:github_connect_failed) echo "❌ 無法連線到 GitHub，請檢查網路" ;;
        zh-CN:github_connect_failed) echo "❌ 无法连接到 GitHub，请检查网络" ;;
        ja:github_connect_failed) echo "❌ GitHub に接続できません。ネットワークを確認してください" ;;
        en:github_connect_failed) echo "❌ Could not connect to GitHub, please check your network connection" ;;

        zh-TW:download_link_not_found) echo "❌ 找不到 macOS 下載連結" ;;
        zh-CN:download_link_not_found) echo "❌ 找不到 macOS 下载链接" ;;
        ja:download_link_not_found) echo "❌ macOS 用のダウンロードリンクが見つかりません" ;;
        en:download_link_not_found) echo "❌ Could not find the macOS download link" ;;

        zh-TW:latest_version_fmt) echo "   最新版本: %s" ;;
        zh-CN:latest_version_fmt) echo "   最新版本: %s" ;;
        ja:latest_version_fmt) echo "   最新バージョン: %s" ;;
        en:latest_version_fmt) echo "   Latest version: %s" ;;

        zh-TW:existing_install_detected_fmt) echo "⚠️  已偵測到現有安裝: %s" ;;
        zh-CN:existing_install_detected_fmt) echo "⚠️  检测到已存在的安装: %s" ;;
        ja:existing_install_detected_fmt) echo "⚠️  既存のインストールを検出しました: %s" ;;
        en:existing_install_detected_fmt) echo "⚠️  Existing installation detected: %s" ;;

        zh-TW:overwrite_confirm_prompt) echo "   是否覆蓋安裝？(y/N) " ;;
        zh-CN:overwrite_confirm_prompt) echo "   是否覆盖安装？(y/N) " ;;
        ja:overwrite_confirm_prompt) echo "   上書きインストールしますか？(y/N) " ;;
        en:overwrite_confirm_prompt) echo "   Overwrite the existing installation? (y/N) " ;;

        zh-TW:downloading_fmt) echo "📦 下載 %s..." ;;
        zh-CN:downloading_fmt) echo "📦 正在下载 %s..." ;;
        ja:downloading_fmt) echo "📦 %s をダウンロード中..." ;;
        en:downloading_fmt) echo "📦 Downloading %s..." ;;

        zh-TW:installing_to_fmt) echo "📂 安裝到 %s..." ;;
        zh-CN:installing_to_fmt) echo "📂 正在安装到 %s..." ;;
        ja:installing_to_fmt) echo "📂 %s にインストール中..." ;;
        en:installing_to_fmt) echo "📂 Installing to %s..." ;;

        zh-TW:removing_security_restrictions) echo "🔓 移除 macOS 安全限制..." ;;
        zh-CN:removing_security_restrictions) echo "🔓 正在移除 macOS 安全限制..." ;;
        ja:removing_security_restrictions) echo "🔓 macOS のセキュリティ制限を解除中..." ;;
        en:removing_security_restrictions) echo "🔓 Removing macOS security restrictions..." ;;

        zh-TW:install_complete) echo "✅ 安裝完成！" ;;
        zh-CN:install_complete) echo "✅ 安装完成！" ;;
        ja:install_complete) echo "✅ インストールが完了しました！" ;;
        en:install_complete) echo "✅ Installation complete!" ;;

        zh-TW:launch_instructions_header) echo "   啟動方式：" ;;
        zh-CN:launch_instructions_header) echo "   启动方式：" ;;
        ja:launch_instructions_header) echo "   起動方法：" ;;
        en:launch_instructions_header) echo "   How to launch:" ;;

        zh-TW:launch_instruction_1) echo "   1. 雙擊 %s/OpenAver.app" ;;
        zh-CN:launch_instruction_1) echo "   1. 双击 %s/OpenAver.app" ;;
        ja:launch_instruction_1) echo "   1. %s/OpenAver.app をダブルクリック" ;;
        en:launch_instruction_1) echo "   1. Double-click %s/OpenAver.app" ;;

        zh-TW:launch_instruction_1_legacy) echo "   1. 雙擊 %s/OpenAver.command" ;;
        zh-CN:launch_instruction_1_legacy) echo "   1. 双击 %s/OpenAver.command" ;;
        ja:launch_instruction_1_legacy) echo "   1. %s/OpenAver.command をダブルクリック" ;;
        en:launch_instruction_1_legacy) echo "   1. Double-click %s/OpenAver.command" ;;

        zh-TW:launch_instruction_2) echo "   2. 遇到問題可雙擊 %s/OpenAver_Debug.command 查看記錄" ;;
        zh-CN:launch_instruction_2) echo "   2. 遇到问题可双击 %s/OpenAver_Debug.command 查看记录" ;;
        ja:launch_instruction_2) echo "   2. 問題が発生した場合は %s/OpenAver_Debug.command をダブルクリックしてログを確認" ;;
        en:launch_instruction_2) echo "   2. If you encounter a problem, double-click %s/OpenAver_Debug.command to view the log" ;;

        zh-TW:target_invalid_fmt) echo "❌ 這個資料夾不是 OpenAver，沒有做任何變動：%s\n   請打開你平常用的 OpenAver，再按一次更新。" ;;
        zh-CN:target_invalid_fmt) echo "❌ 这个文件夹不是 OpenAver，没有做任何改动：%s\n   请打开你平时用的 OpenAver，再按一次更新。" ;;
        ja:target_invalid_fmt) echo "❌ このフォルダーは OpenAver ではないため、何も変更していません：%s\n   いつも使っている OpenAver を開いて、もう一度「更新」を押してください。" ;;
        en:target_invalid_fmt) echo "❌ This folder is not an OpenAver install, nothing was changed: %s\n   Open the OpenAver you normally use and click Update again." ;;

        zh-TW:update_already_running) echo "⚠️  已經有一個更新視窗正在處理這個 OpenAver，這個視窗不會做任何事。請到那個視窗查看。" ;;
        zh-CN:update_already_running) echo "⚠️  已经有一个更新窗口正在处理这个 OpenAver，这个窗口不会做任何事。请到那个窗口查看。" ;;
        ja:update_already_running) echo "⚠️  別の更新ウィンドウがこの OpenAver を処理中です。このウィンドウは何もしません。そちらのウィンドウを確認してください。" ;;
        en:update_already_running) echo "⚠️  Another update window is already working on this OpenAver. This window will not do anything. Please check the other window." ;;

        zh-TW:restoring_previous) echo "🔁 上次的更新沒有做完，先換回原本的版本..." ;;
        zh-CN:restoring_previous) echo "🔁 上次的更新没有做完，先换回原来的版本..." ;;
        ja:restoring_previous) echo "🔁 前回の更新が完了していないため、先に元のバージョンに戻します..." ;;
        en:restoring_previous) echo "🔁 The last update did not finish. Putting the previous version back first..." ;;

        zh-TW:restore_done) echo "   ✅ 已換回原本的版本" ;;
        zh-CN:restore_done) echo "   ✅ 已换回原来的版本" ;;
        ja:restore_done) echo "   ✅ 元のバージョンに戻しました" ;;
        en:restore_done) echo "   ✅ The previous version is back" ;;

        zh-TW:restore_failed_fmt) echo "❌ 換回原本的版本沒有成功：%s\n   OpenAver 暫時可能打不開，片庫和設定沒有被動到。\n   請關掉開著 OpenAver 資料夾的視窗或重新開機，再執行一次安裝。\n   請不要刪掉裡面的 .up 資料夾。" ;;
        zh-CN:restore_failed_fmt) echo "❌ 换回原来的版本没有成功：%s\n   OpenAver 暂时可能打不开，片库和设置没有被改动。\n   请关掉打开着 OpenAver 文件夹的窗口或重启电脑，再运行一次安装。\n   请不要删掉里面的 .up 文件夹。" ;;
        ja:restore_failed_fmt) echo "❌ 元のバージョンに戻せませんでした：%s\n   OpenAver は一時的に起動できない可能性があります。ライブラリと設定は変更されていません。\n   OpenAver フォルダーを開いているウィンドウを閉じるか PC を再起動して、もう一度インストーラーを実行してください。\n   中にある .up フォルダーは削除しないでください。" ;;
        en:restore_failed_fmt) echo "❌ Could not put the previous version back: %s\n   OpenAver may not open for now. Your library and settings were not touched.\n   Close any windows showing the OpenAver folder, or restart your PC, then run the installer again.\n   Do not delete the .up folder inside it." ;;

        zh-TW:rate_limited) echo "❌ GitHub 暫時限制查詢，請過一陣子再試。" ;;
        zh-CN:rate_limited) echo "❌ GitHub 暂时限制查询，请过一阵子再试。" ;;
        ja:rate_limited) echo "❌ GitHub が一時的に問い合わせを制限しています。しばらくしてからもう一度お試しください。" ;;
        en:rate_limited) echo "❌ GitHub is temporarily limiting requests. Please try again later." ;;

        zh-TW:mac_download_failed) echo "❌ 下載中斷了。請確認網路後再執行一次。" ;;
        zh-CN:mac_download_failed) echo "❌ 下载中断了。请确认网络后再运行一次。" ;;
        ja:mac_download_failed) echo "❌ ダウンロードが中断されました。ネットワークを確認して、もう一度実行してください。" ;;
        en:mac_download_failed) echo "❌ The download was interrupted. Check your network and run the installer again." ;;

        zh-TW:download_corrupt) echo "❌ 下載到的檔案不完整或已損壞。請再執行一次。" ;;
        zh-CN:download_corrupt) echo "❌ 下载到的文件不完整或已损坏。请再运行一次。" ;;
        ja:download_corrupt) echo "❌ ダウンロードしたファイルが不完全か破損しています。もう一度実行してください。" ;;
        en:download_corrupt) echo "❌ The downloaded file is incomplete or damaged. Please run the installer again." ;;

        zh-TW:disk_full_fmt) echo "❌ %s 磁碟空間不足。請清出至少 500 MB，再執行一次。" ;;
        zh-CN:disk_full_fmt) echo "❌ %s 磁盘空间不足。请清出至少 500 MB，再运行一次。" ;;
        ja:disk_full_fmt) echo "❌ %s の空き容量が足りません。500 MB 以上空けてから、もう一度実行してください。" ;;
        en:disk_full_fmt) echo "❌ Not enough disk space on %s. Free at least 500 MB and run the installer again." ;;

        zh-TW:prepare_failed_fmt) echo "❌ 準備新版時發生錯誤：%s\n   請關掉開著 OpenAver 資料夾的視窗，再執行一次。" ;;
        zh-CN:prepare_failed_fmt) echo "❌ 准备新版时发生错误：%s\n   请关掉打开着 OpenAver 文件夹的窗口，再运行一次。" ;;
        ja:prepare_failed_fmt) echo "❌ 新しいバージョンの準備中にエラーが発生しました：%s\n   OpenAver フォルダーを開いているウィンドウを閉じて、もう一度実行してください。" ;;
        en:prepare_failed_fmt) echo "❌ Something went wrong while preparing the new version: %s\n   Close any windows showing the OpenAver folder and run the installer again." ;;

        zh-TW:carry_failed_fmt) echo "❌ 資料夾裡有檔案複製不了：%s\n   請關掉正在使用它的程式，再執行一次。" ;;
        zh-CN:carry_failed_fmt) echo "❌ 文件夹里有文件复制不了：%s\n   请关掉正在使用它的程序，再运行一次。" ;;
        ja:carry_failed_fmt) echo "❌ フォルダー内のファイルをコピーできません：%s\n   そのファイルを使っているプログラムを閉じて、もう一度実行してください。" ;;
        en:carry_failed_fmt) echo "❌ A file in the folder could not be copied: %s\n   Close the program that is using it and run the installer again." ;;

        zh-TW:link_blocked_fmt) echo "❌ OpenAver 資料夾裡有「符號連結」（symlink）：%s\n   為了避免弄丟東西，這次不更新。請先把這個連結移出 OpenAver 資料夾，再執行一次。" ;;
        zh-CN:link_blocked_fmt) echo "❌ OpenAver 文件夹里有「符号链接」（symlink）：%s\n   为了避免弄丢东西，这次不更新。请先把这个链接移出 OpenAver 文件夹，再运行一次。" ;;
        ja:link_blocked_fmt) echo "❌ OpenAver フォルダー内に「シンボリックリンク」（symlink）があります：%s\n   データを失わないように、今回は更新しません。このリンクを OpenAver フォルダーの外に移してから、もう一度実行してください。" ;;
        en:link_blocked_fmt) echo "❌ There is a symbolic link (symlink) inside the OpenAver folder: %s\n   Nothing was updated, to avoid losing anything. Move the link out of the OpenAver folder and run the installer again." ;;

        zh-TW:mac_swapping) echo "🔄 正在換上新版，請不要關閉這個視窗..." ;;
        zh-CN:mac_swapping) echo "🔄 正在换上新版，请不要关闭这个窗口..." ;;
        ja:mac_swapping) echo "🔄 新しいバージョンに入れ替えています。このウィンドウは閉じないでください..." ;;
        en:mac_swapping) echo "🔄 Switching to the new version. Please do not close this window..." ;;

        zh-TW:swap_failed_restored_fmt) echo "❌ 換上新版時失敗：%s\n   已回到更新前的狀態。請關掉開著 OpenAver 資料夾的視窗，再執行一次。" ;;
        zh-CN:swap_failed_restored_fmt) echo "❌ 换上新版时失败：%s\n   已回到更新前的状态。请关掉打开着 OpenAver 文件夹的窗口，再运行一次。" ;;
        ja:swap_failed_restored_fmt) echo "❌ 新しいバージョンへの入れ替えに失敗しました：%s\n   更新前の状態に戻しました。OpenAver フォルダーを開いているウィンドウを閉じて、もう一度実行してください。" ;;
        en:swap_failed_restored_fmt) echo "❌ Could not switch to the new version: %s\n   Everything is back to how it was. Close any windows showing the OpenAver folder and run the installer again." ;;

        zh-TW:old_untouched) echo "   原本的 OpenAver 沒有被改動。" ;;
        zh-CN:old_untouched) echo "   原来的 OpenAver 没有被改动。" ;;
        ja:old_untouched) echo "   元の OpenAver は変更されていません。" ;;
        en:old_untouched) echo "   Your existing OpenAver was not changed." ;;

        zh-TW:pending_left) echo "   上次的更新沒有做完，OpenAver 現在可能打不開。再執行一次並回答 y，就會恢復。" ;;
        zh-CN:pending_left) echo "   上次的更新没有做完，OpenAver 现在可能打不开。再运行一次并回答 y，就会恢复。" ;;
        ja:pending_left) echo "   前回の更新が完了していないため、OpenAver が起動しない可能性があります。もう一度実行して y と答えると元に戻ります。" ;;
        en:pending_left) echo "   The last update did not finish, so OpenAver may not open right now. Run the installer again and answer y to restore it." ;;

        *) echo "[missing:$1]" ;;
    esac
}

detect_platform() {
    local arch ldd_out ldd_lc ver maj min fmaj fmin raw

    arch="$(uname -m)"
    case "$arch" in
        x86_64|aarch64)
            LINUX_ARCH="$arch"
            ;;
        *)
            printf "$(t arch_unsupported_fmt)\n" "$arch" >&2
            return 1
            ;;
    esac

    if [ "$(getconf LONG_BIT 2>/dev/null)" != "64" ]; then
        printf "$(t arch_unsupported_fmt)\n" "$arch" >&2
        return 1
    fi

    ldd_out="$(ldd --version 2>&1)" || true
    ldd_lc="$(printf '%s' "$ldd_out" | tr '[:upper:]' '[:lower:]')"
    case "$ldd_lc" in
        *musl*)
            echo "$(t libc_musl_unsupported)" >&2
            return 1
            ;;
    esac
    for raw in /lib/ld-musl-*; do
        if [ -e "$raw" ] || [ -L "$raw" ]; then
            echo "$(t libc_musl_unsupported)" >&2
            return 1
        fi
        break
    done

    ver="$(getconf GNU_LIBC_VERSION 2>/dev/null)" || {
        echo "$(t glibc_unknown)" >&2
        return 1
    }
    case "$ver" in
        glibc\ *)
            ver="${ver#glibc }"
            ;;
        *)
            echo "$(t glibc_unknown)" >&2
            return 1
            ;;
    esac
    maj="${ver%%.*}"
    min="${ver#*.}"
    min="${min%%.*}"
    case "$maj" in ''|*[!0-9]*) echo "$(t glibc_unknown)" >&2; return 1 ;; esac
    case "$min" in ''|*[!0-9]*) echo "$(t glibc_unknown)" >&2; return 1 ;; esac
    fmaj="${GLIBC_FLOOR%%.*}"
    fmin="${GLIBC_FLOOR#*.}"
    if [ "$maj" -gt "$fmaj" ]; then
        return 0
    fi
    if [ "$maj" -lt "$fmaj" ]; then
        printf "$(t glibc_too_old_fmt)\n" "$ver" "$GLIBC_FLOOR" >&2
        return 1
    fi
    if [ "$min" -ge "$fmin" ]; then
        return 0
    fi
    printf "$(t glibc_too_old_fmt)\n" "$ver" "$GLIBC_FLOOR" >&2
    return 1
}

_linux_cleanup_stage() {
    if [ -n "${STAGE:-}" ] && [ -d "$STAGE" ]; then
        case "$STAGE" in
            "$INSTALL_DIR"/.stage-*)
                rm -rf "$STAGE"
                ;;
        esac
    fi
    if [ "${INSTALL_DIR_CREATED:-0}" = "1" ]; then
        rmdir "$INSTALL_DIR" 2>/dev/null
    fi
    return 0
}

classify_install() {
    local item=""
    if [ -f "$INSTALL_DIR/app/core/version.py" ]; then
        echo "upgrade"
        return 0
    fi
    for item in app python openaver .prev; do
        if [ -e "$INSTALL_DIR/$item" ] || [ -L "$INSTALL_DIR/$item" ]; then
            echo "interrupted"
            return 0
        fi
    done
    if [ -e "$INSTALL_DIR/venv" ] || [ -L "$INSTALL_DIR/venv" ]; then
        echo "retrofit"
        return 0
    fi
    echo "fresh"
}

check_archive_members() {
    local listing="" line="" norm="" first="" second="" ok=1
    listing="$(tar tzf "$1")" || {
        echo "$(t archive_invalid)" >&2
        return 1
    }
    while IFS= read -r line; do
        norm="$line"
        while :; do
            case "$norm" in
                ./*) norm="${norm#./}" ;;
                *) break ;;
            esac
        done
        while :; do
            case "$norm" in
                */) norm="${norm%/}" ;;
                *) break ;;
            esac
        done
        case "$norm" in
            ""|.) continue ;;
        esac
        ok=1
        case "$norm" in
            /*|..|../*|*/..|*/../*) ok=0 ;;
        esac
        first="${norm%%/*}"
        if [ "$first" != "OpenAver" ]; then
            ok=0
        elif [ "$norm" != "$first" ]; then
            second="${norm#*/}"
            second="${second%%/*}"
            case "$second" in
                app|python|openaver) ;;
                *) ok=0 ;;
            esac
        fi
        if [ "$ok" -ne 1 ]; then
            printf "$(t archive_member_unexpected_fmt)\n" "$line" >&2
            return 1
        fi
    done <<EOF_MEMBERS
$listing
EOF_MEMBERS
    return 0
}

own_service_pids() {
    local p=""
    if [ -f "$INSTALL_DIR/run/openaver.pid" ]; then
        p="$(cat "$INSTALL_DIR/run/openaver.pid" 2>/dev/null)"
        case "$p" in
            ""|*[!0-9]*) ;;
            *) echo "$p" ;;
        esac
    fi
    if [ -f "$HOME/.config/systemd/user/openaver.service" ]; then
        if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then
            export XDG_RUNTIME_DIR="/run/user/$(id -u)"
        fi
        p="$(systemctl --user show openaver.service -p MainPID 2>/dev/null | sed -n 's/^MainPID=\([0-9][0-9]*\)$/\1/p' | head -1)"
        if [ -n "$p" ] && [ "$p" -gt 0 ] 2>/dev/null; then
            echo "$p"
        fi
    fi
    return 0
}

find_foreign_service() {
    local d="" pid="" cmd="" cwd="" own="" real=""
    own="$(own_service_pids | tr '\n' ' ')"
    real="$(cd -P "$INSTALL_DIR" 2>/dev/null && pwd)" || real="$INSTALL_DIR"
    for d in /proc/[0-9]*; do
        pid="${d#/proc/}"
        if [ "$pid" = "$$" ]; then
            continue
        fi
        case " $own " in
            *" $pid "*) continue ;;
        esac
        cmd="$(tr '\0' ' ' 2>/dev/null < "$d/cmdline")" || continue
        case "$cmd" in
            *uvicorn*web.app:app*) ;;
            *) continue ;;
        esac
        cwd="$(readlink "$d/cwd" 2>/dev/null)" || continue
        case "$cwd" in
            "$INSTALL_DIR"|"$INSTALL_DIR"/*|"$real"|"$real"/*) return 0 ;;
        esac
    done
    return 1
}

swap_traps_restore() {
    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap - HUP
}

# 只依本次跑自己記下的 OLD_MOVED／NEW_PLACED 還原（動態作用域：變數宣告在 install_linux）。
swap_rollback() {
    local item="" bad=0
    if [ "$STARTED_NEW" = "1" ] && [ -x "$INSTALL_DIR/openaver" ]; then
        "$INSTALL_DIR/openaver" stop >/dev/null 2>&1
    fi
    for item in $NEW_PLACED; do
        rm -rf "$INSTALL_DIR/$item" || bad=1
    done
    for item in $OLD_MOVED; do
        mv "$INSTALL_DIR/.prev/$item" "$INSTALL_DIR/" || bad=1
    done
    if [ "$PREV_MADE" = "1" ]; then
        rmdir "$INSTALL_DIR/.prev" || bad=1
    fi
    for item in $RETRO_MOVED; do
        mv "$OLD_DIR/$item" "$INSTALL_DIR/" || bad=1
    done
    if [ "$RETRO_DIR_MADE" = "1" ]; then
        rmdir "$OLD_DIR" || bad=1
    fi
    if [ "$AUTOSTART_TOUCHED" = "1" ]; then
        "$INSTALL_DIR/openaver" autostart on >/dev/null 2>&1 || bad=1
    fi
    if [ "$WAS_RUNNING" = "1" ]; then
        "$INSTALL_DIR/openaver" start >/dev/null 2>&1 || bad=1
    fi
    if [ "$bad" -ne 0 ]; then
        printf "$(t rollback_incomplete_fmt)\n" "$INSTALL_DIR" >&2
    else
        echo "$(t upgrade_rolled_back)" >&2
    fi
    swap_traps_restore
    return 0
}

OLD_LAYOUT_ITEMS=".coderabbit.yaml .coveragerc .gitattributes .github .gitignore AGENTS.md CHANGELOG.md CHANGELOG_ARCHIVE.md CODE_OF_CONDUCT.md CONTRIBUTING.md LICENSE OpenAver-Windows-Setup.bat README.md README_EN.md SECURITY.md build.py build_macos.py core dmm_prefix_table.json docs eslint.config.mjs install.ps1 install.sh locales maker_mapping.json package-lock.json package.json pyproject.toml pytest.ini requirements-test.txt requirements.txt run.sh scripts stylelint.config.js synology tests web windows venv"
GLIBC_FLOOR=2.28
install_linux() {
    set +e
    local ASSUME_YES=0
    local OPT_VERSION=""
    local TARBALL=""
    local DOWNLOAD_URL=""
    local RELEASE_JSON=""
    local VERSION_LABEL=""
    local stage_candidate=""
    local item=""
    local dest=""
    local reply=""
    local do_autostart=1
    local local_bin=""
    local install_kind=""
    local OLD_DIR_NAME=""
    local OLD_DIR=""
    local curl_rc=0
    local http_code=""
    local OPT_UPDATE=0
    local OLD_MOVED=""
    local NEW_PLACED=""
    local PREV_MADE=0
    local STARTED_NEW=0
    local WAS_RUNNING=0
    local AUTOSTART_TOUCHED=0
    local RETRO_MOVED=""
    local RETRO_DIR_MADE=0
    local leftover_name=""
    local cur_ver=""
    local leftovers=""
    local entry=""
    # STAGE and INSTALL_DIR_CREATED must be global: EXIT trap runs after this function returns.
    STAGE=""
    INSTALL_DIR_CREATED=0

    if [ "${OPENAVER_YES:-}" = "1" ]; then
        ASSUME_YES=1
    fi
    while [ $# -gt 0 ]; do
        case "$1" in
            --yes)
                ASSUME_YES=1
                shift
                ;;
            --update)
                OPT_UPDATE=1
                shift
                ;;
            --version)
                if [ -z "${2:-}" ]; then
                    echo "$(t install_usage)" >&2
                    return 2
                fi
                OPT_VERSION="$2"
                shift 2
                ;;
            *)
                echo "$(t install_usage)" >&2
                return 2
                ;;
        esac
    done
    if [ -n "$OPT_VERSION" ]; then
        if ! printf '%s\n' "$OPT_VERSION" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
            echo "$(t install_usage)" >&2
            return 2
        fi
    fi

    detect_platform || return 1

    if [ "$(id -u)" -eq 0 ]; then
        echo "$(t root_reminder)"
    fi

    install_kind="$(classify_install)"
    case "$install_kind" in
        fresh|retrofit)
            if [ "$OPT_UPDATE" -eq 1 ]; then
                echo "$(t update_not_installed)" >&2
                return 1
            fi
            ;;
    esac

    if [ -n "${OPENAVER_TARBALL:-}" ]; then
        case "$OPENAVER_TARBALL" in
            http://*|https://*)
                DOWNLOAD_URL="$OPENAVER_TARBALL"
                VERSION_LABEL="$OPENAVER_TARBALL"
                ;;
            *)
                if [ ! -f "$OPENAVER_TARBALL" ]; then
                    printf "$(t tarball_not_found_fmt)\n" "$OPENAVER_TARBALL" >&2
                    return 1
                fi
                TARBALL="$OPENAVER_TARBALL"
                VERSION_LABEL="$OPENAVER_TARBALL"
                ;;
        esac
    elif [ -n "$OPT_VERSION" ]; then
        echo "$(t checking_latest_version)"
        RELEASE_JSON="$(curl -sSL --connect-timeout 10 --max-time 30 -w '\n%{http_code}' "https://api.github.com/repos/$REPO/releases/tags/$OPT_VERSION")" || curl_rc=$?
        if [ "$curl_rc" -ne 0 ]; then
            echo "$(t github_connect_failed)" >&2
            return 1
        fi
        http_code="$(printf '%s\n' "$RELEASE_JSON" | tail -n 1)"
        RELEASE_JSON="$(printf '%s\n' "$RELEASE_JSON" | sed '$d')"
        case "$http_code" in
            2[0-9][0-9]) ;;
            404)
                printf "$(t no_linux_asset_fmt)\n" "$OPT_VERSION" >&2
                return 1
                ;;
            403|429)
                echo "$(t rate_limited)" >&2
                return 1
                ;;
            *)
                echo "$(t github_connect_failed)" >&2
                return 1
                ;;
        esac
        VERSION_LABEL="$OPT_VERSION"
        DOWNLOAD_URL="$(printf '%s\n' "$RELEASE_JSON" | grep -o "\"browser_download_url\": *\"[^\"]*Linux-${LINUX_ARCH}\\.tar\\.gz\"" | head -1 | cut -d'"' -f4)"
        if [ -z "$DOWNLOAD_URL" ]; then
            printf "$(t no_linux_asset_fmt)\n" "$OPT_VERSION" >&2
            return 1
        fi
    else
        echo "$(t checking_latest_version)"
        RELEASE_JSON="$(curl -fsSL --connect-timeout 10 --max-time 30 -w '\n%{http_code}' "https://api.github.com/repos/$REPO/releases/latest")" || {
            case "$(printf '%s\n' "$RELEASE_JSON" | tail -n 1)" in
                403|429) echo "$(t rate_limited)" >&2 ;;
                *) echo "$(t github_connect_failed)" >&2 ;;
            esac
            return 1
        }
        VERSION_LABEL="$(printf '%s\n' "$RELEASE_JSON" | grep -o '"tag_name": *"[^"]*"' | head -1 | cut -d'"' -f4)"
        DOWNLOAD_URL="$(printf '%s\n' "$RELEASE_JSON" | grep -o "\"browser_download_url\": *\"[^\"]*Linux-${LINUX_ARCH}\\.tar\\.gz\"" | head -1 | cut -d'"' -f4)"
        if [ -z "$DOWNLOAD_URL" ]; then
            printf "$(t no_linux_asset_fmt)\n" "${VERSION_LABEL:-latest}" >&2
            return 1
        fi
    fi

    if [ "$install_kind" = "upgrade" ] && [ -z "$OPT_VERSION" ] && [ -z "${OPENAVER_TARBALL:-}" ] && \
       [ -x "$INSTALL_DIR/python/bin/python3" ] && [ -L "$INSTALL_DIR/openaver" ] && [ -e "$INSTALL_DIR/openaver" ] && \
       [ ! -e "$INSTALL_DIR/.prev" ] && [ ! -L "$INSTALL_DIR/.prev" ]; then
        cur_ver="$(sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' "$INSTALL_DIR/app/core/version.py" 2>/dev/null | head -1)"
        if [ -n "$cur_ver" ] && [ "${VERSION_LABEL#v}" = "$cur_ver" ]; then
            printf "$(t already_latest_fmt)\n" "$cur_ver"
            if [ ! -f "$HOME/.config/systemd/user/openaver.service" ] && ! "$INSTALL_DIR/openaver" status >/dev/null 2>&1; then
                echo "$(t already_latest_idle)"
            fi
            return 0
        fi
    fi
    case "$install_kind" in
        retrofit)
            if [ -d "$INSTALL_DIR/output" ] && [ -n "$(ls -A "$INSTALL_DIR/output" 2>/dev/null)" ] && \
               [ ! -e "$INSTALL_DIR/output/.layout.json" ]; then
                echo "$(t retrofit_pre_layout)" >&2
                return 1
            fi
            OLD_DIR_NAME=".old-install"
            if [ -e "$INSTALL_DIR/$OLD_DIR_NAME" ] || [ -L "$INSTALL_DIR/$OLD_DIR_NAME" ]; then
                OLD_DIR_NAME=".old-install-$(date +%Y%m%d-%H%M%S)"
                if [ -e "$INSTALL_DIR/$OLD_DIR_NAME" ] || [ -L "$INSTALL_DIR/$OLD_DIR_NAME" ]; then
                    OLD_DIR_NAME="$OLD_DIR_NAME-$$"
                fi
            fi
            OLD_DIR="$INSTALL_DIR/$OLD_DIR_NAME"
            printf "$(t retrofit_notice_fmt)\n" "$OLD_DIR_NAME"
            if [ "$ASSUME_YES" -ne 1 ]; then
                if { exec 3</dev/tty; } 2>/dev/null; then
                    printf "%s" "$(t retrofit_confirm_prompt)"
                    reply=""
                    IFS= read -r reply <&3 || reply=""
                    exec 3<&-
                    case "$reply" in
                        y|Y) ;;
                        *)
                            echo "$(t install_cancelled)"
                            return 0
                            ;;
                    esac
                else
                    echo "$(t retrofit_needs_yes)" >&2
                    return 1
                fi
            fi
            ;;
    esac

    trap '_linux_cleanup_stage' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    if [ ! -d "$INSTALL_DIR" ]; then
        mkdir -p "$INSTALL_DIR" || return 1
        INSTALL_DIR_CREATED=1
    fi
    stage_candidate="$INSTALL_DIR/.stage-$(date +%s)-$$"
    mkdir "$stage_candidate" || return 1
    STAGE="$stage_candidate"

    if [ -n "$DOWNLOAD_URL" ]; then
        printf "$(t downloading_fmt)\n" "$VERSION_LABEL"
        if ! curl -fSL --progress-bar --connect-timeout 15 --max-time 3600 --speed-limit 1024 --speed-time 60 "$DOWNLOAD_URL" -o "$STAGE/openaver.tar.gz"; then
            echo "$(t download_failed)" >&2
            return 1
        fi
        TARBALL="$STAGE/openaver.tar.gz"
    fi

    printf "$(t installing_to_fmt)\n" "$INSTALL_DIR"
    check_archive_members "$TARBALL" || return 1
    if ! tar xzf "$TARBALL" -C "$STAGE"; then
        echo "$(t extract_failed)" >&2
        return 1
    fi
    if [ ! -e "$STAGE/OpenAver/app" ] || [ ! -e "$STAGE/OpenAver/python" ] || \
       { [ ! -e "$STAGE/OpenAver/openaver" ] && [ ! -L "$STAGE/OpenAver/openaver" ]; } || \
       [ ! -f "$STAGE/OpenAver/app/core/version.py" ]; then
        echo "$(t archive_invalid)" >&2
        return 1
    fi

    if ! ( cd "$STAGE/OpenAver" && PYTHONDONTWRITEBYTECODE=1 python/bin/python3 app/scripts/verify_artifact_imports.py ); then
        echo "$(t verify_failed)" >&2
        return 1
    fi

    if [ -x "$INSTALL_DIR/openaver" ] && "$INSTALL_DIR/openaver" status >/dev/null 2>&1; then
        WAS_RUNNING=1
    fi
    if find_foreign_service; then
        if { exec 3</dev/tty; } 2>/dev/null; then
            while find_foreign_service; do
                echo ""
                echo "$(t app_running_warning)"
                echo "$(t app_running_close_continue_prompt)"
                reply=""
                IFS= read -r reply <&3 || reply="q"
                case "$reply" in
                    q|Q)
                        exec 3<&-
                        echo "$(t install_cancelled)"
                        return 0
                        ;;
                esac
            done
            exec 3<&-
        else
            echo "$(t running_foreign_no_tty)" >&2
            return 1
        fi
    fi

    if [ "$install_kind" = "retrofit" ]; then
        mkdir "$OLD_DIR" || {
            printf "$(t place_failed_fmt)\n" ".old-install" >&2
            return 1
        }
        RETRO_DIR_MADE=1
        for item in $OLD_LAYOUT_ITEMS; do
            if [ -e "$INSTALL_DIR/$item" ] || [ -L "$INSTALL_DIR/$item" ]; then
                if ! mv "$INSTALL_DIR/$item" "$OLD_DIR/"; then
                    printf "$(t place_failed_fmt)\n" "$item" >&2
                    swap_rollback
                    return 1
                fi
                RETRO_MOVED="$RETRO_MOVED $item"
            fi
        done
    fi

    echo "$(t swapping_notice)"
    trap '' INT HUP TERM
    if [ -e "$INSTALL_DIR/.prev" ] || [ -L "$INSTALL_DIR/.prev" ]; then
        leftover_name=".prev-$(date +%Y%m%d-%H%M%S)"
        if [ -e "$INSTALL_DIR/$leftover_name" ] || [ -L "$INSTALL_DIR/$leftover_name" ]; then
            leftover_name="$leftover_name-$$"
        fi
        if ! mv "$INSTALL_DIR/.prev" "$INSTALL_DIR/$leftover_name"; then
            printf "$(t place_failed_fmt)\n" ".prev" >&2
            swap_traps_restore
            return 1
        fi
    fi
    if [ "$WAS_RUNNING" = "1" ]; then
        if ! "$INSTALL_DIR/openaver" stop; then
            echo "$(t update_stop_failed)" >&2
            swap_traps_restore
            return 1
        fi
    fi
    if ! mkdir "$INSTALL_DIR/.prev"; then
        printf "$(t place_failed_fmt)\n" ".prev" >&2
        swap_rollback
        return 1
    fi
    PREV_MADE=1
    for item in app python openaver; do
        if [ -e "$INSTALL_DIR/$item" ] || [ -L "$INSTALL_DIR/$item" ]; then
            if ! mv "$INSTALL_DIR/$item" "$INSTALL_DIR/.prev/"; then
                printf "$(t place_failed_fmt)\n" "$item" >&2
                swap_rollback
                return 1
            fi
            OLD_MOVED="$OLD_MOVED $item"
        fi
    done
    for item in app python openaver; do
        if ! mv "$STAGE/OpenAver/$item" "$INSTALL_DIR/"; then
            printf "$(t place_failed_fmt)\n" "$item" >&2
            swap_rollback
            return 1
        fi
        NEW_PLACED="$NEW_PLACED $item"
    done

    "$INSTALL_DIR/openaver" _prepare || { swap_rollback; return 1; }

    if [ "$install_kind" = "upgrade" ]; then
        if [ -f "$HOME/.config/systemd/user/openaver.service" ]; then
            AUTOSTART_TOUCHED=1
            if ! "$INSTALL_DIR/openaver" autostart on; then
                swap_rollback
                return 1
            fi
        fi
        if [ "${OPENAVER_INSTALL_NO_START:-}" != "1" ]; then
            STARTED_NEW=1
            if ! "$INSTALL_DIR/openaver" start; then
                swap_rollback
                return 1
            fi
            if [ "$WAS_RUNNING" != "1" ]; then
                "$INSTALL_DIR/openaver" stop >/dev/null 2>&1
            fi
        fi
    fi
    if [ "$PREV_MADE" = "1" ]; then
        rm -rf "$INSTALL_DIR/.prev"
    fi
    swap_traps_restore

    local_bin="$HOME/.local/bin"
    dest="$local_bin/openaver"
    if [ -L "$dest" ]; then
        ln -sfn "$INSTALL_DIR/openaver" "$dest" || return 1
    elif [ -e "$dest" ]; then
        printf "$(t local_bin_exists_fmt)\n" "$dest"
    else
        mkdir -p "$local_bin" || return 1
        ln -s "$INSTALL_DIR/openaver" "$dest" || return 1
    fi
    case ":$PATH:" in
        *":$local_bin:"*) ;;
        *) echo "$(t local_bin_path_hint)" ;;
    esac

    echo "$(t install_complete)"
    if [ "$install_kind" = "retrofit" ]; then
        printf "$(t retrofit_done_fmt)\n" "$OLD_DIR_NAME"
    fi
    for entry in "$INSTALL_DIR"/.prev-* "$INSTALL_DIR"/.stage-*; do
        if { [ -e "$entry" ] || [ -L "$entry" ]; } && [ "$entry" != "$STAGE" ]; then
            leftovers="$leftovers ${entry##*/}"
        fi
    done
    if [ -n "$leftovers" ]; then
        printf "$(t leftover_notice_fmt)\n" "${leftovers# }"
    fi
    if [ "$install_kind" = "upgrade" ]; then
        if [ "${OPENAVER_INSTALL_NO_START:-}" != "1" ]; then
            "$INSTALL_DIR/openaver" url || return $?
        fi
        return 0
    fi

    do_autostart=1
    if { exec 3</dev/tty; } 2>/dev/null; then
        printf "%s" "$(t ask_autostart)"
        IFS= read -r reply <&3 || reply=""
        exec 3<&-
        case "$reply" in
            n|N) do_autostart=0 ;;
        esac
    else
        echo "$(t no_tty_default)"
    fi
    if [ "$do_autostart" -eq 1 ]; then
        "$INSTALL_DIR/openaver" autostart on || return $?
    else
        "$INSTALL_DIR/openaver" autostart off || return $?
    fi

    if [ "${OPENAVER_INSTALL_NO_START:-}" != "1" ]; then
        "$INSTALL_DIR/openaver" start || return $?
        "$INSTALL_DIR/openaver" url || return $?
    fi

    return 0
}

echo ""
echo "=============================="
echo "$(t title_banner)"
echo "=============================="
echo ""

# --- 偵測 OS ---
case "$(uname)" in
    Darwin) ;;
    Linux) install_linux "$@"; exit $? ;;
    *) echo "$(t unsupported_os)" >&2; exit 1 ;;
esac

# --- 偵測架構 ---
ARCH=$(uname -m)
if [[ "$ARCH" != "arm64" ]]; then
    echo "$(t apple_silicon_only)"
    printf "$(t detected_arch_fmt)\n" "$ARCH"
    exit 1
fi

# --- OpenAver 執行中偵測 ---
# macOS rm 對 advisory lock 不會 fail，故 rm 成敗不是權威信號，pgrep 才是。
is_openaver_running() {
    # 權威信號：app 一律以 python3 -c "...from windows.standalone import main..." 啟動。
    # app 入口的 applet 啟動後即退出、不在 process list，
    # 也不能靠絕對路徑 python（argv[0] 是相對的 ./python/bin/python3 → false negative）。
    # 改抓 -c 內這串 OpenAver 獨有、與安裝位置無關的字串。
    pgrep -f "from windows.standalone import main" > /dev/null 2>&1 || \
    pgrep -f "$INSTALL_DIR/python/bin" > /dev/null 2>&1
}

# 提醒關閉並等待（Enter 重試 / q 取消），不強殺；不必重跑整條指令
wait_openaver_closed() {
    while is_openaver_running; do
        echo ""
        echo "$(t app_running_warning)"
        echo "$(t app_running_close_continue_prompt)"
        local REPLY
        read -r REPLY < /dev/tty
        if [[ "$REPLY" == "q" || "$REPLY" == "Q" ]]; then
            echo "$(t install_cancelled)"
            exit 0
        fi
    done
}

app_bundle_ok() {
    [[ -x "$1/Contents/MacOS/applet" ]] && codesign --verify --strict --deep "$1" >/dev/null 2>&1
}

MAC_EXISTING=0
MAC_DIR_CREATED=0
MAC_HOME_CREATED=0
MAC_LOCK=""
MAC_FAILED=""
MAC_REAL=""
MAC_POINTER=""
VERSION=""
DOWNLOAD_URL=""
ASSET_SIZE=""
ASSET_DIGEST=""
ITEMS=()
OLD=()
PLACED=()
ADDED=()
ADDED_DIRS=()

mac_say() { printf '%s\n' "$1" 2>/dev/null || true; }          # 輸出失敗不得中止
mac_sayf() { printf "$(t "$1")\n" "$2" 2>/dev/null || true; }
mac_die() {                       # mac_die KEY [ARG]；只用在「換位之前」
    if [ $# -gt 1 ]; then mac_sayf "$1" "$2"; else mac_say "$(t "$1")"; fi
    if [ "$MAC_EXISTING" = 1 ]; then mac_say_state; fi
    exit 1
}
mac_display() { case "$1" in "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;; *) printf '%s' "$1" ;; esac; }
mac_exists() { [ -e "$1" ] || [ -L "$1" ]; }
mac_mv() {                        # 0=改名成功；1=目的地已存在或 mv 失敗
    if mac_exists "$2"; then return 1; fi
    mv "$1" "$2"
}
mac_rm_work() {                   # 0=已不存在
    case "$1" in dl.zip|ex|new|back|trash|list) ;; *) return 1 ;; esac
    chflags -R nouchg "${INSTALL_DIR:?}/.up/${1}" 2>/dev/null || true   # macOS 鎖定的檔會讓 rm 失敗
    chmod -R u+w "${INSTALL_DIR:?}/.up/${1}" 2>/dev/null || true        # 唯讀資料夾同上
    rm -rf "${INSTALL_DIR:?}/.up/${1}" 2>/dev/null
    if mac_exists "${INSTALL_DIR:?}/.up/${1}"; then return 1; fi
    return 0
}
mac_old_pending() {               # $1=安裝根；0=有未完成的換位
    local o="$1/.up/old" p
    for p in "$o"/* "$o"/.[!.]* "$o"/..?* "$o"/app/* "$o"/app/.[!.]* "$o"/app/..?*; do
        mac_exists "$p" || continue
        if [ "$p" = "$o/app" ]; then continue; fi
        return 0
    done
    return 1
}
mac_valid_install() { [ -f "$1/app/core/version.py" ] || mac_old_pending "$1"; }
mac_say_state() {                 # 有未完成換位時 OpenAver 可能打不開，不能說「沒有被改動」
    if mac_old_pending "$INSTALL_DIR"; then mac_say "$(t pending_left)"; else mac_say "$(t old_untouched)"; fi
}

mac_resolve_target() {
    local target="${OPENAVER_UPDATE_TARGET:-}" f p
    if [ -n "$target" ]; then
        case "$target" in /*) ;; *) mac_die target_invalid_fmt "$target" ;; esac
        mac_valid_install "$target" || mac_die target_invalid_fmt "$target"
        INSTALL_DIR="$(cd -P "$target" && pwd -P)"
        MAC_EXISTING=1
        return 0
    fi
    INSTALL_DIR="$HOME/OpenAver"
    for f in "$HOME/OpenAver/.update-pending.d"/*; do
        [ -f "$f" ] || continue
        p="$(cat "$f"; printf x)"; p="${p%x}"
        case "$p" in /*) ;; *) continue ;; esac
        if mac_old_pending "$p"; then INSTALL_DIR="$p"; break; fi
    done
    if [ -d "$INSTALL_DIR" ]; then INSTALL_DIR="$(cd -P "$INSTALL_DIR" && pwd -P)"; fi
    if mac_valid_install "$INSTALL_DIR"; then MAC_EXISTING=1; fi
    return 0
}

mac_stamp() { LC_ALL=C ps -p "$1" -o lstart= 2>/dev/null || true; }
mac_highest_gen() {               # $1=鎖夾；印最大號，沒有印 0
    local p n max=0
    for p in "$1"/*; do
        [ -L "$p" ] || continue
        n="${p##*/}"
        case "$n" in ''|*[!0-9]*) continue ;; esac
        if [ "$n" -gt "$max" ]; then max="$n"; fi
    done
    echo "$max"
}
mac_lock() {                      # 0=拿到；1=別人持有；2=做不了
    local w="${INSTALL_DIR:?}/.up" n owner cur me mine
    if [ -L "$w" ]; then return 2; fi
    mkdir -p "$w/lock" || return 2
    me="$(mac_stamp $$)"
    [ -n "$me" ] || return 2
    n="$(mac_highest_gen "$w/lock")"
    if [ "$n" -gt 0 ]; then
        owner="$(readlink "$w/lock/$n")" || return 1
        cur="$(mac_stamp "${owner%% *}")"
        if [ -n "$cur" ] && [ "$cur" = "${owner#* }" ]; then return 1; fi
    fi
    mine=$((n + 1))
    ln -s "$$ $me" "$w/lock/$mine" 2>/dev/null || return 1
    if [ "$(mac_highest_gen "$w/lock")" -gt "$mine" ]; then rm -f "$w/lock/$mine"; return 1; fi
    MAC_LOCK="$w/lock/$mine"
    return 0
}
mac_cleanup() {                   # EXIT trap
    set +e
    [ -n "$MAC_LOCK" ] || return 0              # 沒拿到鎖＝什麼都不碰
    local n
    for n in dl.zip ex new back trash list; do mac_rm_work "$n"; done
    rmdir "$INSTALL_DIR/.up/old/app" "$INSTALL_DIR/.up/old" 2>/dev/null   # 只刪得掉空的
    rm -f "${INSTALL_DIR:?}/.up/lock"/[0-9]*
    rmdir "$INSTALL_DIR/.up/lock" "$INSTALL_DIR/.up" 2>/dev/null
    if [ "$MAC_DIR_CREATED" = 1 ]; then rmdir "$INSTALL_DIR/app" "$INSTALL_DIR" 2>/dev/null; fi
    return 0
}

mac_old_items() {                 # 填 OLD：.up/old 裡的相對路徑，python 排第一
    local o="$INSTALL_DIR/.up/old" p
    OLD=()
    if mac_exists "$o/python"; then OLD+=("python"); fi
    for p in "$o"/* "$o"/.[!.]* "$o"/..?* "$o"/app/* "$o"/app/.[!.]* "$o"/app/..?*; do
        mac_exists "$p" || continue
        if [ "$p" = "$o/app" ] || [ "$p" = "$o/python" ]; then continue; fi
        OLD+=("${p#"$o"/}")
    done
}
mac_unplace() {                   # $1=相對路徑；現位 → .up/back
    MAC_FAILED="$INSTALL_DIR/$1"
    mac_exists "$INSTALL_DIR/$1" || return 0
    mkdir -p "$INSTALL_DIR/.up/back/app" || return 1
    mac_mv "$INSTALL_DIR/$1" "$INSTALL_DIR/.up/back/$1" || return 1
}
mac_restore() {                   # 0=.up/old 已不在；1=沒換完、old 保留
    local old="${INSTALL_DIR:?}/.up/old" rel i
    MAC_FAILED="$old"
    if [ -L "$old" ]; then return 1; fi
    [ -d "$old" ] || return 0
    mac_rm_work back || return 1
    mac_old_items
    for rel in "${OLD[@]}"; do            # 第一段：有舊版可換回的現位全部搬開
        mac_unplace "$rel" || return 1
    done
    i=${#OLD[@]}
    while [ "$i" -gt 0 ]; do              # 第二段：倒著搬回，python 最後
        i=$((i - 1))
        rel="${OLD[$i]}"
        MAC_FAILED="$INSTALL_DIR/$rel"
        mac_mv "$INSTALL_DIR/.up/old/$rel" "$INSTALL_DIR/$rel" || return 1
    done
    MAC_FAILED="$old"
    rmdir "$old/app" 2>/dev/null || true
    rmdir "$old" 2>/dev/null || return 1
    return 0
}
mac_rollback() {                  # 同一次執行內；0=與更新前完全相同
    local i bad=0
    mac_remove_samples || bad=1
    i=${#PLACED[@]}
    while [ "$i" -gt 0 ]; do              # 本次放進去的全部搬開（倒序＝python 第一個）
        i=$((i - 1))
        mac_unplace "${PLACED[$i]}" || return 1
    done
    mac_restore || return 1
    if [ "$MAC_EXISTING" != 1 ]; then rmdir "$INSTALL_DIR/app" 2>/dev/null || true; fi
    return $bad
}

mac_build_items() {               # ITEMS[0] 固定是 python
    local new="${INSTALL_DIR:?}/.up/new" p name
    ITEMS=("python")
    for p in "$new"/app/* "$new"/app/.[!.]* "$new"/app/..?*; do
        mac_exists "$p" || continue
        name="${p##*/}"
        if [ "$name" = "output" ]; then continue; fi
        ITEMS+=("app/$name")
    done
    for name in .openaver-launch.sh OpenAver_Debug.command; do
        if mac_exists "$new/$name"; then ITEMS+=("$name"); fi
    done
    for p in "$new"/README*.txt; do
        if mac_exists "$p"; then ITEMS+=("${p##*/}"); fi
    done
    if ! app_bundle_ok "$INSTALL_DIR/OpenAver.app" && mac_exists "$new/OpenAver.app"; then
        ITEMS+=("OpenAver.app")
    fi
}
mac_check_items() {               # 全部查完才准複製第一個檔
    local rel live new hit
    for rel in app "${ITEMS[@]}"; do
        if [ -L "$INSTALL_DIR/$rel" ]; then mac_die link_blocked_fmt "$INSTALL_DIR/$rel"; fi
    done
    for rel in "${ITEMS[@]}"; do
        case "$rel" in python|OpenAver.app) continue ;; esac
        live="$INSTALL_DIR/$rel"
        new="$INSTALL_DIR/.up/new/$rel"
        mac_exists "$live" || continue
        if [ -d "$live" ] && [ ! -d "$new" ]; then mac_die carry_failed_fmt "$live"; fi
        if [ ! -d "$live" ] && [ -d "$new" ]; then mac_die carry_failed_fmt "$live"; fi
        case "$rel" in app/*) ;; *) continue ;; esac
        if [ -d "$live" ]; then           # 程式夾裡有連結 → 中止
            hit="$(find "$live" -type l 2>/dev/null | head -n 1)"
            if [ -n "$hit" ]; then mac_die link_blocked_fmt "$hit"; fi
        fi
    done
}
mac_carry_over() {                # 0=帶完；1=MAC_FAILED 那個檔帶不過去
    local rel live new src dst r
    for rel in "${ITEMS[@]}"; do
        case "$rel" in app/*) ;; *) continue ;; esac
        live="$INSTALL_DIR/$rel"
        new="$INSTALL_DIR/.up/new/$rel"
        if [ ! -d "$live" ] || [ ! -d "$new" ]; then continue; fi
        MAC_FAILED="$live"
        find "$live" -name __pycache__ -prune -o -print0 > "$INSTALL_DIR/.up/list" || return 1
        while IFS= read -r -d '' src; do
            MAC_FAILED="$src"
            r="${src#"$live"}"
            dst="$new$r"
            if mac_exists "$dst"; then
                if [ -d "$src" ] && [ -d "$dst" ]; then continue; fi
                if [ ! -d "$src" ] && [ ! -d "$dst" ]; then continue; fi
                return 1                  # 同名一邊是檔一邊是夾
            fi
            if [ -d "$src" ]; then
                mkdir -p "$dst" || return 1
            else
                mkdir -p "${dst%/*}" || return 1
                cp -p "$src" "$dst" || return 1
            fi
        done < "$INSTALL_DIR/.up/list"
    done
    return 0
}
mac_add_samples() {               # 只補缺的；記進 ADDED／ADDED_DIRS
    local src="$INSTALL_DIR/.up/new/教學檔案" dst="$INSTALL_DIR/教學檔案" p out
    [ -d "$src" ] || return 0
    if mac_exists "$dst"; then
        if [ -L "$dst" ] || [ ! -d "$dst" ]; then return 0; fi
    fi
    find "$src" -print0 > "$INSTALL_DIR/.up/list" || return 1
    while IFS= read -r -d '' p; do
        out="$dst${p#"$src"}"
        if mac_exists "$out"; then continue; fi
        if [ -d "$p" ]; then
            ADDED_DIRS+=("$out"); mkdir "$out" || return 1
        else
            ADDED+=("$out"); cp -p "$p" "$out" || return 1
        fi
    done < "$INSTALL_DIR/.up/list"
    return 0
}
mac_remove_samples() {            # 只搬進 .up/back，不在安裝夾裡 rm
    local i=0 bad=0
    mkdir -p "$INSTALL_DIR/.up/back" || return 1
    while [ "$i" -lt "${#ADDED[@]}" ]; do
        if mac_exists "${ADDED[$i]}"; then mac_mv "${ADDED[$i]}" "$INSTALL_DIR/.up/back/s$i" || bad=1; fi
        i=$((i + 1))
    done
    i=${#ADDED_DIRS[@]}
    while [ "$i" -gt 0 ]; do i=$((i - 1)); rmdir "${ADDED_DIRS[$i]}" 2>/dev/null || true; done
    return $bad
}
mac_pointer_path() {              # 設 MAC_REAL、MAC_POINTER
    MAC_REAL="$(cd -P "$INSTALL_DIR" && pwd -P)" || return 1
    MAC_POINTER="$HOME/OpenAver/.update-pending.d/$(printf '%s' "$MAC_REAL" | shasum -a 256 | cut -d' ' -f1)"
}
mac_pointer_write() {
    mac_pointer_path || return 1
    if [ ! -d "$HOME/OpenAver" ]; then MAC_HOME_CREATED=1; fi
    mkdir -p "${MAC_POINTER%/*}" || return 1
    printf '%s' "$MAC_REAL" > "${MAC_POINTER%/*}/.tmp.$$" || return 1
    mv -f "${MAC_POINTER%/*}/.tmp.$$" "$MAC_POINTER" || return 1
}
mac_pointer_remove() {
    mac_pointer_path || return 0
    rm -f "$MAC_POINTER"
    rmdir "${MAC_POINTER%/*}" 2>/dev/null || true
    if [ "$MAC_HOME_CREATED" = 1 ]; then rmdir "$HOME/OpenAver" 2>/dev/null || true; fi
    return 0
}
mac_swap() {                      # 0=完成（old 已改名）；1=失敗，MAC_FAILED=哪一項
    local rel
    MAC_FAILED="$INSTALL_DIR/.up/old"
    mkdir -p "$INSTALL_DIR/.up/old/app" "$INSTALL_DIR/app" || return 1
    for rel in "${ITEMS[@]}"; do          # 第一段：現位全部搬走（python 第一個）
        MAC_FAILED="$INSTALL_DIR/$rel"
        if mac_exists "$INSTALL_DIR/$rel"; then
            mac_mv "$INSTALL_DIR/$rel" "$INSTALL_DIR/.up/old/$rel" || return 1
        fi
    done
    for rel in "${ITEMS[@]:1}" "python"; do   # 第二段：新的搬進來（python 最後）
        MAC_FAILED="$INSTALL_DIR/$rel"
        mac_mv "$INSTALL_DIR/.up/new/$rel" "$INSTALL_DIR/$rel" || return 1
        PLACED+=("$rel")
    done
    mac_add_samples || true               # 補範例失敗不回滾（同 T7）
    MAC_FAILED="$INSTALL_DIR/.up/old"
    mac_mv "$INSTALL_DIR/.up/old" "$INSTALL_DIR/.up/trash" || return 1   # ＝完成
    return 0
}

mac_confirm_existing() {
    if [ "$MAC_EXISTING" != 1 ]; then return 0; fi
    if [ -z "${OPENAVER_UPDATE_TARGET:-}" ]; then
        echo ""
        printf "$(t existing_install_detected_fmt)\n" "$INSTALL_DIR"
        local REPLY
        read -p "$(t overwrite_confirm_prompt)" -n 1 -r REPLY < /dev/tty
        echo ""
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            echo "$(t install_cancelled)"
            mac_say_state
            exit 0
        fi
    fi
    wait_openaver_closed
}

mac_restore_pending() {
    local had_pending=0
    [ -d "$INSTALL_DIR/.up/old" ] || return 0
    if mac_old_pending "$INSTALL_DIR"; then
        had_pending=1
        mac_say "$(t restoring_previous)"
    fi
    trap '' INT HUP TERM PIPE
    set +e
    mac_restore
    local rc=$?
    set -e
    trap 'exit 130' INT; trap 'exit 143' TERM; trap - HUP PIPE
    if [ "$rc" -ne 0 ]; then
        mac_sayf restore_failed_fmt "$MAC_FAILED"
        exit 1
    fi
    if [ "$had_pending" = 1 ]; then mac_say "$(t restore_done)"; fi
    mac_pointer_remove
}

mac_before_swap() {
    if [ "$MAC_EXISTING" = 1 ]; then wait_openaver_closed; fi
}

mac_fetch_release() {
    local resp tok url="" size="" digest=""
    mac_say "$(t checking_latest_version)"
    resp="$(curl -fsSL --connect-timeout 10 --max-time 30 -w '\n%{http_code}' "https://api.github.com/repos/$REPO/releases/latest")" || {
        case "$(printf '%s\n' "$resp" | tail -n 1)" in
            403|429) mac_die rate_limited ;;
            *) mac_die github_connect_failed ;;
        esac
    }
    VERSION="$(printf '%s\n' "$resp" | grep -o '"tag_name": *"[^"]*"' | head -1 | cut -d'"' -f4)"
    while IFS= read -r tok; do          # size／digest 要和同一個 asset 的網址配對
        case "$tok" in
            '"size"'*) size="${tok##*[: ]}" ;;
            '"digest"'*) digest="$(printf '%s' "$tok" | cut -d'"' -f4)" ;;
            *)
                url="$(printf '%s' "$tok" | cut -d'"' -f4)"
                case "$url" in
                    *macOS-arm64*.zip) break ;;
                    *) url=""; size=""; digest="" ;;
                esac ;;
        esac
    done < <(printf '%s\n' "$resp" | grep -oE '"(size|digest|browser_download_url)": *("[^"]*"|[0-9]+|null)')
    [ -n "$url" ] || mac_die download_link_not_found
    case "$size" in ''|*[!0-9]*) mac_die download_link_not_found ;; esac
    DOWNLOAD_URL="$url"; ASSET_SIZE="$size"; ASSET_DIGEST="$digest"
}

mac_download() {
    local dl_rc=0 actual_size actual_sha expected_sha
    echo ""
    printf "$(t downloading_fmt)\n" "$VERSION"
    curl -fSL --progress-bar --connect-timeout 15 --max-time 3600 --speed-limit 1024 --speed-time 60 "$DOWNLOAD_URL" -o "$INSTALL_DIR/.up/dl.zip" </dev/null || dl_rc=$?
    if [ "$dl_rc" -eq 23 ]; then mac_die disk_full_fmt "$INSTALL_DIR"; fi
    if [ "$dl_rc" -ne 0 ]; then mac_die mac_download_failed; fi
    actual_size="$(wc -c < "$INSTALL_DIR/.up/dl.zip" | tr -d ' ')"
    if [ "$actual_size" != "$ASSET_SIZE" ]; then mac_die download_corrupt; fi
    case "$ASSET_DIGEST" in
        sha256:*)
            expected_sha="${ASSET_DIGEST#sha256:}"
            actual_sha="$(shasum -a 256 < "$INSTALL_DIR/.up/dl.zip" | cut -d' ' -f1)"
            if [ "$actual_sha" != "$expected_sha" ]; then mac_die download_corrupt; fi
            ;;
    esac
}

mac_prepare_new() {
    local w="$INSTALL_DIR/.up" uz_rc=0 pkg_ver
    mkdir "$w/ex" || mac_die prepare_failed_fmt "$w/ex"
    printf "$(t installing_to_fmt)\n" "$INSTALL_DIR"
    unzip -q "$w/dl.zip" -d "$w/ex" </dev/null || uz_rc=$?
    if [ "$uz_rc" -eq 50 ]; then mac_die disk_full_fmt "$INSTALL_DIR"; fi
    if [ "$uz_rc" -ne 0 ]; then mac_die prepare_failed_fmt "$w/ex"; fi
    [ -d "$w/ex/OpenAver" ] || mac_die download_corrupt
    mac_mv "$w/ex/OpenAver" "$w/new" || mac_die prepare_failed_fmt "$w/new"
    mac_rm_work dl.zip || true
    pkg_ver="$(sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' "$w/new/app/core/version.py" 2>/dev/null | head -n 1)"
    if [ "$pkg_ver" != "${VERSION#v}" ] || [ ! -x "$w/new/python/bin/python3" ] || [ ! -f "$w/new/app/windows/standalone.py" ]; then
        mac_die download_corrupt
    fi
    mac_say "$(t removing_security_restrictions)"
    xattr -dr com.apple.quarantine "$w/new" 2>/dev/null || true
    if [ -f "$w/new/OpenAver_Debug.command" ]; then chmod +x "$w/new/OpenAver_Debug.command"; fi
    if app_bundle_ok "$w/new/OpenAver.app"; then chmod +x "$w/new/OpenAver.app/Contents/MacOS/applet"; fi
}

mac_after_success() {
    local disp
    disp="$(mac_display "$INSTALL_DIR")"
    echo ""
    echo "$(t install_complete)"
    echo ""
    echo "$(t launch_instructions_header)"
    if app_bundle_ok "$INSTALL_DIR/OpenAver.app"; then
        printf "$(t launch_instruction_1)\n" "$disp"
    else
        printf "$(t launch_instruction_1_legacy)\n" "$disp"
    fi
    printf "$(t launch_instruction_2)\n" "$disp"
    echo ""
}

mac_main() {
    local rc=0 n
    ITEMS=(); OLD=(); PLACED=(); ADDED=(); ADDED_DIRS=()
    mac_resolve_target
    if [ ! -d "$INSTALL_DIR" ]; then MAC_DIR_CREATED=1; fi
    trap mac_cleanup EXIT; trap 'exit 130' INT; trap 'exit 143' TERM
    mac_lock || rc=$?
    case "$rc" in
        0) ;;
        1) mac_say "$(t update_already_running)"; exit 1 ;;
        *) mac_die prepare_failed_fmt "$INSTALL_DIR/.up" ;;
    esac
    mac_confirm_existing
    mac_restore_pending
    for n in dl.zip ex new back trash list; do
        mac_rm_work "$n" || mac_die prepare_failed_fmt "$INSTALL_DIR/.up/$n"
    done
    mac_fetch_release               # 還原之後才查版本（同 T7：查不到也先拿回舊版）
    printf "$(t latest_version_fmt)\n" "$VERSION"
    mac_download
    mac_prepare_new
    mac_before_swap                 # T10 插入點：提問、關閉
    mac_build_items
    mac_check_items
    mac_carry_over || mac_die carry_failed_fmt "$MAC_FAILED"
    mac_pointer_write || mac_die prepare_failed_fmt "$HOME/OpenAver/.update-pending.d"
    mac_say "$(t mac_swapping)"
    trap '' INT HUP TERM PIPE
    set +e
    if mac_swap; then
        if app_bundle_ok "$INSTALL_DIR/OpenAver.app"; then rm -f "$INSTALL_DIR/OpenAver.command"; fi
        mac_pointer_remove
    else
        local why="$MAC_FAILED"
        if mac_rollback; then
            mac_pointer_remove
            mac_sayf swap_failed_restored_fmt "$why"
        else
            mac_sayf restore_failed_fmt "$MAC_FAILED"
        fi
        exit 1
    fi
    set -e; trap 'exit 130' INT; trap 'exit 143' TERM; trap - HUP PIPE
    mac_after_success               # T10／CD-11 換本體
}

mac_main
