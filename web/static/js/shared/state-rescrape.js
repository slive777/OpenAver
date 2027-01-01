/**
 * state-rescrape.js — 進階重新刮削 Alpine state mixin（62a-3）
 *
 * 填滿 _rescrape_modal.html partial（62a-2）的 state/method 契約：
 *   pick（番號 + 來源 pill）→ pill 點擊即搜（/api/rescrape/preview）→ loading
 *   → preview（transient）/ not-found → ✗ 回上一步 / ✓ commit（/api/enrich-single,
 *   mode=refresh_full + overwrite_existing=true）→ 成功 refreshVideoData + toast → close。
 *
 * 放 shared/ 供 Showcase（62b）+ Search（62c）共用，不需搬檔。
 *
 * 設計約束：
 *   - factory function（export function rescrapeState），透過 rescrapeState.call(this)
 *     接入 main.js mergeState（與 stateSimilar 同模式；descriptor-preserving）。
 *   - method 非 getter（規避 Alpine reactivity 凍結；CD-62-14 #0）。
 *   - transient preview 走私有 _rescrapeVideo，絕不寫 lightbox 的當前影片 state（CD-62-2）。
 *   - cover 只存端點回的遠端 URL 原值；proxy-image URL 由 partial 內聯建構（CD-62-14 #8）。
 *
 * 鏡像 enrichVideo（state-lightbox.js）的 _enriching → fetch enrich-single → 成功
 * refreshVideoData + toast → finally 釋放 guard 結構，差異：mode=refresh_full、
 * overwrite_existing=true、帶 source、guard 名 _rescraping。
 */

import { pathToDisplay } from '@/components/path-utils.js';
// TASK-113c-T8：預覽封面的 error-time fallback。決策的單一所有者在 shared/，
// 因為本檔（shared/）不能 import pages/——見 TASK-113c-T8「技術要點」。
import {
    isStaleCoverError,
    resolveResultCoverUrl,
    shouldFallbackToCover,
} from '@/shared/cover-fallback.js';

// 僅供 node:test 直接測邊界；其他頁面不得 import
export function stripNumPrefixes(title, number) {
    if (!title || !number) return title || '';
    const escaped = String(number).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const pattern = new RegExp('^(?:\\[' + escaped + '\\]|' + escaped + '(?![0-9A-Za-z]))[\\s\\-_]*', 'i');
    let s = String(title);
    while (s) {
        const nxt = s.replace(pattern, '');
        if (nxt === s) break;
        s = nxt;
    }
    return s;
}

/** 168e-T11：由 SSR bootstrap 全域灌 rescrapeCfAvail 初值（缺欄位 → 全預設；sites 非陣列 → null 維持 fail-open）。 */
function _seedCfAvail() {
    const adv = window.__ADVANCED_SEARCH__ || {};
    return {
        available: !!adv.cf_transport_available,
        sites: Array.isArray(adv.cf_sites) ? adv.cf_sites : null,
        preparing: Array.isArray(adv.cf_preparing) ? adv.cf_preparing : [],
        inShell: !!adv.in_shell,
    };
}

