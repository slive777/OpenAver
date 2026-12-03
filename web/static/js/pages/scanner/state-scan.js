import { buildSnapshot, buildForgetBody, interpretForgetResponse, applyForgetToList, mergeServerDirectories } from './forget-folder-logic.js';
import { copyText } from '@/shared/clipboard.js';
import { copyItemList } from '@/shared/drilldown-copy.js';
import { strmMappingVisible } from '@/shared/strm-mapping-visible.js';
import { dirPath } from '@/shared/dir-path.js';

let _dragTimeoutHandle = null;

// TASK-138-T3（CD-A2）：逾時門檻需 > 瀏覽器原生 dragover 心跳間隔（WHATWG 規範值 350ms）。
// 目前實測值與安全餘裕見 plan-138.md「CD-A2」。兩頁常數值與本注解必須逐字相同（CD-A5）。
// 必須 export——測試要 import 這個常數本身去驅動 mock.timers.tick()，不得在測試檔裡另抄一份數字。
export const DRAG_OVERLAY_TIMEOUT_MS = 1200; // 待 T3 實測覆核（見「驗證方式」CD-A2 量測步驟）

export function stateScan() {
    return {
        dirPath,
        // ===== Data State =====
        directories: [],
        shellMode: '',
        config: {},
        configDirty: false,

        // ===== Folder Dirty Check =====
        folderSnapshot: null,
        pendingNavigationUrl: '',
        dirtyCheckModalOpen: false,

        // ===== TASK-90b-T1: Readonly Confirm Modal =====
        forgetConfirmModalOpen: false,
        forgetConfirmKind: null,
        forgetConfirmTargetPath: null,
        forgetConfirmSnapshot: null,
        forgetConfirmBusy: false,

        // ===== Drag-drop State =====
        showDragOverlay: false,

        // ===== Stats State =====
        statsVisible: false,
        statTotal: 0,
        statLastRun: '',
        clearCacheModalOpen: false,
        clearCacheLoading: false,

        // ===== Manual Input State =====
        manualInputVisible: false,
        manualPath: '',

        // ===== T3.6: Copy Logs Fail Modal =====
        copyFailModalOpen: false,
        copyFailDump: '',

        // ===== T7b: State Machine =====
        state: 'idle',  // 'idle' | 'generating' | 'nfoUpdating' | 'done' | 'error'

        // ===== T7b: Progress =====
        progressStatus: '',
        progressCurrent: 0,
        progressTotal: 0,

        // ===== T7b: Log System =====
        logHtml: '',           // 日誌 HTML（用於 restoreLogs）
        logBatch: [],          // 批次佇列
        logTimer: null,        // 批次計時器

        // ===== T7d: Log Terminal 增強 =====
        logEntries: [],        // [{level, message, timestamp}] 結構化陣列
        logFilter: 'all',      // 'all' | 'error' | 'warn' 篩選條件

        // ===== T7b: Done Actions =====
        outputPath: '',        // 輸出路徑（供複製）

        // ===== T7b: NFO Update =====
        nfoNeedUpdateCount: 0,
        nfoUpdatePaths: [],
        nfoUpdateItems: [],
        nfoUpdateVisible: false,

        // ===== T6d: Jellyfin Image Update =====
        jellyfinImageCount: 0,
        jellyfinItems: [],
        jellyfinImageVisible: false,
        jellyfinCheckState: 'idle',   // T2(40c): 'idle' | 'checking' | 'done'
        _jellyfinCheckController: null,

        // ===== T7b: EventSource 管理 =====
        eventSource: null,

        // ===== Computed Properties =====
        strmMappingVisible() {
            return strmMappingVisible(this.config?.scraper?.external_manager, this.directories);
        },

        get isFolderDirty() {
            if (!this.folderSnapshot) return false;
            return JSON.stringify(this.directories) !== this.folderSnapshot;
        },

        // GET /api/config 的 response-only 解析值（不入 saveConfig payload）
        resolvedGalleryOutputPath: '',

        get outputPathDisplay() {
            // 後端解析出的實際路徑；空字串＝尚未 loadConfig，不回退字面 'output'
            const outputDir = this.resolvedGalleryOutputPath || this.config.gallery?.output_dir || '';
            const outputFilename = this.config.gallery?.output_filename || 'gallery_output.html';
            return `${outputDir}/${outputFilename}`;
        },

        // ===== T7b: Computed Properties =====
        get progressPercent() {
            if (this.progressTotal === 0) return 0;
            return (this.progressCurrent / this.progressTotal) * 100;
        },

        get isGenerating() {
            return this.state === 'generating' || this.state === 'nfoUpdating'
                || this.state === 'jellyfinUpdating' || this.state === 'enriching';
        },

        get isBusy() {
            // 用於按鈕 disabled：generating/nfoUpdating 時鎖定
            return this.isGenerating;
        },

        get progressSectionVisible() {
            // state 非 idle 時顯示，或有恢復的 logs 時也顯示
            return this.state !== 'idle' || this.logHtml !== '';
        },

        get doneActionsVisible() {
            return this.state === 'done' && this.outputPath !== '';
        },

        get generateButtonText() {
            if (this.state === 'generating') {
                return '<span class="loading loading-spinner loading-sm"></span> ' + window.t('scanner.stats.generate_loading');
            }
            return '<i class="bi bi-play-fill"></i> ' + window.t('scanner.stats.generate_idle');
        },

        get nfoUpdateButtonText() {
            if (this.state === 'nfoUpdating') {
                return '<span class="loading loading-spinner loading-sm"></span> ' + window.t('scanner.stats.nfo_loading');
            }
            if (this.nfoNeedUpdateCount > 0) {
                return '<i class="bi bi-magic"></i> ' + window.t('scanner.stats.nfo_idle');
            }
            return '<i class="bi bi-check-lg"></i> ' + window.t('scanner.stats.btn_done');
        },

        get nfoUpdateButtonDisabled() {
            // generating/nfoUpdating 時鎖定；idle/done/error 時看 nfoNeedUpdateCount
            return this.isGenerating || this.nfoNeedUpdateCount === 0;
        },

        get jellyfinImageButtonText() {
            if (this.state === 'jellyfinUpdating') {
                return '<span class="loading loading-spinner loading-sm"></span> ' + window.t('scanner.stats.jellyfin_loading');
            }
            if (this.jellyfinImageCount > 0) {
                return '<i class="bi bi-images"></i> ' + window.t('scanner.stats.jellyfin_idle');
            }
            return '<i class="bi bi-check-lg"></i> ' + window.t('scanner.stats.btn_done');
        },

        // TASK-155b-T4: numberDrilldown items／payload（NFO 欄位不全／jellyfin）
        get nfoUpdateDrilldownItems() {
            return this.nfoUpdateItems.map(i => ({
                    number: i.number,
                    path: i.path,
                    note: window.t('scanner.stats.nfo_field_note_prefix') + i.missing.map(f => window.t('scanner.stats.nfo_field_' + f)).join('、'),
                    reason: window.t('scanner.stats.reason.nfo_fields', { fields: i.missing.map(f => window.t('scanner.stats.nfo_field_' + f)).join('、') }),
                }));
        },
        get nfoUpdateDrilldownPayload() {
            return { title: window.t('scanner.stats.nfo_prefix'), items: this.nfoUpdateDrilldownItems, footnote: '' };
        },
        get jellyfinDrilldownItems() {
            return this.jellyfinItems.map(i => ({
                number: i.number, path: i.path,
                reason: window.t('scanner.stats.reason.jellyfin_' + (i.missing?.length === 1 ? (i.missing[0] === 'poster' ? 'poster' : 'fanart') : 'both')),
            }));
        },
        get jellyfinDrilldownPayload() {
            return { title: window.t('scanner.stats.jellyfin_prefix'), items: this.jellyfinDrilldownItems, footnote: '' };
        },

        async copyRowList(items) {
            if (!items.length) return;
            const result = await copyItemList(items);
            if (result.ok) {
                this.showToast(window.t('common.number_drilldown.copy_toast', { count: result.count }), 'success');
            } else {
                this.openCopyFailModal(result.text);
            }
        },

        // ===== Lifecycle =====
        async init() {
            // 168e-T5: 殼模式由 SSR data-shell-mode 提供；init() 內 $el 才是根節點（點擊 handler 內是按鈕）
            this.shellMode = this.$el?.dataset?.shellMode || '';
            // 覆蓋全域函數為 Alpine 版本
            const self = this;

            // 暴露 PyWebView 回調
            window.addScannerFolder = (path) => self.addFolderPath(path);

            // T5.1: 接入統一 page lifecycle
            // 提前到所有 await 之前註冊：closure 讀的都是 this.* runtime state，
            // 提前註冊不改變行為；但避免 loadConfig fetch 卡住時離頁 dirty-guard /
            // beforeunload / cleanup hook 永遠不註冊（SCAN HIGH #1）。
            if (window.__registerPage) {
                window.__registerPage({
                    beforeLeave: (href) => {
                        const guard = this.shouldWarnBeforeLeave();
                        if (guard.shouldWarn) {
                            if (guard.useModal) {
                                this.pendingNavigationUrl = href;
                                this.dirtyCheckModalOpen = true;
                                return false;
                            } else {
                                // eslint-disable-next-line no-alert -- dirty-check page-leave confirm, backlog migration to fluent-modal, reviewed 2026-05-03
                                const ok = confirm(window.t('scanner.leave_warning.confirm', { message: guard.message }));
                                if (ok) {
                                    // T2(40c): 離頁確認後 abort jellyfin check
                                    if (this._jellyfinCheckController) {
                                        this._jellyfinCheckController.abort();
                                        this._jellyfinCheckController = null;
                                    }
                                    this.jellyfinCheckState = 'idle';
                                }
                                return ok;
                            }
                        }
                        return true;
                    },
                    onBeforeUnload: () => {
                        const guard = this.shouldWarnBeforeLeave();
                        if (guard.shouldWarn) return guard.message;
                        return null;
                    },
                    cleanup: () => {
                        if (this.eventSource) { this.eventSource.close(); this.eventSource = null; }
                        window.Alpine?.store?.('toast')?.hide?.();   // 131b-T3：cleanup 不得拋錯（拋了會跳過後面所有 teardown）
                        clearTimeout(this.logTimer);
                        // T2(40c): abort jellyfin check fetch
                        if (this._jellyfinCheckController) {
                            this._jellyfinCheckController.abort();
                            this._jellyfinCheckController = null;
                        }
                        this.jellyfinCheckState = 'idle';
                        // T10: save pending enrich items on leave
                        if (this.state === 'enriching' && this.missingItems.length > this.missingEnrichOffset) {
                            localStorage.setItem('avlist_enrich_pending', JSON.stringify(this.missingItems.slice(this.missingEnrichOffset)));
                        }
                        if (this._enrichAbortController) {
                            this._enrichAbortController.abort();
                            this._enrichAbortController = null;
                        }
                        // TASK-94 Codex P1：離頁時清最後一片 flush dwell timer，避免 timer 事後
                        // 觸發 finalize（checkMissing fetch / state 變更）clobber 已離頁狀態。
                        if (this._flushTimer) {
                            clearTimeout(this._flushTimer);
                            this._flushTimer = null;
                        }
                    }
                });
            }

            // 初始載入
            await this.loadConfig();
            this.loadStats();

            // T7b: 恢復日誌（logOutput 為 scanner.html 靜態 x-ref 元素，
            // init 時早已 mount，直接同步還原、無需等 $nextTick）
            this.restoreLogs();

            // T10: 觸發 missing check（loadStats 後）
            this.checkMissing();

            // T10: restore pending enrich
            const pending = localStorage.getItem('avlist_enrich_pending');
            if (pending) {
                try {
                    const items = JSON.parse(pending);
                    if (Array.isArray(items) && items.length > 0) {
                        this.missingItems = items;
                        this.resumePillVisible = true;
                    }
                } catch { localStorage.removeItem('avlist_enrich_pending'); }
            }
        },

        // ===== Leave Guard =====
        shouldWarnBeforeLeave() {
            // T7b: 改為讀取 Alpine state，而非全域變數
            if (this.isGenerating) {
                return {
                    shouldWarn: true,
                    message: window.t('scanner.leave_warning.generating'),
                    useModal: false
                };
            }
            // T2(40c): Jellyfin check 進行中觸發離頁確認
            if (this.jellyfinCheckState === 'checking') {
                return {
                    shouldWarn: true,
                    message: window.t('scanner.leave_warning.image_check'),
                    useModal: false
                };
            }
            if (this.isFolderDirty) {
                return {
                    shouldWarn: true,
                    message: window.t('scanner.leave_warning.folder_dirty'),
                    useModal: true
                };
            }
            return { shouldWarn: false };
        },

        // ===== Config Methods =====
        async loadConfig() {
            this.folderSnapshot = null;

            try {
                const resp = await fetch('/api/config');
                const result = await resp.json();
                if (result.success) {
                    this.config = result.data;
                    this.directories = this.config.gallery?.directories || [];
                    // response-only：後端解析出的實際輸出路徑，供「輸出到」顯示
                    this.resolvedGalleryOutputPath = result.resolved?.gallery_output_path || '';

                    // T7b: 不再需要同步全域變數（core.js 已刪除）

                    // 建立快照
                    this.folderSnapshot = JSON.stringify(this.directories);
                }
            } catch (e) {
                console.error('載入設定失敗:', e);
            }
        },

        async saveConfig() {
            try {
                const latestResp = await fetch('/api/config');
                const latest = await latestResp.json();
                if (!latest.success) {
                    this.showToast(window.t('scanner.toast.save_failed', { error: latest.error || window.t('common.unknown_error') }), 'error');
                    return false;
                }
                const body = latest.data;
                body.gallery = body.gallery || {};
                body.gallery.directories = this.directories;

                const resp = await fetch('/api/config', {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body)
                });
                const result = await resp.json();
                if (result.success) {
                    this.config = body;
                    this.configDirty = false;
                    this.folderSnapshot = JSON.stringify(this.directories);
                    this.showToast(window.t('scanner.toast.config_saved'), 'success');
                    window.dispatchEvent(new CustomEvent('media-probe-refresh'));
                    return true;
                } else {
                    this.showToast(window.t('scanner.toast.save_failed', { error: result.error || window.t('common.unknown_error') }), 'error');
                    return false;
                }
            } catch (e) {
                console.error('儲存失敗:', e);
                this.showToast(window.t('scanner.toast.save_failed', { error: e.message }), 'error');
                return false;
            }
        },

        // ===== Stats Methods =====
        async loadStats() {
            try {
                const resp = await fetch('/api/gallery/stats');
                const result = await resp.json();
                if (result.success && result.data) {
                    const stats = result.data;
                    if (stats.total > 0) {
                        this.statsVisible = true;
                        this.statTotal = stats.total;

                        if (stats.last_run) {
                            const lastRun = new Date(stats.last_run);
                            const timeStr = lastRun.toLocaleString('zh-TW', {
                                month: 'numeric',
                                day: 'numeric',
                                hour: '2-digit',
                                minute: '2-digit'
                            });
                            let runInfo = window.t('scanner.stats.last_run_prefix') + timeStr;
                            if (stats.last_added !== null && stats.last_added !== undefined) {
                                runInfo += ' ' + window.t('scanner.stats.last_added', { count: stats.last_added });
                            }
                            this.statLastRun = runInfo;
                        }
                    }
                }
            } catch (e) {
                console.error('載入統計失敗:', e);
            }
        },

        async clearCache() {
            this.clearCacheLoading = true;
            try {
                const resp = await fetch('/api/gallery/cache', { method: 'DELETE' });
                const result = await resp.json();
                if (result.success) {
                    this.showToast(window.t('scanner.toast.cache_cleared', { count: result.deleted }), 'success');
                    this.statTotal = 0;
                    this.statsVisible = false;
                    this.nfoUpdateVisible = false;
                    this.jellyfinImageVisible = false;
                    this.jellyfinCheckState = 'idle';
                    this.clearCacheModalOpen = false;
                    // T10: reset missing pill state
                    this.missingPillVisible = false;
                    this.resumePillVisible = false;
                    this.missingItems = [];
                    localStorage.removeItem('avlist_enrich_pending');
                } else {
                    this.showToast(window.t('scanner.toast.clear_failed', { error: result.error || window.t('common.unknown_error') }), 'error');
                }
            } catch (e) {
                this.showToast(window.t('scanner.toast.clear_failed', { error: e.message }), 'error');
            } finally {
                this.clearCacheLoading = false;
            }
        },

        // ===== T6d: Jellyfin Image Check =====
        async checkJellyfinImages() {
            // 正向白名單（fail-closed）：config 未載入 / 載入失敗 / 缺 external_manager 時
            // 一律不補圖（對應後端 STEM_IMAGE_MODES）。勿改回 === 'off'（undefined 會 fail-open）。
            if (!['jellyfin', 'emby', 'kodi'].includes(this.config?.scraper?.external_manager)) return;

            // T2(40c): 取消上一次未完成的請求（防重複點擊）
            if (this._jellyfinCheckController) {
                this._jellyfinCheckController.abort();
            }
            const controller = new AbortController();
            this._jellyfinCheckController = controller;
            this.jellyfinCheckState = 'checking';

            try {
                const resp = await fetch('/api/gallery/jellyfin-check', {
                    signal: controller.signal
                });
                const data = await resp.json();
                if (!data.success) {
                    console.error('Jellyfin check API error:', data.error);
                    this.jellyfinCheckState = 'idle';
                    return;
                }
                if (data.data.need_update > 0) {
                    this.jellyfinImageCount = data.data.need_update;
                    this.jellyfinItems = data.data.items ?? [];
                    this.jellyfinImageVisible = true;
                } else {
                    this.jellyfinImageCount = 0;
                    this.jellyfinItems = [];
                    this.jellyfinImageVisible = false;
                }
                this.jellyfinCheckState = 'done';
            } catch (e) {
                if (e.name === 'AbortError') {
                    this.jellyfinCheckState = 'idle';
                    return;
                }
                console.error('Jellyfin check failed:', e);
                this.jellyfinCheckState = 'idle';
            } finally {
                if (this._jellyfinCheckController === controller) {
                    this._jellyfinCheckController = null;
                }
            }
        },

        // ===== Folder Management =====
        async selectFolder() {
            if (this.shellMode === 'client' || typeof window.pywebview === 'undefined' || !window.pywebview.api) {
                this.openBrowseDir('scanner', (path) => { this.addFolderPath(path); });
                return;
            }

            try {
                const result = await window.pywebview.api.select_folder();

                if (result && result.folder) {
                    this.addFolderPath(result.folder);
                } else if (Array.isArray(result) && result.length > 0) {
                    const firstFile = result[0];
                    const lastSep = Math.max(firstFile.lastIndexOf('\\'), firstFile.lastIndexOf('/'));
                    const folderPath = lastSep > 0 ? firstFile.substring(0, lastSep) : null;
                    if (folderPath) {
                        this.addFolderPath(folderPath);
                    }
                }
            } catch (e) {
                console.error('[AVList] 選取資料夾失敗:', e);
            }
        },

        addFolderPath(folderPath) {
            if (!this.directories.some(d => dirPath(d) === folderPath)) {
                this.directories.push({ path: folderPath, readonly: false, output_path: '' });
                this.configDirty = true;
            } else {
                this.showToast(window.t('scanner.toast.folder_already_added'), 'warning');
            }
        },

        toggleManualInput() {
            this.manualInputVisible = !this.manualInputVisible;
            if (this.manualInputVisible) {
                this.$nextTick(() => {
                    this.$refs.manualPathInput.focus();
                });
            }
        },

        addManualPath() {
            const path = this.manualPath.trim();
            if (!path) return;

            if (this.directories.some(d => dirPath(d) === path)) {
                this.showToast(window.t('scanner.toast.folder_already_added'), 'warning');
                return;
            }

            this.directories.push({ path: path, readonly: false, output_path: '' });
            this.configDirty = true;
            this.manualPath = '';
        },

        removeDirectory(idx) {
            this.openForgetConfirm('remove', idx);
        },

        // ===== Drag-drop Methods =====
        handleDragOver(e) {
            e.preventDefault();
            if (!e.dataTransfer.types.includes('Files')) return;
            if (!this.showDragOverlay) this.showDragOverlay = true;  // CD-A4
            clearTimeout(_dragTimeoutHandle);
            _dragTimeoutHandle = setTimeout(() => this.handleDragTimeout(), DRAG_OVERLAY_TIMEOUT_MS);
        },

        // CD-A6：逾時 callback 也是「有邏輯的程式」，必須具名、能被 node:test 直接呼叫——
        // 不得沿用匿名 setTimeout(() => {...})，這一段正是「按 Esc 後覆蓋層會不會消失」的判定點本身。
        handleDragTimeout() {
            if (this.showDragOverlay) this.showDragOverlay = false;  // CD-A4
            _dragTimeoutHandle = null;
        },

        handleDrop(e) {
            e.preventDefault();
            clearTimeout(_dragTimeoutHandle);
            _dragTimeoutHandle = null;
            if (this.showDragOverlay) this.showDragOverlay = false;
            // 桌面版由 pywebview 端的 window.handleFolderDrop 接手（見 main.js），這裡不插手
            if (typeof window.pywebview !== 'undefined' && window.pywebview.api) return;
            this.showToast(window.t('scanner.toast.browse_dir_fallback'), 'info');
            this.openBrowseDir('scanner', (path) => { this.addFolderPath(path); });
        },

        onReadonlyToggleClick(idx) {
            const dir = this.directories[idx];
            if (dir) this.openForgetConfirm(dir.readonly ? 'readonly_off' : 'readonly_on', idx);
        },
        async openForgetConfirm(kind, idx) {
            const path = this.directories[idx]?.path;
            if (!path || this.forgetConfirmBusy) return;
            try {
                const response = await fetch('/api/config');
                const result = await response.json();
                if (!response.ok || !result.success) throw new Error('config');
                this.forgetConfirmSnapshot = buildSnapshot(result.data);
                this.forgetConfirmTargetPath = path;
                this.forgetConfirmKind = kind;
                this.forgetConfirmModalOpen = true;
            } catch (e) {
                console.error('forget snapshot failed', e);
                this.showToast(window.t('scanner.forget_toast.failed'), 'error');
            }
        },
        async forgetConfirmAccept() {
            if (this.forgetConfirmBusy || !this.forgetConfirmSnapshot) return;
            this.forgetConfirmBusy = true;
            const path = this.forgetConfirmTargetPath;
            const action = this.forgetConfirmKind;
            const snapshot = this.forgetConfirmSnapshot;
            try {
                const response = await fetch('/api/gallery/forget-source', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(buildForgetBody(path, action, snapshot))
                });
                const result = await response.json();
                const interpreted = interpretForgetResponse(result, { path, action });
                for (const toast of interpreted.toasts) this.showToast(window.t(toast.key, toast.params), toast.type);
                if (interpreted.outcome === 'stale_scope') {
                    const refreshed = await fetch('/api/config');
                    const data = await refreshed.json();
                    if (!refreshed.ok || !data.success) throw new Error('config');
                    const merged = mergeServerDirectories(this.directories, this.folderSnapshot, data.data.gallery?.directories || []);
                    this.directories = merged.directories;
                    this.folderSnapshot = merged.snapshotStr;
                    this.config = data.data;
                    this._closeForgetConfirm();
                } else if (interpreted.outcome === 'ok') {
                    const updated = applyForgetToList(this.directories, this.folderSnapshot, { path, action, forgotten: interpreted.forgotten, serverDirectories: result.directories });
                    this.directories = updated.directories;
                    this.folderSnapshot = updated.snapshotStr;
                    if (interpreted.forgotten) {
                        if (this.config.gallery) this.config.gallery.directories = result.directories;
                        await this.loadStats();
                        await this.checkMissing();
                    }
                    this._closeForgetConfirm();
                }
            } catch (e) {
                console.error('forget failed', e);
                this.showToast(window.t('scanner.forget_toast.failed'), 'error');
            } finally {
                this.forgetConfirmBusy = false;
            }
        },
        forgetConfirmCancel() {
            if (this.forgetConfirmBusy) return;
            this._closeForgetConfirm();
        },
        _closeForgetConfirm() {
            this.forgetConfirmModalOpen = false;
            this.forgetConfirmTargetPath = null;
            this.forgetConfirmKind = null;
            this.forgetConfirmSnapshot = null;
        },

        // ===== Dirty Check Modal Actions =====
        dirtyCheckCancel() {
            this.dirtyCheckModalOpen = false;
            this.pendingNavigationUrl = '';
        },

        async dirtyCheckDiscard() {
            await this.loadConfig();
            this.dirtyCheckModalOpen = false;
            if (this.pendingNavigationUrl) {
                const url = this.pendingNavigationUrl;
                // dirty state cleared by loadConfig(); beforeLeave will now return true
                // → __leavePage triggers _doCleanup (closes eventSource + clears timers)
                if (window.__leavePage) {
                    window.__leavePage(url);
                }
                window.location.href = url;
            }
        },

        async dirtyCheckSave() {
            const saved = await this.saveConfig();
            if (saved) {
                this.dirtyCheckModalOpen = false;
                if (this.pendingNavigationUrl) {
                    const url = this.pendingNavigationUrl;
                    // dirty state cleared by saveConfig(); beforeLeave will now return true
                    // → __leavePage triggers _doCleanup (closes eventSource + clears timers)
                    if (window.__leavePage) {
                        window.__leavePage(url);
                    }
                    window.location.href = url;
                }
            }
            // If save failed, modal stays open, user sees toast error
        },

        // ===== Utility Methods =====
        escapeHtml(str) {
            if (!str) return '';
            return str.replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;');
        },

        // ===== T7b: Log System =====
        /**
         * Log 系統效能設計說明
         *
         * 使用 insertAdjacentHTML（而非 Alpine x-for）的原因：
         * 1. Scanner 典型場景會產生 200-3000 條 log
         * 2. Alpine x-for 重渲染在大量 log 時慢 10x（100-300ms vs 20-40ms）
         * 3. 批次處理 + insertAdjacentHTML 可維持流暢體驗（< 40ms）
         *
         * 實作特性：
         * - 100ms debounce 批次插入（減少 DOM 操作）
         * - CSS-only 篩選（filter-all/error/warn class，零 JS 開銷）
         * - 雙重儲存：logEntries（結構化）+ logHtml（快速恢復）
         */
        addLog(level, message) {
            // T7d: 加入結構化陣列
            this.logEntries.push({ level, message, timestamp: Date.now() });

            const cls = level === 'error' ? 'log-error' :
                        level === 'warn' ? 'log-warn' : 'log-info';
            const escaped = this.escapeHtml(message);
            this.logBatch.push(`<div class="${cls}" data-level="${level}">${escaped}</div>`);

            if (!this.logTimer) {
                this.logTimer = setTimeout(() => this.flushLogs(), 100);
            }
        },

        flushLogs() {
            if (this.logBatch.length === 0) {
                this.logTimer = null;
                return;
            }

            const logOutput = this.$refs.logOutput;
            logOutput.insertAdjacentHTML('beforeend', this.logBatch.join(''));
            logOutput.scrollTop = logOutput.scrollHeight;

            // 更新 Alpine state（供 restoreLogs 使用）
            this.logHtml = logOutput.innerHTML;

            // 儲存到 localStorage
            localStorage.setItem('avlist_logs', this.logHtml);

            this.logBatch = [];
            this.logTimer = null;
        },

        restoreLogs() {
            const savedLogs = localStorage.getItem('avlist_logs');
            const wasGenerating = localStorage.getItem('avlist_generating') === 'true';

            if (savedLogs) {
                const logOutput = this.$refs.logOutput;
                logOutput.innerHTML = savedLogs;
                this.logHtml = savedLogs;

                // T7d: 解析 HTML，重建 logEntries（相容舊格式無 data-level）
                this.logEntries = [];
                const logDivs = logOutput.querySelectorAll('.log-info, .log-warn, .log-error');
                logDivs.forEach(div => {
                    let level = div.getAttribute('data-level');
                    if (!level) {
                        if (div.classList.contains('log-error')) level = 'error';
                        else if (div.classList.contains('log-warn')) level = 'warn';
                        else level = 'info';
                    }
                    this.logEntries.push({ level, message: div.textContent, timestamp: Date.now() });
                });

                if (wasGenerating) {
                    this.addLog('warn', window.t('scanner.stats.log_interrupted'));
                    this.flushLogs();
                    localStorage.setItem('avlist_generating', 'false');
                }

                const lastStatus = localStorage.getItem('avlist_last_status');
                if (lastStatus) {
                    this.progressStatus = lastStatus;
                }

                // 如果有未完成的任務，顯示 progress section
                if (wasGenerating || savedLogs) {
                    this.state = 'idle';  // 重置狀態為 idle（已中斷）
                }
            }
        },

        clearLogs() {
            localStorage.removeItem('avlist_logs');
            localStorage.removeItem('avlist_generating');
            localStorage.removeItem('avlist_last_status');
            this.logHtml = '';
            this.logEntries = [];
            this.$refs.logOutput.innerHTML = '';
        },

        // ===== T7d: Log Terminal 增強 =====
        clearLogsDisplay() {
            this.logHtml = '';
            this.logEntries = [];
            this.$refs.logOutput.innerHTML = '';
        },

        copyLogs() {
            if (this.logEntries.length === 0) {
                this.showToast(window.t('scanner.toast.no_logs'), 'info');
                return;
            }

            const text = this.logEntries.map(entry => entry.message).join('\n');

            // T3.6 P2 fix: guard against undefined navigator.clipboard (HTTP / older WebView)
            // 若無 Clipboard API，直接走 fail modal fallback；
            // 否則 .then/.catch chain 會在 sync property access 階段就 TypeError，.catch 不會跑。
            if (!navigator.clipboard?.writeText) {
                this.openCopyFailModal(text);
                return;
            }

            navigator.clipboard.writeText(text).then(() => {
                this.showToast(window.t('scanner.toast.logs_copied', { count: this.logEntries.length }), 'success');
            }).catch(() => {
                this.openCopyFailModal(text);
            });
        },

        // T3.6: Copy Logs Fail Modal — fluent-modal <pre> dump fallback
        openCopyFailModal(text) {
            this.copyFailDump = text || '';
            this.copyFailModalOpen = true;
        },

        closeCopyFailModal() {
            this.copyFailModalOpen = false;
            this.copyFailDump = '';
        },

        confirmClearAll() {
            const hasLogs = this.logEntries.length > 0 || localStorage.getItem('avlist_logs');
            if (!hasLogs) {
                this.showToast(window.t('scanner.toast.no_logs'), 'info');
                return;
            }

            // eslint-disable-next-line no-alert -- clearLogs confirm, backlog migration to fluent-modal, reviewed 2026-05-03
            if (confirm(window.t('scanner.toast.confirm_clear_logs'))) {
                this.clearLogs();
                this.showToast(window.t('scanner.toast.logs_cleared'), 'success');
            }
        },

        // ===== T7b: Generate Flow =====
        async generate() {
            // 互斥鎖定：generating/nfoUpdating 時不可再次執行
            if (this.isGenerating) return;

            if (this.directories.length === 0) {
                this.showToast(window.t('scanner.toast.no_folder'), 'info');
                return;
            }

            // 自動儲存設定
            // configDirty：設定表單改動；isFolderDirty：資料夾清單改動（含 readonly 切換、
            // output_path 編輯）。後者不會設 configDirty，若不納入 gate，readonly/輸出路徑的
            // 編輯不會存檔，generate 會用舊的持久化設定 → readonly 路徑永遠不執行（PR#91 ①）。
            if (this.configDirty || this.isFolderDirty) {
                const saved = await this.saveConfig();
                if (!saved) return;
            }

            // 重置狀態
            this.state = 'generating';
            this.progressStatus = window.t('scanner.stats.status_preparing');
            this.progressCurrent = 0;
            this.progressTotal = 0;
            this.outputPath = '';
            this.nfoUpdateVisible = false;
            this.clearLogs();

            // 設置 localStorage 標記
            localStorage.setItem('avlist_generating', 'true');

            try {
                this.eventSource = new EventSource('/api/gallery/generate');

                this.eventSource.onmessage = (event) => {
                    const data = JSON.parse(event.data);

                    if (data.type === 'progress') {
                        this.progressStatus = data.status;
                        this.progressCurrent = data.current;
                        this.progressTotal = data.total;
                        localStorage.setItem('avlist_last_status', data.status);
                    } else if (data.type === 'log') {
                        this.addLog(data.level, data.message);
                    } else if (data.type === 'done') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'done';
                        this.progressStatus = window.t('scanner.stats.status_done_count', { count: data.video_count });
                        this.progressCurrent = this.progressTotal;
                        this.outputPath = data.output_path;

                        localStorage.setItem('avlist_generating', 'false');
                        localStorage.setItem('avlist_last_status', window.t('scanner.stats.status_done'));
                        localStorage.removeItem('avlist_state');  // 清除 viewer 狀態

                        // 處理 NFO 更新提示
                        if (data.session_update && data.session_update.count > 0) {
                            this.nfoNeedUpdateCount = data.session_update.count;
                            this.nfoUpdatePaths = data.session_update.paths;
                            this.nfoUpdateItems = data.session_update.items ?? [];
                            this.nfoUpdateVisible = true;
                        } else {
                            this.nfoNeedUpdateCount = 0;
                            this.nfoUpdatePaths = [];
                            this.nfoUpdateItems = [];
                            this.nfoUpdateVisible = false;
                        }

                        // 88c-P2: 唯讀來源整源失敗（source_errors）或個別影片失敗（failed）時
                        // 完成 toast 走 warn，不可純 success（後端完成通知已同步納入兩者）。
                        // no_scrape 是「線上查無 metadata」的正常情況，不計為失敗（PR#91 ②）。
                        // 89b-T6（Codex P1）：後端完成通知 warn-gate 已納入 no_output（未設輸出夾）/
                        // unreachable（來源無法連線）/ partial（partial-scan 略過刪除偵測）三種情境
                        // （web/routers/scanner.py），但 scanner 頁自己的完成 toast 沒同步 consult，
                        // 三者原本仍顯示 success，違反 spec §89b.3.3「警告並略過，不誤報成功」。
                        // pruned 是正常成功結果（非警告），不納入此判斷。
                        const srcErrors = (data.readonly_stats && data.readonly_stats.source_errors) || 0;
                        const failedCount = (data.readonly_stats && data.readonly_stats.failed) || 0;
                        const noOutput = (data.readonly_stats && data.readonly_stats.no_output) || 0;
                        const unreachable = (data.readonly_stats && data.readonly_stats.unreachable) || 0;
                        const partial = (data.readonly_stats && data.readonly_stats.partial) || 0;
                        if (srcErrors > 0 || failedCount > 0 || noOutput > 0 || unreachable > 0 || partial > 0) {
                            const parts = [];
                            if (srcErrors > 0) parts.push(window.t('scanner.toast.readonly_failed_count', { count: srcErrors }));
                            if (failedCount > 0) parts.push(window.t('scanner.toast.failed_count', { count: failedCount }));
                            if (unreachable > 0) parts.push(window.t('scanner.toast.unreachable_count', { count: unreachable }));
                            if (partial > 0) parts.push(window.t('scanner.toast.partial_count', { count: partial }));
                            if (noOutput > 0) parts.push(window.t('scanner.toast.no_output_count', { count: noOutput }));
                            this.showToast(
                                window.t('scanner.toast.done_with_warnings', { count: data.video_count, parts: parts.join('、') }),
                                'warn'
                            );
                        } else {
                            this.showToast(window.t('scanner.toast.generate_success', { count: data.video_count }), 'success');
                        }

                        // a5: Windows 長路徑警告
                        if (data.long_paths && data.long_paths.length > 0) {
                            this.showToast(
                                window.t('scanner.toast.long_paths_warning', { count: data.long_paths.length }),
                                'warn',
                                6000
                            );
                        }

                        this.flushLogs();

                        // 刷新統計（不含 NFO 檢查）
                        this.loadStats();

                        // T10: 掃描完成後檢查缺失 NFO/封面
                        this.checkMissing();
                        window.dispatchEvent(new CustomEvent('media-probe-refresh'));

                        // 更新資料夾快照（generate 成功視為儲存）
                        this.folderSnapshot = JSON.stringify(this.directories);
                    } else if (data.type === 'error') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'error';
                        this.addLog('error', window.t('scanner.stats.log_error_prefix', { message: data.message }));
                        this.flushLogs();
                        localStorage.setItem('avlist_generating', 'false');
                    }
                };

                this.eventSource.onerror = () => {
                    if (this.state === 'done') return;
                    this.eventSource.close();
                    this.eventSource = null;
                    this.state = 'error';
                    this.addLog('error', window.t('scanner.stats.log_disconnected'));
                    this.flushLogs();
                    localStorage.setItem('avlist_generating', 'false');
                };
            } catch (e) {
                this.state = 'error';
                localStorage.setItem('avlist_generating', 'false');
                console.error('[Scanner] generate error:', e);
                this.showToast(window.t('scanner.toast.generate_error'), 'error', 4000);
            }
        },

        // ===== T7b: NFO Update Flow =====
        async runNfoUpdate() {
            // 互斥鎖定
            if (this.isGenerating) return;

            if (this.nfoNeedUpdateCount === 0) {
                this.showToast(window.t('scanner.toast.no_nfo_update_needed'), 'info');
                return;
            }

            // 重置狀態
            this.state = 'nfoUpdating';
            this.progressStatus = window.t('scanner.stats.status_preparing');
            this.progressCurrent = 0;
            this.progressTotal = 0;
            this.clearLogs();

            localStorage.setItem('avlist_generating', 'true');

            try {
                this.eventSource = new EventSource('/api/gallery/update');

                this.eventSource.onmessage = (event) => {
                    const data = JSON.parse(event.data);

                    if (data.type === 'progress') {
                        this.progressStatus = data.status;
                        this.progressCurrent = data.current;
                        this.progressTotal = data.total;
                        localStorage.setItem('avlist_last_status', data.status);
                    } else if (data.type === 'log') {
                        this.addLog(data.level, data.message);
                    } else if (data.type === 'done') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'done';
                        this.progressStatus = data.message || window.t('scanner.stats.status_done');
                        this.progressCurrent = this.progressTotal;

                        localStorage.setItem('avlist_generating', 'false');
                        localStorage.setItem('avlist_last_status', data.message || window.t('scanner.stats.status_done'));

                        this.showToast(window.t('scanner.toast.nfo_update_done'), 'success');
                        if (data.message) {
                            this.addLog('info', data.message);
                        }
                        this.flushLogs();

                        // 隱藏 NFO 更新按鈕（已完成）
                        this.nfoNeedUpdateCount = 0;
                        this.nfoUpdateVisible = false;
                    } else if (data.type === 'error') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'error';
                        this.addLog('error', window.t('scanner.stats.log_error_prefix', { message: data.message }));
                        this.flushLogs();
                        localStorage.setItem('avlist_generating', 'false');
                    }
                };

                this.eventSource.onerror = () => {
                    if (this.state === 'done') return;
                    this.eventSource.close();
                    this.eventSource = null;
                    this.state = 'error';
                    this.addLog('error', window.t('scanner.stats.log_disconnected'));
                    this.flushLogs();
                    localStorage.setItem('avlist_generating', 'false');
                };
            } catch (e) {
                this.state = 'error';
                localStorage.setItem('avlist_generating', 'false');
                console.error('[Scanner] runNfoUpdate error:', e);
                this.showToast(window.t('scanner.toast.nfo_update_error'), 'error', 4000);
            }
        },

        // ===== T6d: Jellyfin Image Update Flow =====
        async runJellyfinImageUpdate() {
            if (this.isGenerating) return;

            if (this.jellyfinImageCount === 0) {
                this.showToast(window.t('scanner.toast.no_jellyfin_update_needed'), 'info');
                return;
            }

            this.state = 'jellyfinUpdating';
            this.progressStatus = window.t('scanner.stats.status_preparing');
            this.progressCurrent = 0;
            this.progressTotal = 0;
            this.clearLogs();

            localStorage.setItem('avlist_generating', 'true');

            try {
                this.eventSource = new EventSource('/api/gallery/jellyfin-update');

                this.eventSource.onmessage = (event) => {
                    const data = JSON.parse(event.data);

                    if (data.type === 'progress') {
                        this.progressStatus = data.status;
                        this.progressCurrent = data.current;
                        this.progressTotal = data.total;
                        localStorage.setItem('avlist_last_status', data.status);
                    } else if (data.type === 'log') {
                        this.addLog(data.level, data.message);
                    } else if (data.type === 'done') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'done';
                        this.progressStatus = data.message || window.t('scanner.stats.status_done');
                        // TASK-111 P2-b 後續（codex delta review）：done 不再必然代表「全數完成」——
                        // 批次跑到一半若把 external_manager 切成 off，後端會在下一部片 break 並送
                        // done(updated=已完成筆數)。這裡若無條件補滿 progressTotal，UI 會顯示 3/3
                        // 「補齊完成」，與後端訊息「已補齊 1 部」矛盾。正常跑完時 updated === total，
                        // 兩種情形共用同一條路徑，不需要分歧的文案。
                        this.progressCurrent = (typeof data.updated === 'number')
                            ? data.updated
                            : this.progressTotal;

                        localStorage.setItem('avlist_generating', 'false');
                        localStorage.setItem('avlist_last_status', data.message || window.t('scanner.stats.status_done'));

                        // T3(40c) Codex fix: update 完成後重設 jellyfin check 狀態，讓觸發列重新出現
                        this.jellyfinImageVisible = false;
                        this.jellyfinImageCount = 0;
                        this.jellyfinItems = [];
                        this.jellyfinCheckState = 'idle';

                        this.showToast(window.t('scanner.toast.jellyfin_update_done'), 'success');
                        if (data.message) {
                            this.addLog('info', data.message);
                        }
                        this.flushLogs();
                    } else if (data.type === 'error') {
                        this.eventSource.close();
                        this.eventSource = null;
                        this.state = 'error';
                        this.addLog('error', window.t('scanner.stats.log_error_prefix', { message: data.message }));
                        this.flushLogs();
                        localStorage.setItem('avlist_generating', 'false');
                    }
                };

                this.eventSource.onerror = () => {
                    if (this.state === 'done') return;
                    this.eventSource.close();
                    this.eventSource = null;
                    this.state = 'error';
                    this.addLog('error', window.t('scanner.stats.log_disconnected'));
                    this.flushLogs();
                    localStorage.setItem('avlist_generating', 'false');
                };
            } catch (e) {
                this.state = 'error';
                localStorage.setItem('avlist_generating', 'false');
                console.error('[Scanner] runJellyfinImageUpdate error:', e);
                this.showToast(window.t('scanner.toast.jellyfin_update_error'), 'error', 4000);
            }
        },

        // ===== T7b: Utility =====
        copyOutputPath() {
            if (!this.outputPath) return;

            const showFailToast = () => {
                this.showToast(
                    window.t('scanner.toast.copy_path_failed').replace('{path}', this.outputPath),
                    'error',
                    4000
                );
            };

            copyText(this.outputPath).then((ok) => {
                if (ok) {
                    this.showToast(window.t('scanner.toast.path_copied', { path: this.outputPath }), 'success');
                } else {
                    showFailToast();
                }
            });
        },
    };
}