export function rescrapeState() {
    return {
        // ── 彈窗狀態（平鋪，對齊 partial 綁定 + mockup） ──
        // ── TASK-113c-T8：預覽封面 error-time fallback ──
        // metatube 斷線後 preview_cover_url 立即 403，但同一筆 rescrapePreview 裡的
        // cover 常常還能用。彈窗原本連 @error 都沒有＝失敗就停在破圖。
        // 與 search 頁三個顯示點共用同一組純函式（單一決策所有權）。

        /** 預覽圖要顯示哪個 URL（原始 URL；proxy 包裹留在 partial，CD-62-14 #8）。 */
        resolveRescrapeCoverUrl() {
            return resolveResultCoverUrl(this.rescrapePreview);
        },

        /** 預覽圖載入失敗 → 若還有 cover 可退就退一次。 */
        handleRescrapePreviewError(event) {
            const preview = this.rescrapePreview;
            if (!preview) return;
            // stale guard：彈窗的 <img> 跨候選重用（切版本 / 換來源都只換 rescrapePreview
            // 的內容）。遲到的失敗事件若寫到新的那一筆上，那一筆會停在 cover。
            const actualSrc = (event && event.target && event.target.getAttribute('src')) || '';
            if (isStaleCoverError(actualSrc, resolveResultCoverUrl(preview))) return;
            if (shouldFallbackToCover(preview)) preview._previewFailed = true;
            // 兩者皆失敗：維持既有外觀（彈窗本來就沒有錯誤 placeholder）。
            // 新增錯誤 UI 是 UX 決定，不在本 task（T8 Non-goals）。
        },

        rescrapeOpen: false,
        rescrapeStep: 'pick',              // 'pick' | 'preview'
        rescrapeEntryPoint: 'lightbox',    // 'lightbox' | 'search' | 'switch-source'
        rescrapeFrame: null,
        rescrapeNumber: '',
        rescrapeOriginalFilename: '',
        // 74a US2：init 即從 SSR bootstrap 灌入（rescrapeState() 在 mergeState 時呼叫，
        // 早於此的 _advanced_search_bootstrap.html 已設好 window.__ADVANCED_SEARCH__）。
        // 結果面板來源膠囊在 picker 開啟前就要 _resolveSourceName，故不能等 openRescrape 才填，
        // 否則膠囊顯示 raw id（'javbus'）而非顯示名（'JavBus'）。openRescrape 仍每次重灌（belt-and-suspenders）。
        rescrapeSources: (window.__ADVANCED_SEARCH__ && window.__ADVANCED_SEARCH__.sources) || [],
        // 168e-T11：CF 可用性分片（window.__ADVANCED_SEARCH__ 只當 SSR seed；onCfPillClick 重查成功後整物件重賦值，
        // 讓 :class／:title 立即重算）。inShell 本 task 只 seed、不消費。
        rescrapeCfAvail: _seedCfAvail(),
        rescrapeLoadingSource: null,       // string | null（明確，:disabled 純 boolean）
        rescrapePreviewNumber: '',
        rescrapePreview: null,             // transient（CD-62-2）
        rescrapeNotFound: false,
        rescrapeAccessError: null,         // {kind: 'refused'|'unreachable', source} | null；與 rescrapeNotFound 互斥
        rescrapeCustomError: null,         // {kind: 'not_found'|'parse_empty'|'refused', source, message} | null；與前兩者互斥
        rescrapeCustomApplicable: {},      // {[custom:<id>]: bool}；後端判斷，undefined＝請求未回（一律可點）
        rescrapeCustomApplicableGen: 0,    // 旁支 fetch 世代（FE-TIMING-08）
        rescrapeCustomDebounce: null,      // 番號輸入停手 300ms 計時器
        rescrapeCandidates: [],            // CD-86-6：多版本候選陣列；單版本/非 javlib 為 []
        rescrapeVersionIdx: 0,             // 當前 preview 游標
        rescrapeCfWaiting: false,          // 70-T6: CF 等待態（polling 中）
        rescrapePreserveTitle: true,       // 154a-T2: 保留標題勾選
        _cfPollHandle: null,               // 70-T6: setInterval handle；null = 未 polling
        _cfPollSourceId: null,             // T4: 這次 CF poll 的觸發來源；cancelCfPoll 零參數讀它

        // ── private ──
        _rescraping: false,                // commit 連點 guard（鏡像 _enriching）
        _rescrapeVideo: null,              // commit 時 refreshVideoData 對象（私有，非 lightbox 當前 state）
        _rescrapeCommitSource: null,       // 進 preview 用的 source（commit 沿用，auto→null 映射前原值）
        _rescrapeOpenGen: 0,               // 168d-fix-T2：開窗世代，openRescrape／closeRescrape 各遞增；onCfPillClick 重查回來後比對，窗已換就不動作
        _switchTarget: null,               // 62c-3：switch-source 入口長壓開窗當下捕捉的 target slot（{listMode,fileIndex,arr,idx,number}），async race 防覆蓋錯卡

        /**
         * 開啟彈窗（62b-1 wire ⚙ / 🔍 長壓呼叫；search 入口傳 video=null）。
         */
        openRescrape(video, entryPoint = 'lightbox') {
            this._rescrapeOpenGen++;
            this.rescrapeOpen = true;
            this.rescrapeStep = 'pick';
            this.rescrapeEntryPoint = entryPoint;
            this.rescrapeNumber = (video && video.number) || '';
            this.rescrapeOriginalFilename = (video && video.path)
                ? pathToDisplay(video.path).split(/[\\/]/).pop()
                : '';
            this.rescrapeSources = (window.__ADVANCED_SEARCH__ && window.__ADVANCED_SEARCH__.sources) || [];
            this.rescrapePreviewNumber = '';
            this.rescrapePreview = null;
            this.rescrapeCandidates = [];
            this.rescrapeVersionIdx = 0;
            this.rescrapeLoadingSource = null;
            this._clearRescrapeErrors();
            this.rescrapePreserveTitle = true;
            this._rescrapeVideo = video;
            this._switchTarget = null;     // 62c-3：每次開窗先清；switch-source 入口由 openSwitchSourcePicker 隨後捕捉
            this.rescrapeCustomApplicable = {};
            // search 入口是 openRescrape(null,'search'); rescrapeNumber = …（番號在回傳之後才寫）⇒
            // 讀番號延到 microtask：不變式＝請求的 number 是開窗同步 tick 結束後的 rescrapeNumber。
            Promise.resolve().then(() => this.refreshRescrapeCustomApplicable());
        },

        /**
         * 62c-3 US7：結果面板 🔄 長壓開來源 picker（entryPoint 'switch-source'）。
         *
         * 在開窗的同一同步 tick 捕捉 target slot 的「容器 + 定位資訊」到 _switchTarget，
         * 供 rescrapeWithSource 的 switch-source 分支 await 回來後判 stale + 寫回（race 防覆蓋錯卡）。
         * 捕「陣列 object reference + index + 番號」而非單一元素 ref —— switchSource 是整顆替換 slot
         * （t.arr[t.idx] = variant），必須寫回該元素所在位置（差異於 result-card.js:168 captured-ref 範本的「改屬性」）。
         *
         * current() / listMode / fileList / currentFileIndex / currentIndex 為 search 元件 state，
         * 經 mergeState 後綁元件 this（result-card.js current() / navigation 既有）。
         * 番號預填當前那一筆，且可編輯（2026-05-31 放開唯讀：拖入解析錯時可在當前卡改正番號重抓）。
         */
        openSwitchSourcePicker() {
            this.openRescrape(null, 'switch-source');
            this.rescrapeNumber = (this.current()?.number || '');
            // 捕捉 target slot：file / 非-file 兩 listMode 都捕（鏡射 current() 二分支）。
            // 強化 1（Opus 審核）：連 listMode + fileIndex 一起捕，await 回來 re-resolve live array 顯式 identity 比對（情境 B）。
            const arr = (this.listMode === 'file' && this.fileList[this.currentFileIndex])
                ? this.fileList[this.currentFileIndex].searchResults
                : this.searchResults;
            this._switchTarget = {
                listMode: this.listMode,
                fileIndex: this.currentFileIndex,
                arr,
                idx: this.currentIndex,
                number: this.current()?.number,
            };
            // 183-T3b：目前檔是「無候選的空白卡」→ 在 target 上標 blank + 以 path 認檔（不比 index／物件身分）
            const blankFile = this.listMode === 'file' ? this.fileList[this.currentFileIndex] : null;
            if (blankFile && !(blankFile.searchResults?.length > 0) && blankFile.blankCard) {
                this._switchTarget.blank = true;
                this._switchTarget.filePath = blankFile.path;
            }
        },

        /**
         * builtin pill 清單（method 非 getter；enabled-first + order）。鏡像 mockup builtinSources。
         */
        rescrapeBuiltinSources() {
            return this.rescrapeSources
                .filter(s => s.type === 'builtin')
                .sort((a, b) => (b.enabled - a.enabled) || (a.order - b.order));
        },

        /**
         * metatube pill 清單（method 非 getter；鏡射 rescrapeBuiltinSources，只改 filter）。
         * 62c-5：metatube 分組 data-driven（B3 註冊 metatube SourceConfig rows 後彈窗自動長出 pill）。
         *
         * routable gate（Codex PR#47 round-2 P2-B）：metatube sources 目前後端無路由
         * （validate_source_id / search_jav dispatch 只認 auto + builtin SOURCE_ORDER）；
         * 點下去只會 not-found。B3 接 metatube route/validator 時，於來源資料補 routable=true
         * （或改用 backend-disclosed 可路由清單），pill 才長出；直到 B3 前全部 metatube 隱藏
         * （empty note 照顯示，符合 spec §5 「分組預留但空」）。
         * 不動 builtin pill 渲染（rescrapeBuiltinSources）。
         */
        rescrapeMetatubeSources() {
            return this.rescrapeSources
                .filter(s => s.type === 'metatube' && s.routable === true)
                .sort((a, b) => (b.enabled - a.enabled) || (a.order - b.order));
        },

        /**
         * 自訂來源 pill 清單（method 非 getter）。膠囊出現與否只看 routable（已通過驗收且啟用）。
         */
        rescrapeCustomSources() {
            return this.rescrapeSources
                .filter(s => s.type === 'custom' && s.routable === true)
                .sort((a, b) => (a.order - b.order));
        },

        /**
         * 向後端問「這個番號哪些自訂來源收」。判斷全在後端，JS 不鏡像 number_pattern（BE-TEST-14）。
         * 零自訂來源／空白番號不送請求；失敗視同未回（全部可點）。世代守衛丟棄過期回應。
         */
        async refreshRescrapeCustomApplicable() {
            const gen = ++this.rescrapeCustomApplicableGen;
            const number = (this.rescrapeNumber || '').trim();
            if (this.rescrapeCustomSources().length === 0 || !number) {
                this.rescrapeCustomApplicable = {};
                return;
            }
            let map = {};
            try {
                const resp = await fetch('/api/custom-sources/applicable', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ number: number }),
                });
                if (resp.ok) {
                    const data = await resp.json();
                    if (data && data.success && data.applicable && typeof data.applicable === 'object') {
                        map = { ...data.applicable };
                    }
                }
            } catch (e) {
                map = {};
            }
            if (gen !== this.rescrapeCustomApplicableGen) return;
            this.rescrapeCustomApplicable = map;
        },

        /** 番號框 @input：取消 CF poll、清三錯誤、300ms 後刷新 applicable。 */
        onRescrapeNumberInput() {
            this._clearRescrapeErrors();
            if (this.rescrapeStep === 'preview' && this.rescrapePreview) this.rescrapeBackToPick();
            else this._rescrapeDropFrame();
            if (this.rescrapeCfWaiting) this.cancelCfPoll();
            if (this.rescrapeCustomDebounce !== null) clearTimeout(this.rescrapeCustomDebounce);
            this.rescrapeCustomDebounce = setTimeout(() => {
                this.rescrapeCustomDebounce = null;
                this.refreshRescrapeCustomApplicable();
            }, 300);
        },

        /** 三種失敗狀態互斥：任何時刻至多一個為真值。 */
        _clearRescrapeErrors() {
            this.rescrapeNotFound = false;
            this.rescrapeAccessError = null;
            this.rescrapeCustomError = null;
        },

        /**
         * 118a-T9：這個 CF 來源在這台機器上有沒有活著的驗證視窗。
         *
         * cf_sites（per-site，T9 起）優先；不是陣列時 fall back 到 cf_transport_available
         * （70-T5 的全域布林）。fallback 是 fail-open —— 舊 transport 不代表它的視窗死了，
         * 把它當成不可用會讓一個能用的 JavLibrary 被灰掉。
         */
        _cfSiteLive(id) {
            const adv = this.rescrapeCfAvail;
            if (Array.isArray(adv.sites)) return adv.sites.includes(id);
            return !!adv.available;
        },

        /**
         * 118a-T9：兩種「這個 CF 來源不能用」是不同的事，訊息不能共用一句。
         *   沒有 transport（dev / 區網伺服器）→ 「僅限桌面應用程式」
         *   有 transport、但這個來源的視窗沒建起來或已被摧毀 → 「請重新啟動」
         * 後端本來就分得出這兩種（cf_transport_impl 的 _require_window vs _dead），
         * 是前端把它們壓成同一句才會出現「你人就在桌面版，卻被告知僅限桌面版」。
         */
        cfUnavailableMessageKey(siteId) {
            const adv = this.rescrapeCfAvail;
            // 168d-fix-T2：殼回報這個站的視窗「還在準備」→ 請稍候，不是請重開（站名用 includes，FE-ALPINE-14）。
            if (siteId && Array.isArray(adv.preparing) && adv.preparing.includes(siteId)) return 'showcase.rescrape.cf_window_preparing';
            if (adv.available) return 'showcase.rescrape.cf_window_restart';
            if (adv.inShell) return 'showcase.rescrape.cf_window_not_built';
            return 'showcase.rescrape.jl_desktop_only';
        },

        /**
         * 168d-fix-T2：CF 膠囊按下。快照判灰時先向伺服器重查一次（純記憶體讀、不派工），
         * 能用就直接重刮；否則依重查（失敗則快照）結果給三態 toast。不輪詢、只在按下時查。
         */
        async onCfPillClick(s) {
            if (!this.isJlUnavailable(s)) return this.rescrapeWithSource(s.id);
            const gen = this._rescrapeOpenGen;
            try {
                const resp = await fetch('/api/cf/availability', { signal: AbortSignal.timeout(3000) });
                if (!resp.ok) throw new Error('availability ' + resp.status);
                const data = await resp.json();
                // 168e-T11：整物件重賦值（Alpine 響應式），全域 __ADVANCED_SEARCH__ 只當 seed、不再被寫
                this.rescrapeCfAvail = { available: !!data.available, sites: data.sites, preparing: data.preparing || [], inShell: this.rescrapeCfAvail.inShell };
            } catch (_e) {
                // 逾時或任何錯誤：沿用快照判斷（含 cf_preparing）
            }
            // 重查期間窗已關或換開（世代變了）：全域快照已更新，但不得對「另一次開窗」動作
            if (gen !== this._rescrapeOpenGen) return;
            if (!this.isJlUnavailable(s)) return this.rescrapeWithSource(s.id);
            this.showToast(window.t(this.cfUnavailableMessageKey(s.id)), 'warning');
        },

        /**
         * 70-T5: CF 來源不可用 gate（desktop-only / standalone 限定）。
         * manual_only && is_beta = javlibrary + fc-javten（118a 起兩個，不再只有 javlibrary）；
         * 118a-T9 起改查 _cfSiteLive()（per-site），不再直接讀全域 cf_transport_available。
         * dev / server 環境：_cfSiteLive 回 false → 此 helper 回 true → pill 灰化不可點。
         */
        isJlUnavailable(s) {
            return !!(s && s.manual_only && s.is_beta && !this._cfSiteLive(s.id));
        },

        /**
         * 解析 preview 卡的來源顯示名（落差#1：端點回 source id，partial 綁 sourceName）。
         */
        _resolveSourceName(sourceId) {
            if (sourceId === 'auto') return window.t('showcase.rescrape.auto_source');
            const s = this.rescrapeSources.find(x => x.id === sourceId);
            if (s) return s.display_name_raw || s.display_name_key || s.id;
            return sourceId;
        },

        /**
         * 預覽失敗落點：後端標了被拒／連不到 → 紅字區塊；其餘（含未知字串）→ 找不到。兩者互斥。
         */
        _applyRescrapeFailure(data, sourceId) {
            const ce = data && data.custom_error;
            if (ce === 'not_found' || ce === 'parse_empty' || ce === 'refused') {
                this._clearRescrapeErrors();
                this.rescrapeCustomError = { kind: ce, source: data.source || sourceId, message: data.error || '' };
                return;
            }
            const kind = data && data.access_error;
            if (kind === 'refused' || kind === 'unreachable') {
                this._clearRescrapeErrors();
                this.rescrapeAccessError = { kind: kind, source: data.source || sourceId };
                return;
            }
            this._clearRescrapeErrors();
            this.rescrapeNotFound = true;
        },

        /**
         * 自訂來源失敗句（靜態 window.t 字面）。refused 顯示後端已產好的中文句，空才 fallback。
         */
        rescrapeCustomMessage(err) {
            if (!err) return '';
            if (err.kind === 'not_found') {
                return window.t('showcase.rescrape.custom_not_found', { source: this._resolveSourceName(err.source) });
            }
            if (err.kind === 'parse_empty') {
                return window.t('showcase.rescrape.custom_parse_failed', { source: this._resolveSourceName(err.source) });
            }
            if (err.kind === 'refused') {
                return err.message || window.t('showcase.rescrape.custom_refused', { source: this._resolveSourceName(err.source) });
            }
            return '';
        },

        /**
         * 存取錯誤的紅字訊息（靜態 window.t 字面，i18n_lint 才掃得到）。
         */
        rescrapeAccessMessage(err) {
            if (!err) return '';
            if (err.kind === 'refused') {
                return window.t('showcase.rescrape.access_refused', { source: this._resolveSourceName(err.source) });
            }
            if (err.kind === 'unreachable') {
                return window.t('showcase.rescrape.access_unreachable', { source: this._resolveSourceName(err.source) });
            }
            return '';
        },

        /**
         * 被拒且該來源標了 requires_proxy（DMM）才附建議句；不依狀態碼、不判地區。
         */
        rescrapeAccessAdvice(err) {
            if (!err) return '';
            const src = this.rescrapeSources.find(s => s.id === err.source);
            return err.kind === 'refused' && src && src.requires_proxy === true ? window.t('showcase.rescrape.access_advice_jp_ip') : '';
        },

        /**
         * pill 點擊即搜（POST /api/rescrape/preview）。
         */
        async rescrapeWithSource(sourceId) {
            if (this.rescrapeLoadingSource !== null) return;          // 連點防護
            if (this.rescrapeCfWaiting) return;                       // 等待態不可重入（防 re-entry + UX）
            // 番號格式不符的自訂來源：不送請求（undefined＝請求未回，可點）
            if (this.rescrapeCustomApplicable[sourceId] === false) return;
            if (!this.rescrapeNumber.trim()) { this._clearRescrapeErrors(); this.rescrapeNotFound = true; return; }
            // Search 入口（62c-1）：無預覽卡，繞過 /api/rescrape/preview，直接走 B1 advancedSearch
            // 整包贏（GET /api/search?...&source=），結果進正常結果區，彈窗關閉（spec US5）。
            // CD-86-8 / T4：manual_only（javlibrary / fc-javten）不早 return，繼續走 fetch preview。
            // 查不到來源（.find → undefined）與非 CF 來源一樣走 advancedSearch。
            // 番號回寫 searchQuery：讓彈窗內改番號生效（advancedSearch 讀 this.searchQuery）。
            if (this.rescrapeEntryPoint === 'search') {
                const s = this.rescrapeSources.find(x => x.id === sourceId);
                if (!(s && s.manual_only)) {
                    // 其他 source / 查不到：維持原路（advancedSearch 整包贏）
                    this.searchQuery = this.rescrapeNumber.trim();
                    this.closeRescrape();
                    await this.advancedSearch(sourceId);  // 'auto' 直接傳給 /api/search（後端 merger）
                    return;
                }
                // manual_only：不早 return，繼續走 fetch preview（CD-86-8）
            }
            // 74a US2：switch-source 入口點「自動」= 直接 cycle（picker 關閉 + switchSource 循環）
            // spec-74 §US2：picker「自動」= 原本 🔄 tap 的「換到下一個來源」循環功能。
            // 必須在 POST /api/rescrape/preview fetch 之前短路（DROP：switch-source + auto 不再打 preview）；
            // 具體 source pick 不受影響，繼續走下面 fetch + in-place replace 分支。
            if (!this._switchTarget?.blank && this.rescrapeEntryPoint === 'switch-source' && sourceId === 'auto') {
                this.closeRescrape();
                await this.switchSource();
                return;
            }
            this._clearRescrapeErrors();
            this.rescrapeLoadingSource = sourceId;
            const previewNumber = this.rescrapeNumber.trim();
            this.rescrapePreviewNumber = previewNumber;
            const gen = this._rescrapeOpenGen;   // 168e-T11：await 之後窗已換 → 丟棄（FE-TIMING-08）
            try {
                const resp = await fetch('/api/rescrape/preview?manual=1', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        number: previewNumber,
                        source: sourceId,
                        skip_format_check: true,
                    }),
                });
                const data = await resp.json();
                if (gen !== this._rescrapeOpenGen) return;   // I-12 preview
                // 70-T6（P2 fix）: cf_needed / cf_unavailable 統一在所有入口分支之前處理——
                // 原本只在 showcase 分支處理，導致 switch-source 入口收到 {cf_needed:true} 時
                // 因 data.success falsy 而落入 rescrapeNotFound=true，CF flow 從未觸發。
                // 上移後：search 已在函式頂端 early-return，不受影響；switch-source / showcase
                // 兩條路徑皆能正確進入 CF flow。finally 確保 rescrapeLoadingSource=null，retry 可進行。
                if (data && data.cf_needed) {
                    this.rescrapeCfWaiting = true;
                    this._pollCfThenRetry(this.rescrapeNumber.trim(), sourceId);
                    return;
                }
                if (data && data.cf_unavailable) {
                    this.showToast(window.t(this.cfUnavailableMessageKey()), 'warning');
                    return;
                }
                // 62c-3 US7：switch-source 入口（在 showcase 分支之前判斷）。找到 → 只替換捕捉的當前卡 slot
                // （不重設結果列、currentIndex 不歸零、無 ✓/✗ commit）+ seed cycle state；找不到 → 沿用 not-found。
                // 2026-05-31：番號改為可編輯（拍板放開唯讀），故 stale 比對仍用捕捉的原 t.number
                // （await 回來時 slot 尚未替換、仍持有舊番號），但 seed 改用 variant.number
                // （替換後當前卡顯示的番號 = 下次 tap 查 switchStateMap 的 key；用編輯後實際抓回的番號才對得上）。
                if (this.rescrapeEntryPoint === 'switch-source') {
                    if (data && data.success) {
                        // T7: 多版本 → 進 preview + 切換器（不靜默取 [0]）
                        if (data.candidates && data.candidates.length > 1) {
                            const previewSourceId = sourceId === 'auto' ? (data._source || data.source || sourceId) : sourceId;
                            const _previewSrc = this.rescrapeSources.find(x => x.id === previewSourceId);
                            this.rescrapeCandidates = data.candidates;
                            this.rescrapeVersionIdx = 0;
                            this.rescrapePreview = {
                                ...data.candidates[0],
                                sourceName: this._resolveSourceName(previewSourceId),
                                sourceCensored: _previewSrc?.is_censored ?? true,
                            };
                            this._rescrapeCommitSource = sourceId;
                            this.rescrapeStep = 'preview';   // 不關窗
                            return;
                        }
                        // 單版本 → 現有靜默 in-place 替換（race/stale 檢查保留）
                        // ── race 防覆蓋錯卡：await 回來判 slot 是否還在原位（強化 1：含 liveArr 顯式 identity 比對）──
                        const t = this._switchTarget;
                        // 183-T3b：空白卡（t.arr 是空陣列，走下面 stale 判定必被丟棄）→ 先岔出去掛回開窗那個檔
                        if (t && t.blank) {
                            const blankVariant = (() => {
                                if (data.candidates && data.candidates.length > 0) {
                                    const { success: _s, ...c } = { success: true, ...data.candidates[0] };
                                    return c;
                                }
                                const { success, ...v } = data;
                                return v;
                            })();
                            if (this._adoptIntoBlankFile(t, blankVariant)) {
                                window.SearchUI?.seedSwitchState?.(blankVariant.number || t.number, sourceId, blankVariant);
                            }
                            this.closeRescrape();
                            return;
                        }
                        const liveArr = (t && t.listMode === 'file' && this.fileList[t.fileIndex])
                            ? this.fileList[t.fileIndex].searchResults
                            : this.searchResults;
                        const stale = !t
                            || liveArr !== t.arr                                   // 情境 B：結果列被新搜尋整包換掉 → 顯式丟棄
                            || !Array.isArray(t.arr)
                            || t.idx < 0 || t.idx >= t.arr.length
                            || (t.arr[t.idx] && t.arr[t.idx].number !== t.number);  // 番號比對：防同位置已被別筆佔據
                        if (!stale) {
                            // T7：單版本 fallback——多版本（length>1）已於上方提前 return 進 preview，
                            // 此處只處理單版本（candidates 無或 length===1）→ 取唯一筆替換。
                            const variant = (() => {
                                if (data.candidates && data.candidates.length > 0) {
                                    const { success: _s, ...c } = { success: true, ...data.candidates[0] };
                                    return c;
                                }
                                const { success, ...v } = data;
                                return v;
                            })();
                            t.arr[t.idx] = variant;                               // 整顆替換（對齊 ui.js:248）
                            this._candidateReplaceSeq++;                          // 訊號給 pendingEditWatchKey 偵測原地替換 → 觸發哨兵關 stale 編輯框（PR#116 P2）
                            this._resetCoverState?.();                            // cover 可能變（對齊 ui.js:250）
                            this.saveState?.();                                   // 持久化寫回（對齊 ui.js:259 tap 路徑；防 session restore 回舊卡）。optional-chain：mixin 共用 showcase，switch-source 僅 search 觸發
                            window.SearchUI?.seedSwitchState?.(variant.number || t.number, sourceId, variant);  // 鎖定#4：下次 tap 從選定來源接續（用替換後實際番號 key，對齊編輯番號後的當前卡）
                        }
                        // stale → 靜默丟棄（不寫 detached 陣列、不誤 seed）；非 stale → 已寫回。一律關窗。
                        this.closeRescrape();
                        return;
                    }
                    this._applyRescrapeFailure(data, sourceId);
                    return;
                }
                // Showcase（lightbox）/ search+javlib：找到 → 換頁 preview；找不到 → 留 pick
                // （cf_needed / cf_unavailable 已在上方統一提前處理，此處不再重複）
                if (data && data.candidates && data.candidates.length > 1) {
                    // CD-86-6：多版本——填 candidates 短狀態 + 進 preview（含 search 入口，CD-86-8）
                    const previewSourceId = sourceId === 'auto' ? (data._source || data.source || sourceId) : sourceId;
                    const _previewSrc = this.rescrapeSources.find(x => x.id === previewSourceId);
                    this.rescrapeCandidates = data.candidates;
                    this.rescrapeVersionIdx = 0;
                    this.rescrapePreview = {
                        ...data.candidates[0],
                        sourceName: this._resolveSourceName(previewSourceId),
                        sourceCensored: _previewSrc?.is_censored ?? true,
                    };
                    this._rescrapeCommitSource = sourceId;
                    this.rescrapeStep = 'preview';
                } else if (data && data.success) {
                    // 單版本：search / lightbox 共用 preview 邏輯（CD-86-8 對齊）。
                    // 86 修正：search 單版本不再於此靜默 _commitSearchResults + closeRescrape
                    // （一閃就關，使用者回報「直接跳過」），改 fall through 進 preview 卡（無切換器、
                    // 有 T4「採用此版本」✓ 鈕，x-show="rescrapeEntryPoint==='search'"）。採用由
                    // rescrapeConfirm 的 search 分支處理（已含 searchQuery/currentQuery 同步 + _commitSearchResults）。
                    // lightbox（現況）：74b US3：預覽膠囊顯示「實際刮到的源」+ 有碼/無碼上色。
                    // lightbox + auto 也會進 preview（無 early return）→ auto 時用後端
                    // 回傳的實際源（data._source）解析，否則顯示「自動」+藍 fallback、無法辨識
                    // 實際源（違背 US3「截圖辨識用了哪個源」）。
                    const previewSourceId = sourceId === 'auto' ? (data._source || data.source || sourceId) : sourceId;
                    const _previewSrc = this.rescrapeSources.find(x => x.id === previewSourceId);
                    this.rescrapePreview = {
                        ...data,
                        sourceName: this._resolveSourceName(previewSourceId),
                        sourceCensored: _previewSrc?.is_censored ?? true,  // 找不到 → fallback 有碼藍（同 US2 安全預設）
                    };
                    this._rescrapeCommitSource = sourceId;
                    this.rescrapeStep = 'preview';
                } else {
                    this._applyRescrapeFailure(data, sourceId);
                }
            } catch (e) {
                if (gen !== this._rescrapeOpenGen) return;
                this._clearRescrapeErrors();
                this.rescrapeNotFound = true;
            } finally {
                if (gen === this._rescrapeOpenGen) this.rescrapeLoadingSource = null;
            }
        },

        /**
         * CD-86-6：是否有多版本候選（切換器顯示條件）。
         */
        rescrapeHasVersions() {
            return this.rescrapeCandidates.length > 1;
        },

        /**
         * CD-86-6：切換版本游標（clamp + 重綁 preview/sourceName/sourceCensored）。
         * @param {number} delta - +1 下一版 / -1 上一版
         */
        rescrapeVersionGo(delta) {
            const len = this.rescrapeCandidates.length;
            if (len <= 1) return;
            const newIdx = Math.max(0, Math.min(len - 1, this.rescrapeVersionIdx + delta));
            if (newIdx === this.rescrapeVersionIdx) return;
            this.rescrapeVersionIdx = newIdx;
            const candidate = this.rescrapeCandidates[newIdx];
            const previewSourceId = this._rescrapeCommitSource === 'auto'
                ? (candidate._source || candidate.source || this._rescrapeCommitSource)
                : this._rescrapeCommitSource;
            const _previewSrc = this.rescrapeSources.find(x => x.id === previewSourceId);
            this.rescrapePreview = {
                ...candidate,
                sourceName: this._resolveSourceName(previewSourceId),
                sourceCensored: _previewSrc?.is_censored ?? true,
            };
        },

        /** lightbox 預覽的 ✗：放大鏡入口直接關窗，其餘回上一步。 */
        rescrapeCancelPreview() {
            if (this.rescrapeFrame && this.rescrapeFrame.origin === 'magnifier') return this.closeRescrape();
            return this.rescrapeBackToPick();
        },

        rescrapeTargetFilename() {
            return this._rescrapeVideo?.path ? pathToDisplay(this._rescrapeVideo.path).split(/[\\/]/).pop() : '';
        },

        _rescrapeDropFrame() {
            const hadFrame = !!this.rescrapeFrame;
            if (this.rescrapeFrame?.imageUrl && typeof URL !== 'undefined') URL.revokeObjectURL(this.rescrapeFrame.imageUrl);
            this.rescrapeFrame = null;
            if (hadFrame) this.rescrapePreserveTitle = true;
        },

        /**
         * 回上一步（保留 number + sources，清 preview 讓用戶重選源）。
         */
        rescrapeBackToPick() {
            this._rescrapeDropFrame();
            this.rescrapePreviewNumber = '';
            this.rescrapeStep = 'pick';
            this.rescrapePreview = null;
            this.rescrapeCandidates = [];
            this.rescrapeVersionIdx = 0;
            this._clearRescrapeErrors();
        },

        /**
         * 154a-T2: 取得當前影片標題剝除番號前綴後的片名本體。
         */
        rescrapeCurrentTitleStripped() {
            return stripNumPrefixes(this._rescrapeVideo?.title || '', this._rescrapeVideo?.number || '');
        },

        /**
         * 154a-T2: 是否顯示「保留目前標題」勾選（lightbox 入口 + 兩側皆剝前綴比較）。
         */
        rescrapeShowPreserveTitle() {
            if (this.rescrapeFrame) return false;
            if (this.rescrapeEntryPoint !== 'lightbox') return false;
            if (!this._rescrapeVideo || !this.rescrapePreview) return false;
            const numberChanged = (this.rescrapePreviewNumber || this.rescrapeNumber || '').trim().toUpperCase() !== (this._rescrapeVideo.number || '').toUpperCase();
            if (numberChanged) return false;
            const currentStripped = this.rescrapeCurrentTitleStripped().trim();
            if (!currentStripped) return false;
            const newStripped = stripNumPrefixes(
                this.rescrapePreview.title || '',
                this.rescrapePreview.number || this.rescrapeNumber || '',
            ).trim();
            return currentStripped !== newStripped;
        },

        /**
         * ✓ commit — 自包含覆蓋寫入（POST /api/enrich-single）。鏡像 enrichVideo。
         * CD-86-9/14：search 入口採用選定版本進搜尋結果，不打 enrich-single，不顯示不可逆警告。
         */
        async rescrapeConfirm() {
            if (this._rescraping) return;                            // 連點防護
            if (this.rescrapeCfWaiting) return;                      // P2-2：CF 等待中不可重入（鏡射 rescrapeWithSource :161）
            this._rescraping = true;
            const gen = this._rescrapeOpenGen;   // 168e-T11：enrich await 之後窗已換 → 丟棄結果卡側動作
            try {
                if (this.rescrapeEntryPoint === 'search') {
                    // CD-86-9/14：採用選定版本進搜尋結果，不打 enrich-single，不顯示不可逆警告
                    if (!this.rescrapePreview) { return; }
                    // CD-86-P2：同步 searchQuery / currentQuery（對齊非 javlib 路徑 :167 + advancedSearch :38）
                    this.searchQuery = this.rescrapeNumber.trim();
                    this.currentQuery = this.rescrapeNumber.trim();
                    // strip preview-only extras（success/sourceName/sourceCensored）不讓其流入 result row。
                    // T8 P1（Codex PR#128 round-4）：`_previewFailed` 也必須剝除——它是**彈窗這一次
                    // 顯示**的暫態旗標（rescrapePreview 依 CD-62-2 是 transient），不是資料。
                    // 漏剝的話：彈窗裡預覽失敗過一次 → 採用後那一筆 result 帶著旗標進 searchResults
                    // → saveState() 持久化 → 即使 metatube 已恢復，那一筆仍永遠停在 cover。
                    const { success: _s, sourceName: _sn, sourceCensored: _sc,
                            _previewFailed: _pf, ...adopted } = this.rescrapePreview;
                    this._commitSearchResults?.({ data: [adopted], mode: 'exact', has_more: false, actress_profile: null });
                    this.closeRescrape();
                    return;
                }
                // T7: switch-source 入口採用選定版本做 in-place 替換（不打 enrich-single，不 _commitSearchResults）
                if (this.rescrapeEntryPoint === 'switch-source') {
                    if (!this.rescrapePreview) { return; }
                    const t = this._switchTarget;
                    // 183-T3b：空白卡 → 先岔出去掛回開窗那個檔（不走下面 stale 判定）
                    if (t && t.blank) {
                        const { success: _s, sourceName: _sn, sourceCensored: _sc,
                                _previewFailed: _pf, ...blankVariant } = this.rescrapePreview;
                        if (this._adoptIntoBlankFile(t, blankVariant)) {
                            window.SearchUI?.seedSwitchState?.(blankVariant.number || t.number, this._rescrapeCommitSource, blankVariant);
                        }
                        this.closeRescrape();
                        return;
                    }
                    // 採用當下重驗 stale（鏡射 rescrapeWithSource :220-228）
                    const liveArr = (t && t.listMode === 'file' && this.fileList[t.fileIndex])
                        ? this.fileList[t.fileIndex].searchResults : this.searchResults;
                    const stale = !t || liveArr !== t.arr || !Array.isArray(t.arr)
                        || t.idx < 0 || t.idx >= t.arr.length
                        || (t.arr[t.idx] && t.arr[t.idx].number !== t.number);
                    if (!stale) {
                        // T8 P1：同上剝除 `_previewFailed`（本分支還顯式 saveState()，
                        // 漏剝會直接寫進 sessionStorage）。
                        const { success: _s, sourceName: _sn, sourceCensored: _sc,
                                _previewFailed: _pf, ...variant } = this.rescrapePreview;
                        t.arr[t.idx] = variant;                          // in-place 替換選定版本
                        this._candidateReplaceSeq++;                     // 訊號給 pendingEditWatchKey 偵測原地替換 → 觸發哨兵關 stale 編輯框（PR#116 P2）
                        this._resetCoverState?.();
                        this.saveState?.();
                        window.SearchUI?.seedSwitchState?.(variant.number || t.number, this._rescrapeCommitSource, variant);
                    }
                    this.closeRescrape();                                 // stale 靜默丟棄；非 stale 已替換。一律關窗
                    return;
                }
                // lightbox（現況）：需既有檔
                if (!this.rescrapePreview) return;
                if (!this._rescrapeVideo || !this._rescrapeVideo.path) return;
                const video = this._rescrapeVideo;   // await 前捕捉：窗換了仍刷新「那一片」
                const commitSource = (this._rescrapeCommitSource === 'auto') ? null : this._rescrapeCommitSource;
                const resp = await fetch('/api/enrich-single?manual=1', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        file_path: this._rescrapeVideo.path,
                        number: (this.rescrapePreviewNumber || this.rescrapeNumber).trim(),
                        source: commitSource,                        // auto→null 映射
                        mode: 'refresh_full',                        // CD-62-0/4：固定覆蓋
                        overwrite_existing: true,                    // CD-62-4：唯一合法組合
                        write_nfo: true,
                        write_cover: true,
                        detail_url: this.rescrapePreview?.url || null,  // CD-86-13: 取 .url 非 .detail_url
                        readonly_action: 'rescrape',                    // T4: 無條件送（非唯讀端後端忽略，CD-104-5）
                        preserve_title: this.rescrapeShowPreserveTitle() && this.rescrapePreserveTitle,
                        skip_format_check: true,                        // 進階入口：後端只對明確 javdb 放寬
                    }),
                });
                const result = await resp.json();
                // 窗已換：寫檔其實成功 → 只靜默刷新舊片資料，不 toast、不關窗、不動新窗
                // 失敗但封面已經換了（資料檔沒存成）也要重讀，畫面不停在舊圖
                if ((result.success || result.cover_written) && gen !== this._rescrapeOpenGen) await this.refreshVideoData?.(video);
                // pre-merge P3-1：寫檔失敗的 toast 不受世代守衛壓制（不碰新窗狀態）
                if (!result.success && !result.cf_needed && !result.cf_unavailable && gen !== this._rescrapeOpenGen) {
                    this.showToast(result.error || window.t('showcase.rescrape.fail'), 'error');
                }
                if (gen !== this._rescrapeOpenGen) return;   // I-12 confirm
                // P2-2（Codex PR#89）：confirm 寫檔分支也接 CF——T2 後 javlibrary && detail_url 會走後端
                // detail 重抓分支，若預覽→確認之間 CF session 過期，後端回 {cf_needed} / {cf_unavailable}
                // （已 begin_solve）。鏡射 preview（rescrapeWithSource :203-211）：不接 → 卡在模糊「失敗」
                // 且 CF flow 不啟動。cf_needed 啟動既有等待輪詢（_pollCfThenRetry 解完 CF 後重跑 preview，
                // 使用者再按確認）——對不可逆寫檔，CF 後強制重新確認比靜默自動寫入更安全。
                // 在判 success/失敗之前處理。順序對齊 preview（cf_needed 先、cf_unavailable 後）。
                if (result.cf_needed) {
                    this.rescrapeCfWaiting = true;
                    this._pollCfThenRetry(this.rescrapeNumber.trim(), this._rescrapeCommitSource);
                    return;
                }
                if (result.cf_unavailable) {
                    this.showToast(window.t(this.cfUnavailableMessageKey()), 'warning');
                    return;
                }
                if (result.success) {
                    await this.refreshVideoData?.(this._rescrapeVideo);   // CD-62-5（showcase 有、search 無）
                    if (gen !== this._rescrapeOpenGen) return;   // I-12 confirm-refresh
                    if (result.cover_written === false) this.showToast(window.t('showcase.rescrape.success_no_cover'), 'warning');
                    else this.showToast(window.t('showcase.rescrape.success'), 'success');
                    this.closeRescrape();
                } else {
                    this.showToast(result.error || window.t('showcase.rescrape.fail'), 'error');
                    if (result.cover_written) await this.refreshVideoData?.(this._rescrapeVideo);
                }
            } catch (e) {
                if (gen !== this._rescrapeOpenGen) {
                    this.showToast(window.t('showcase.rescrape.fail'), 'error');   // pre-merge P3-1：失敗仍告知，不碰新窗
                    return;
                }
                this.showToast(window.t('showcase.rescrape.fail'), 'error');
            } finally {
                this._rescraping = false;
            }
        },

        /**
         * 70-T6: poll /api/cf/status 直到就緒，再 auto-retry 同番號。
         * MAX_POLLS=150（150 × 2s = 300s = 5 分鐘）。
         */
        _pollCfThenRetry(number, sourceId) {
            if (this._cfPollHandle !== null) {   // 防覆寫洩漏：清掉任何既有 poll
                clearInterval(this._cfPollHandle);
                this._cfPollHandle = null;
            }
            this._cfPollSourceId = sourceId;
            const gen = this._rescrapeOpenGen;   // 168e-T11：在途輪詢回呼落地時窗已換 → 不動作
            const MAX_POLLS = 150;          // 150 × 2s = 300s = 5 分鐘
            let pollCount = 0;
            this._cfPollHandle = setInterval(async () => {
                pollCount++;
                if (pollCount >= MAX_POLLS) {
                    this.cancelCfPoll();    // 逾時走 cancel 流程
                    return;
                }
                try {
                    const resp = await fetch('/api/cf/status?key=' + encodeURIComponent(sourceId));
                    const data = await resp.json();
                    if (gen !== this._rescrapeOpenGen) return;   // I-12 poll
                    if (data && data.unavailable) {   // CD-70c-3: transport dead/unavailable → stop polling now
                        this.cancelCfPoll();           // clearInterval + POST /api/cf/abandon (emits 通知)
                        return;
                    }
                    if (data && data.ready) {
                        clearInterval(this._cfPollHandle);
                        this._cfPollHandle = null;
                        this._cfPollSourceId = null;
                        this.rescrapeCfWaiting = false;
                        // retry 同番號、同觸發來源
                        await this.rescrapeWithSource(sourceId);
                    }
                } catch (_) { /* network 暫時失敗，繼續 poll */ }
            }, 2000);
        },

        /**
         * 70-T6: 取消 CF poll（clearInterval + POST /api/cf/abandon）。
         * 用於：逾時、用戶點 Cancel 鈕、番號 input 改動。
         * 注意：closeRescrape 只做 clearInterval，不 POST abandon（關窗 ≠ 顯式取消）。
         */
        cancelCfPoll() {
            if (this._cfPollHandle !== null) {
                clearInterval(this._cfPollHandle);
                this._cfPollHandle = null;
            }
            this.rescrapeCfWaiting = false;
            const sourceId = this._cfPollSourceId;
            this._cfPollSourceId = null;
            // 沒有 sourceId 不得 POST——後端 key 預設 javlibrary，不帶 key 等於放棄別人的驗證。
            if (sourceId) {
                fetch('/api/cf/abandon?key=' + encodeURIComponent(sourceId), { method: 'POST' }).catch(() => {});
            }
        },

        /**
         * 關閉彈窗（reset transient；_rescrapeVideo/_rescrapeCommitSource 下次 open 覆寫）。
         */
        closeRescrape() {
            this._rescrapeOpenGen++;
            if (typeof this.frameSearchOnClose === 'function') this.frameSearchOnClose();
            // 70-T6: 清 CF poll handle（關窗不 POST abandon，語意不同）
            if (this._cfPollHandle !== null) {
                clearInterval(this._cfPollHandle);
                this._cfPollHandle = null;
                this.rescrapeCfWaiting = false;
            }
            this._cfPollSourceId = null;
            if (this.rescrapeCustomDebounce !== null) {
                clearTimeout(this.rescrapeCustomDebounce);
                this.rescrapeCustomDebounce = null;
            }
            this.rescrapeCustomApplicableGen++;
            this.rescrapeCustomApplicable = {};
            this.rescrapeOpen = false;
            this.rescrapeStep = 'pick';
            this.rescrapePreviewNumber = '';
            this.rescrapePreview = null;
            this.rescrapeCandidates = [];
            this.rescrapeVersionIdx = 0;
            this._clearRescrapeErrors();
            this.rescrapeLoadingSource = null;
            this._switchTarget = null;     // 62c-3：關窗清掉捕捉的 slot（switch-source 入口）
        },
    };
}
