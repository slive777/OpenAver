import { arrangeWall, recordWall, linkRepath } from './wall-order.js';
import { carryViewFlags } from '@/shared/carry-view-flags.js';
import { buildPickTierList, formatPickPillText } from '@/shared/pick-tier.js';
/**
 * state-videos.js — Showcase ESM（54b-T1b）
 *
 * 影片資料流：fetchVideos / filter / sort / paginate / animate。
 * 無 data 初始值（全部在 stateBase 已有）。
 * 從 state-base.js import 共用大陣列（F1：移出 Alpine reactive scope）。
 */

import { _videos, _allVideos, _filteredVideos, _nameToGroup, _tagToGroup, _setVideos, _setAllVideos, _setFilteredVideos, _setVideosReady, _videosReady, _recomputeAllBadges, _recomputeCardActorAges, _setHiddenTagKeys } from '@/showcase/state-base.js';
import { workTagsOf as _workTagsOf } from '@/shared/tag-display.js';
import { applyCellFocal } from '@/shared/focal-cell.js';
import { openLocal } from '@/shared/open-local.js';
import { playVideoVr } from '@/shared/play-video-vr.js';
import { normalizePillValue, buildPillPredicate } from '@/shared/pill-filter.js';
import { isDigitsOnlySearch } from '@/shared/digits-only-search.js';
import { buildFreeTextMatcher } from '@/shared/free-text-match.js';
import { RESOLUTION_TIERS, tierRank } from '@/shared/resolution-tier.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
// TASK-198b-T6：一部作品多版本的純函式（CD-198b-8／9）。牆上每格是「作品」，不是檔案。
import { normalizeWorkItem, versionsOf, sameWork, holdsFile, pickDisplayVersion, sortSource, workMtime } from './work-versions.js';
import { seededRank } from '@/shared/place-memory.js';
// TASK-124a-T2：發售日 pill 浮層狀態機直接呼叫的 T1 六支純函式中的五支
// （matchesReleasePill 屬 pill-filter.js 內部使用，state 層不直接呼叫）。
import { parseReleaseKey, parseEndpoint, expandPill, composeEndpoint, videoYearRange } from '@/shared/release-window.js';

// TASK-195-T9（195d／CD-195-16）＋ TASK-221c-T1：手打字折疊白名單，不含 pick。
const FOLD_SEARCH_DIMS = ['actress', 'maker', 'series', 'director', 'label', 'tag'];
// TASK-124a-T2：鏡射 state-actress.js 的 _trimOrNull（模組私有，無法 import，各自一份）。
function _trimOrNull(v) {
    if (v == null) return null;
    var s = String(v).trim();
    return s === '' ? null : s;
}

// TASK-124a-T2：鏡射 state-actress.js 的 _pillFieldValue：isBad 來自 markup @input 寫入的
// validity.badInput，有字但取不到值 ≠ 空（has 涵蓋 badInput）。
function _releaseFieldValue(rawText, isBad) {
    if (isBad) return { has: true, raw: null };
    var t = _trimOrNull(rawText);
    return { has: t != null, raw: t };
}

export function stateVideos() {
    let wallOrder = null;
    let tableScrollLeft = null;
    let tableRestorePending = false;
    return {
        _randomSeed: null,     // 227d：影片隨機排序的種子
        _appliedSearch: null,  // 230-T2：上次套用的字（null＝還沒套用過）

        // --- 99a-T2: 揭露 applyCellFocal 供 F1 grid template @load / $watch 呼叫（load-gated，
        // aspect-aware object-position；取代舊 focalStyle 的 reactive :style binding，見 98b-T6 姊妹
        // gotcha：naturalWidth 在 decode 完成前恆為 0，reactive binding 不會因 load 事件重跑）---
        applyCellFocal,
        workTagsOf(video) { return _workTagsOf(video); },

        // --- API 呼叫 ---
        async fetchVideos() {
            this.loading = true;
            this.error = '';
            try {
                const resp = await fetch('/api/showcase/videos?for=web');
                if (!resp.ok) {
                    if (this.msActive) return false; // 233b-T5 匯合點 3（HTTP 失敗）
                    _videos.length = 0;
                    _allVideos.length = 0;      // 195b-T4：全庫與被藏片數同步歸零
                    this.hiddenCount = 0;
                    this.videoCount = 0;
                    _filteredVideos.length = 0;
                    this.filteredCount = 0;
                    this.error = window.t('showcase.error.server_error', { status: resp.status });
                    _setVideosReady(false);
                    this._refreshActressDerived?.();   // 199b-T4b：片庫失敗 → 女優片數回 null，不殘留上次的數字
                    return;
                }
                const data = await resp.json();
                if (this.msActive) return false; // 233b-T5 匯合點 3（回應）
                if (!data.success) {
                    _videos.length = 0;
                    _allVideos.length = 0;      // 195b-T4：全庫與被藏片數同步歸零
                    this.hiddenCount = 0;
                    this.videoCount = 0;
                    _filteredVideos.length = 0;
                    this.filteredCount = 0;
                    this.error = data.error || window.t('showcase.error.load_failed');
                    _setVideosReady(false);
                    this._refreshActressDerived?.();
                    return;
                }
                // Re-assign module-level var via splice/push to keep the same reference
                // (core.js uses direct assignment; ESM re-exports work because we read
                // _videos/_filteredVideos at call time, not at import time)
                // 198b-T6：後端每筆是一部作品（頂層預設版本 ＋ versions[]）；normalizeWorkItem 回預設版本 dict，
                // 並讓所有版本共用不可列舉的 _versions。缺 versions 的舊形狀 / 假資料當單版本。
                var vids = (data.videos || []).map(normalizeWorkItem);
                // 67-A2: per-card 三態旗標。video 物件由此唯一來源流穿整條 render 鏈
                // （_videos → _filteredVideos → paginatedVideos slice，皆同 ref），故初始化一處即涵蓋
                // 初次載入/retry/翻頁/搜尋/排序；後端不回此欄位。補封面走 refreshVideoData reset。
                // 198b-T6：_imgLoaded／_coverRequested 初值改由 normalizeWorkItem 對每個版本補。
                // 195b-T4：全庫存 _allVideos；_videos ＝ 扣掉被「隱藏未連線硬碟」藏起來的片（同一物件 ref）。
                // _recomputeVisible 不呼叫 applyFilterAndSort；下面 _setFilteredVideos 與其後 init/retry 的重篩接手。
                _setHiddenTagKeys(data.hidden_tags || []);
                carryViewFlags(_allVideos.flatMap(versionsOf), vids.flatMap(versionsOf), v => v.path, v => v.cover_url, ['_coverRequested', '_imgLoaded']);
                _setAllVideos(vids);
                _setVideosReady(true);   // 199b-T4b：成功路徑的女優片數刷新由 _recomputeVisible 負責
                this._hsSources = Array.isArray(data.sources) ? data.sources : [];
                this._recomputeVisible();
                this.videoCount = _videos.length;
                _setFilteredVideos(_videos);
                this.filteredCount = _filteredVideos.length;
            } catch (e) {
                console.error('Failed to fetch videos:', e);
                if (this.msActive) return false; // 233b-T5 匯合點 3（連不上）
                _videos.splice(0, _videos.length);
                _allVideos.splice(0, _allVideos.length);    // 195b-T4
                this.hiddenCount = 0;
                this.videoCount = 0;
                _filteredVideos.splice(0, _filteredVideos.length);
                this.filteredCount = 0;
                this.error = window.t('showcase.error.cannot_connect');
                _setVideosReady(false);
                this._refreshActressDerived?.();
            } finally {
                this.loading = false;
            }
        },

        // --- 重試（async 安全） ---
        async retry() {
            this.error = '';
            await this.fetchVideos();
            _recomputeAllBadges();
            this.applyFilterAndSort(true);  // 跳過 pagination，下面統一處理
            this._placeApply?.();       // 227d：首次載入失敗時的放回
            this.updatePagination();
            if (_videosReady) this._syncPageState();
            // Settle: retry 也用 settle（不碰 opacity → 不閃）
            if (this.mode === 'grid' && !this.error) {
                var gen = ++this._animGeneration;
                this.$nextTick(() => { requestAnimationFrame(() => {
                    if (this._animGeneration !== gen) return;
                    var grid = this._getActiveGrid();
                    window.ShowcaseAnimations?.playSettle?.(grid);
                }); });
            }
        },

        // 198b-T6（CD-198b-8 (e)）：單筆刷新回應的版本集合與原作品不同（重刮改番號使檔離開／併入別的作品）
        // → 整批重載，不原地改（否則同一個檔會同時出現兩張卡，或原作品憑空少一張）。
        // 資料流同 retry()（fetchVideos → 重算標章 → 重篩 → 分頁），但不播 settle、不動 error。
        // anchorPath：重載前燈箱開著 → 燈箱當下那個版本的 path，否則被刷新的 path；opts.bustPaths／opts.t：
        // 重載後這些 path 的封面網址追加 &t=（同 refreshVideoData 的 cache-bust 理由）。
        // opts.reanchorTo：只給「改影片路徑」用的新 path；不傳則停在 anchorPath。
        // 停在哪一版只看「使用者現在開著的那個檔屬於誰」（holdsFile）：併段後自然落到含它的那一版，呼叫端不必算要跳去哪。
        // fetchVideos 失敗時整牆被清空並設 error（既有語意，不另做保護）；此時 anchor 找不到 → 關燈箱。
        async _reloadWallKeepLightbox(anchorPath, opts) {
            if (opts && opts.changedFrom) linkRepath(wallOrder, opts.changedFrom, opts.changedPath);
            const lbCur = this.currentLightboxVideo;
            const keepLb = this.lightboxOpen === true && !!lbCur && !!anchorPath;
            const standalone = !!this.similarExitVideo;
            if ((await this.fetchVideos()) === false) { this._msPendingReload = { opts }; return; }
            const bust = new Set((opts && opts.bustPaths) || []);
            if (bust.size > 0) {
                _allVideos.forEach(function (w) {
                    versionsOf(w).forEach(function (ver) {
                        if (!bust.has(ver.path)) return;
                        if (ver.cover_url) ver.cover_url = ver.cover_url + '&t=' + opts.t;
                        if (ver.cover_full_url) ver.cover_full_url = ver.cover_full_url + '&t=' + opts.t;
                    });
                });
            }
            _recomputeAllBadges();
            this.applyFilterAndSort(true, { changedPath: opts && opts.changedPath });
            this.updatePagination();
            if (_videosReady) this._syncPageState();
            if (!keepLb) return;

            const findVersion = (path) => {
                for (const w of _videos) {
                    const hit = versionsOf(w).find((ver) => holdsFile(ver, path));
                    if (hit) return hit;
                }
                return null;
            };
            const closeStaleAdvEdit = () => {
                if (this.advEditOpen && this.lightboxOpen === true && this.advEditTarget) {
                    if (!sameWork(this.currentLightboxVideo, this.advEditTarget())) this.closeAdvEdit?.();
                }
            };
            const enterStandalone = (v) => {
                // 被篩掉（或原本就是 standalone）→ 照 state-similar.js _mobileSilentSwitch tier 2 收尾形狀
                // 不清 addingLbTag：早 return 分支可能正在打標籤，由後段 anchor 對位分支自行決定要不要清。
                this.similarExitVideo = v;
                this.currentLightboxVideo = v;
                this.currentLightboxActress = null;
            };
            // fetchVideos 的 await 期間使用者可能已切片或關燈箱：只在「燈箱仍開著、仍停在 anchor」時才做下面的對位
            // （含找不到 → 關燈箱）；否則不關燈箱，只在 findVersion(now.path) 找到新物件時換上並對位
            // （standalone 維持 standalone、in-grid 在篩選外則轉 standalone、in-grid 正常更新 lightboxIndex），
            // 免得停在舊物件或上一部／下一部錯位。
            const now = this.lightboxOpen === true ? this.currentLightboxVideo : null;
            if (!(now && now.path === anchorPath)) {
                if (now && now.path) {
                    const moved = findVersion(now.path);
                    if (moved) {
                        if (this.similarExitVideo) {
                            this.similarExitVideo = moved;
                            this.currentLightboxVideo = moved;
                        } else {
                            const j = _filteredVideos.findIndex((v) => sameWork(v, moved));
                            if (j >= 0) {
                                this.lightboxIndex = j;
                                this.currentLightboxVideo = moved;
                            } else {
                                enterStandalone(moved);
                            }
                        }
                        this._refreshLbFullBlurUp();
                        this._refreshLbActorAges();
                    }
                }
                closeStaleAdvEdit();
                return;
            }

            // 燈箱對位：停在 anchor 那個版本（不是顯示版本）。找不到該 path → 作品已不在庫（或被藏）→ 關燈箱。
            const target = findVersion((opts && opts.reanchorTo) || anchorPath);
            if (!target) { this.closeLightbox(); return; }
            const idx = standalone ? -1 : _filteredVideos.findIndex((v) => sameWork(v, target));
            if (idx >= 0) {
                this.lightboxIndex = idx;
                this.currentLightboxVideo = target;
            } else {
                enterStandalone(target);
                this.addingLbTag = false;
            }
            this._refreshLbFullBlurUp();
            this._refreshLbActorAges();
            closeStaleAdvEdit();
        },

        // --- 互動邏輯 ---
        onSearchChange() {
            // 晚到的 debounce／箭頭：字套過也存過就不重套（CD-6）
            if (this._pillPopoverEnabled === false && this.search === this._appliedSearch && this.search === this._persistedShowcase?.search) return;
            // B8: 透過 _animateFilter 觸發篩選動畫
            this._animateFilter({ toTop: this.search !== this._appliedSearch && this.search !== '' });
            // TASK-115-T8：改走單一判斷點（CD-8），無 pill 時行為逐位元組不變
            // （_reconcileHeroCard 的「無 pill 分支」就是這裡原本的 if/else）。
            this._reconcileHeroCard();
        },

        // TASK-115-T1: metadata pill filter mutations（UI 殼屬 T5；比對屬 T2）
        normalizePillValue,

        addPill(dim, value, opts) {
            var norm = normalizePillValue(value);
            if (!dim || !norm) return;
            if (opts && opts.fresh) this._startFreshFilters();
            var key = dim + '::' + norm;
            var exists = this.pills.some(p => p.dim + '::' + normalizePillValue(p.value) === key);
            if (exists) return;  // 靜默去重：不重跑 _animateFilter/_reconcileHeroCard
            // 折疊必須在寫入新 pill 之前（CD-221c-3）：keyword 會先附加到 pills 尾端
            if (FOLD_SEARCH_DIMS.includes(dim)) this._foldSearchText(value);
            this.pills = [...this.pills, { dim: dim, value: value }];  // value 存原始字面（CD-3）
            this._animateFilter(opts);
            this._reconcileHeroCard();
        },

        removePill(dim, value) {
            var key = dim + '::' + normalizePillValue(value);
            var next = this.pills.filter(p => (p.dim + '::' + normalizePillValue(p.value)) !== key);
            if (next.length === this.pills.length) return;  // 沒命中：不重跑
            this.pills = next;
            this._animateFilter();
            this._reconcileHeroCard();
            // TASK-124a-T2（§3.3）：移除的正是編輯中的 release pill → teardown 浮層草稿。
            // 移除其他維度不影響 _releaseEditor（release pill 恆 0/1 枚，dim 比對即可）。
            if (dim === 'release' && this._releaseEditor) this._releaseEditor = null;
            // TASK-198a-T4：resolution pill 同理（恆 0/1 枚）。
            if (dim === 'resolution' && this._resolutionEditor) this._resolutionEditor = null;
            // TASK-201-T6a：pick pill 同理（恆 0/1 枚）。
            if (dim === 'pick' && this._pickEditor) this._pickEditor = null;
        },

        sortLabel() {
            var labels = {
                date: window.t('showcase.sort.date'),
                num: window.t('showcase.sort.num'),
                title: window.t('showcase.sort.title'),
                actor: window.t('showcase.sort.actor'),
                maker: window.t('showcase.sort.maker'),
                size: window.t('showcase.sort.size'),
                mdate: window.t('showcase.sort.mdate'),
                random: window.t('showcase.sort.random'),
            };
            if (this.sort == null) return '';
            var label = labels[this.sort];
            return label === undefined ? '' : label;
        },

        // TASK-123-T6：「只看精選」漏斗選單項 ＋ pill chip 的一組讀寫入口（CD-123-9：
        // addPill()/removePill() 本體一行都不改，togglePickPill() 完全複用它們既有的（折疊成手打 keyword pill 由 _foldSearchText 負責；pick 不在折疊維度，行為不變）
        // _animateFilter()/_reconcileHeroCard()/持久化副作用鏈）。
        _hasPickPill() {
            return this.pills.some(p => p.dim === 'pick');
        },

        togglePickPill() {
            var picks = this.pills.filter((p) => p.dim === 'pick');
            if (picks.length > 0) {
                picks.forEach((p) => this.removePill('pick', p.value));
            } else {
                this._setPickPill({ value: '1' });
            }
        },

        // TASK-123-T6：pill chip 文案分流層。只有 pick 這一個特例（value 是 '1'，直接顯示
        // 會變成一顆寫著「1」的 chip）——其餘 dim 逐字回傳 pill.value，不做成 dim→formatter
        // 對應表（plan §4 風險表：超過 2 個特例才升級）。
        pillLabel(pill) {
            if (pill.dim === 'pick') return this.pickPillText(pill);
            if (pill.dim === 'release') return this.releasePillText(pill);
            if (pill.dim === 'resolution') return this.resolutionPillText(pill);
            return pill.value;
        },

        // ── TASK-124a-T2：發售日 pill 浮層狀態機（無 markup；鏡射 state-actress.js 的
        // 116b-T2/116c-T2 浮層狀態機，但不共用程式碼，只共用「同一套手勢」的設計）──

        // 開啟：pill（op/value/value2）→ 草稿（四格 lo/hi 年月）映射；同一枚再點＝關閉。
        // release pill 恆 0/1 枚，不需要像女優版那樣比對 dim。
        _toggleReleaseEditor(pill) {
            if (!this._pillPopoverEnabled) return;               // 第二層防禦（斷點閘門）
            // 影片模式三個浮層 slot 至多一個非 null（198a-T4）。
            this._resolutionEditor = null; this._pickEditor = null;
            if (this._releaseEditor) { this._releaseEditor = null; return; }  // 同一枚再點＝關閉
            var loParsed = pill.op === 'range' ? parseEndpoint(pill.value) : null;
            var hiParsed = pill.op === 'range' ? parseEndpoint(pill.value2) : null;
            this._releaseEditor = {
                op: pill.op,
                value: pill.value,      // 態①操作數來源，不論原 op 為何一律照抄 pill.value
                value2: pill.value2,    // （鏡射 _openPillEditor 對 value/value2 的處理：兩欄位
                                         //  永遠照抄，不因 op 分支而省略）
                loYear: loParsed ? String(loParsed.y) : null,
                loMonth: loParsed && loParsed.m != null ? (loParsed.m < 10 ? '0' + loParsed.m : String(loParsed.m)) : null,
                hiYear: hiParsed ? String(hiParsed.y) : null,
                hiMonth: hiParsed && hiParsed.m != null ? (hiParsed.m < 10 ? '0' + hiParsed.m : String(hiParsed.m)) : null,
                badLoY: false, badLoM: false, badHiY: false, badHiM: false,
            };
        },

        // 單一端點（lo 或 hi）的完整取值語意：年格＋月格合起來算一個端點。
        // has=true 代表「這個端點有沒有被動過」（含 badInput），與「token 合不合法」是兩件事。
        _releaseEndpoint(which) {
            var d = this._releaseEditor;
            if (!d) return { has: false, token: null };           // 安全回傳（x-show 求值前提）
            var yRaw = which === 'lo' ? d.loYear : d.hiYear;
            var mRaw = which === 'lo' ? d.loMonth : d.hiMonth;
            var yBad = which === 'lo' ? d.badLoY : d.badHiY;
            var mBad = which === 'lo' ? d.badLoM : d.badHiM;
            var y = _releaseFieldValue(yRaw, yBad);
            var m = _releaseFieldValue(mRaw, mBad);
            if (!y.has && !m.has) return { has: false, token: null };   // 該端點沒填：has=false
            if (y.raw == null) return { has: true, token: null };       // 有月無年 / 年格壞輸入
            var yearNum = Number(y.raw);
            if (!m.has) return { has: true, token: composeEndpoint(yearNum, null) };  // 只有年
            if (m.raw == null) return { has: true, token: null };       // 月格壞輸入
            // ⚠ 刻意選擇 composeEndpoint() 的數值範圍檢查（year>=1000 && year<=9999），不是
            // parseEndpoint() 的純字元數判法——兩者對 '0230' 這類「四字元但數值 <1000」的
            // 字串判法不同（見 release-window.js 檔頭與本 task 檔「⚠ 一條需要測試鎖住的落差」）。
            // 理由：composeEndpoint() 是 T1 專為「提交時組字」設計的函式，同時做掉 zero-pad 與
            // 月份 1–12 檢查；UI 產生的 token 永遠先過這關，不會有畸形字串流出，不必另寫第二套
            // 年份判斷（parseEndpoint 的寬鬆只服務手改 localStorage 的容錯路徑）。
            //
            // ⚠ 同一條數值範圍判準的延伸後果（Codex PR review P2，2026-08-21 提過此條，
            // 判定為 accepted residual）：上面這行判準是「Number(y.raw) 之後落在 1000–9999
            // 的整數」，不是字元形狀 ^\d{4}$。所以指數記法或多餘小數點寫法（例如 '1e3'、
            // '1000.0'）會被 Number() 當成同一個數字的另一種寫法而正規化成 '1000' 照樣套用——
            // 這是刻意的，屬於 CD-124a-10 允許的「同一個數字的另一種寫法」正規化，不是夾回。
            // CD-124a-15 真正要擋的是「打字中途的短數字」（'2' → '20' → '202' 這種還沒打完的
            // 中間態），那類數值範圍本來就落在 1000 以外，仍然被這行判準擋下、不受影響。
            // 別把這行改成字元形狀檢查來「順便」擋掉指數記法——會連帶動到 CD-124a-10/15 的
            // 既定行為，改之前先回去讀那兩條決策。
            return { has: true, token: composeEndpoint(yearNum, Number(m.raw)) };
        },

        // spec §5.2 三態表（比照 _pillOperandFor 但省一層——release 的合法性判斷已內嵌在
        // _releaseEndpoint() 的 token 計算裡，composeEndpoint() 回 null 就代表不合法，不需要
        // 第二支 _releaseOperandOk）。
        _releaseOperandFor(op) {
            var d = this._releaseEditor;
            if (!d) return null;
            var lo = this._releaseEndpoint('lo');
            var hi = this._releaseEndpoint('hi');
            if (!lo.has && !hi.has) return d.value;                    // 態①：pill 目前的值
            if (!hi.has) return lo.token;                               // 態②：只有左端
            if (!lo.has) return hi.token;                               // 態②：只有右端
            return (op === '<=') ? hi.token : lo.token;                 // 態③：≤ 取右，≥/= 取左
        },

        // 三顆鈕（=／≤／≥）唯一提交路徑。operand 為 null（不合法/無法判定）→ 不寫入、不關閉。
        _applyReleaseOp(op) {
            if (!this._releaseEditor) return;
            var operand = this._releaseOperandFor(op);
            if (operand == null) return;                 // early return：不寫入、不關閉（AC12）
            this._setReleasePill({ dim: 'release', op: op, value: operand });
            this._releaseEditor = null;                   // 成功路徑：立刻關閉（AC8）
        },

        // ✓ 提交：單邊有值時委派給 _applyReleaseOp（同一段程式碼路徑求值兩次，結構性保證
        // AC10「✓ 與按對應運算子鈕逐欄位相同」，不是兩份平行邏輯剛好寫得一樣）。
        _commitReleaseEditor() {
            if (!this._releaseEditor) return;
            var lo = this._releaseEndpoint('lo');
            var hi = this._releaseEndpoint('hi');
            if (!lo.has && !hi.has) return;                          // 兩端皆空：✓ 不存在，防禦性 return
            if (!hi.has) return this._applyReleaseOp('>=');           // 只有左端 → 委派
            if (!lo.has) return this._applyReleaseOp('<=');           // 只有右端 → 委派
            if (lo.token == null || hi.token == null) return;         // 任一端形不成條件 → fail-safe（AC12）
            var loTok = lo.token, hiTok = hi.token;
            // 對調（AC11）：借用 expandPill({op:'=', value: token}).lo/.hi 取「該 token 代表的
            // 最早／最晚時點」當可比較的整數 key——下端點取 .lo、上端點取 .hi（不是兩側統一用
            // .lo），因為真正該問的是「下端的最早時點是否晚於上端的最晚時點」，那才是區間真的
            // 反了；純粹是排序 key，不涉及展開語意（展開語意在 expandPill() 對整枚 pill 求值時
            // 才發生，那是既有邏輯，不動）。零重複：借用已 export 的函式，不在本檔另寫一份
            // 「YYYYMM 整數化」邏輯。
            //
            // ⚠ 兩側不可都用 .lo：年份-only 的端點代表整年，其「最晚時點」是 12 月（.hi），
            // 若上端也用 .lo 會把它讀成 1 月，導致「下端 6 月 > 上端（誤讀成）1 月」被誤判為
            // 反轉而錯誤對調。例如使用者填 lo=2024-06、hi=2024（月份留空＝整年結尾 12 月），
            // 原意是「2024 年 6 月～12 月」；用 .hi 才會得到 202406 <= 202412（不反轉，不對
            // 調）；若誤用 .lo 得到 202406 > 202401（誤判反轉）會把 pill 錯組成
            // 2024~2024-06，展開後變成 1～6 月，恰好是使用者原意的反面。
            var loKey = expandPill({ op: '=', value: loTok }).lo;
            var hiKey = expandPill({ op: '=', value: hiTok }).hi;
            if (loKey > hiKey) { var tmp = loTok; loTok = hiTok; hiTok = tmp; }
            this._setReleasePill({ dim: 'release', op: 'range', value: loTok, value2: hiTok });
            this._releaseEditor = null;
        },

        // ✗ 取消：只丟棄草稿，不碰 pills（函式體不得引用 pills，鏡射 _cancelPillEditor 的同一條規定）
        _cancelReleaseEditor() {
            this._releaseEditor = null;
        },

        // ✓✗ 顯示條件：四格任一格（不分年月、不分左右端）有字即為 true——只看有沒有打字，
        // 不看打得對不對（打錯也要讓 ✗ 出現，使用者才點得到清掉或改對）。
        _releaseEditorHasInput() {
            var d = this._releaseEditor;
            if (!d) return false;                                     // 安全回傳（x-show 求值前提）
            return _trimOrNull(d.loYear) != null || _trimOrNull(d.loMonth) != null
                || _trimOrNull(d.hiYear) != null || _trimOrNull(d.hiMonth) != null;
        },

        // 資料範圍提示（spec §4.9）：全庫，不是 _filteredVideos。
        _releaseYearHint() {
            if (!this._releaseEditor) return '';                       // 安全回傳
            var range = videoYearRange(_videos);
            if (range == null) return '';                                // 一部片都解析不出年月：不印
            return '（' + range.min + ' ~ ' + range.max + '）';
        },

        // pill 顯示文字（spec §5.4）：無單位後綴（release 沒有單位）；顯示原字面，不重新展開
        // （op:'=', value:'2023' 顯示 =2023，不是 =2023-01~2023-12，AC21）。
        releasePillText(pill) {
            if (pill.op === 'range') return pill.value + '~' + pill.value2;   // U+007E，不加空白
            var prefix = pill.op === '<=' ? '≤' : pill.op === '>=' ? '≥' : '=';
            return prefix + pill.value;
        },

        // 入口 markup 的唯一判準（T3 引用）：一行 adapter，內部直呼 T1 的 parseReleaseKey()
        // （spec §4.1 明文「不得另寫第二份日期判斷」）。
        _isReleaseClickable(video) {
            return parseReleaseKey(video && video.release_date) != null;
        },

        // 唯一寫入者：一律建構全新物件、非 range 不帶 value2 鍵（避免沿用同一物件在 op 之間
        // 切換時殘留 value2，被 pill-filter.js 的 serializePills 靜默寫出——plan §8.1 陷阱）。
        _setReleasePill(pill, opts) {
            var next = this.pills.filter(function (p) { return p.dim !== 'release'; });
            var built = { dim: 'release', op: pill.op, value: pill.value };
            if (pill.op === 'range') built.value2 = pill.value2;    // 非 range 不帶 value2 鍵
            next.push(built);
            this.pills = next;
            this._animateFilter(opts);      // ⚠ 不是 applyFilterAndSort()（CD-124a-14，saveState 只在 _animateFilter 裡）
            this._reconcileHeroCard();
        },

        // TASK-221c-T1（CD-221c-3）：手打字折疊成 keyword pill（取代 195d 純數字清除）。
        // 判斷順序：空→不動；純數字→只清字；被包含→只清字；其餘→清字並附加 keyword。
        // 不呼叫 _animateFilter（由 addPill／adapter 的唯一一次動畫負責，INV-A）。
        _foldSearchText(clickedLiteral) {
            var search = this.search;
            if (!search || search.trim() === '') return;
            if (isDigitsOnlySearch(search)) {
                this.search = '';
                return;
            }
            if (normalizePillValue(clickedLiteral).includes(normalizePillValue(search))) {
                this.search = '';
                return;
            }
            var literal = search.trim();
            this.search = '';
            var normLit = normalizePillValue(literal);
            var exists = this.pills.some(function (p) {
                return p.dim === 'keyword' && normalizePillValue(p.value) === normLit;
            });
            if (exists) return;
            this.pills = this.pills.concat([{ dim: 'keyword', value: literal }]);
        },
        // 入口 adapter（燈箱 metadata 點擊 / searchFromMetadata 分派用）：dateStr 切前 7 字
        // （與 parseReleaseKey() 內部 RELEASE_KEY_RE 判定「解析得出」的同一段字元，不會有落差）。
        _setReleasePillFromDate(dateStr, opts) {
            var key = parseReleaseKey(dateStr);
            if (key == null) return;                       // 解析不出年月：不產生 pill（spec §4.4）
            if (opts && opts.fresh) this._startFreshFilters();
            var month = dateStr.slice(0, 7);
            var same = this.pills.some(function (p) { return p.dim === 'release' && p.op === '=' && p.value === month; });
            // 同值＝沒新增條件，重篩會重洗並跳回第 1 頁
            if (same) return;
            this._foldSearchText(month);
            this._setReleasePill({ dim: 'release', op: '=', value: month }, opts);
        },

        // ── TASK-198a-T4：解析度 pill 浮層狀態機（無輸入欄：點一顆即套用並關閉；
        // 照 _toggleReleaseEditor 的手勢，不共用程式碼）──

        resolutionTierList() { return RESOLUTION_TIERS; },

        _toggleResolutionEditor(pill) {
            if (!this._pillPopoverEnabled) return;               // 第二層防禦（斷點閘門）
            // 影片模式三個浮層 slot 至多一個非 null。
            this._releaseEditor = null; this._pickEditor = null;
            if (this._resolutionEditor) { this._resolutionEditor = null; return; }  // 同一枚再點＝關閉
            this._resolutionEditor = { op: pill.op, value: pill.value };
        },

        _applyResolutionOp(op) {
            if (!this._resolutionEditor) return;
            this._setResolutionPill({ dim: 'resolution', op: op, value: this._resolutionEditor.value });
            this._resolutionEditor = null;
        },

        _applyResolutionTier(tier) {
            if (!this._resolutionEditor) return;
            this._setResolutionPill({ dim: 'resolution', op: this._resolutionEditor.op, value: tier });
            this._resolutionEditor = null;
        },

        _cancelResolutionEditor() {
            this._resolutionEditor = null;
        },

        // 顯示文字：=4K／≥FHD／≤HD（前綴字元同 release）
        resolutionPillText(pill) {
            var prefix = pill.op === '<=' ? '≤' : pill.op === '>=' ? '≥' : '=';
            return prefix + pill.value;
        },

        // 唯一寫入者：一律建構全新物件、整包取代同維度（恆 0/1 枚），不帶 value2。
        // 同 key（resolution::4K）只改 op 時 keyed x-for 沿用 DOM，靠新物件＋重新賦值陣列才會重繪 chip（FE-ALPINE-20）。
        _setResolutionPill(pill, opts) {
            var next = this.pills.filter(function (p) { return p.dim !== 'resolution'; });
            next.push({ dim: 'resolution', op: pill.op, value: pill.value });
            this.pills = next;
            this._animateFilter(opts);      // ⚠ 不是 applyFilterAndSort()（saveState 只在 _animateFilter 裡）
            this._reconcileHeroCard();
        },

        // 入口 adapter（燈箱等級膠囊 / searchFromMetadata 分派用）：tier 不在等級表 → 不產生 pill。
        _setResolutionPillFromTier(tier, opts) {
            if (tierRank(tier) < 0) return;
            if (opts && opts.fresh) this._startFreshFilters();
            var same = this.pills.some(function (p) { return p.dim === 'resolution' && p.op === '=' && p.value === tier; });
            // 同值＝沒新增條件，重篩會重洗並跳回第 1 頁
            if (same) return;
            this._foldSearchText(tier);
            this._setResolutionPill({ dim: 'resolution', op: '=', value: tier }, opts);
        },

        // ── TASK-201-T6a：精選 pill 浮層狀態機（照 _toggleResolutionEditor 一組的手勢）──

        _togglePickEditor(pill) {
            if (!this._pillPopoverEnabled) return;               // 第二層防禦（斷點閘門）
            // 影片模式三個浮層 slot 至多一個非 null。
            this._releaseEditor = null; this._resolutionEditor = null;
            if (this._pickEditor) { this._pickEditor = null; return; }  // 同一枚再點＝關閉
            this._pickEditor = { op: pill.op ?? '>=', value: pill.value };
        },

        _applyPickOp(op) {
            if (!this._pickEditor) return;
            this._setPickPill({ op: op, value: this._pickEditor.value });
            this._pickEditor = null;
        },

        _applyPickTier(value) {
            if (!this._pickEditor) return;
            this._setPickPill({ op: this._pickEditor.op, value: value });
            this._pickEditor = null;
        },

        _cancelPickEditor() {
            this._pickEditor = null;
        },

        // 唯一寫入者：一律建構全新物件、整包取代同維度（恆 0/1 枚）。
        // 同 key 只改 op 時 keyed x-for 沿用 DOM，靠新物件＋重新賦值陣列才會重繪 chip（FE-ALPINE-20）。
        _setPickPill(pill) {
            var next = this.pills.filter(function (p) { return p.dim !== 'pick'; });
            var built = { dim: 'pick', value: pill.value };
            if (pill.op !== undefined) built.op = pill.op;
            next.push(built);
            this.pills = next;
            this._animateFilter();      // ⚠ 不是 applyFilterAndSort()（saveState 只在 _animateFilter 裡）
            this._reconcileHeroCard();
        },

        // 顯示文字：無 op（＝>=）且 value '1' 沿用「★精選」；其餘顯示 ★精選 {op}{tier}。
        pickPillText(pill) {
            return formatPickPillText(pill, function (k, p) { return window.t(k, p); });
        },

        // T6b 模板消費：順序固定金→銀→銅。
        pickTierList() {
            return buildPickTierList(function (k, p) { return window.t(k, p); });
        },

        // 跨切面 teardown 唯一實作（四個呼叫點：state-base.js 斷點 handler ×2、
        // toggleActressMode()、hero 橋接、clearAllFilters()）。無條件覆寫五個浮層 slot，冪等。
        _teardownPillEditors() {
            this._actressPickEditor = null;   // [T8-teardown]
            this._pillEditor = null;
            this._releaseEditor = null;
            this._resolutionEditor = null;
            this._pickEditor = null;
        },

        // TASK-221c-T2（CD-221c-4）：切牆／搜尋相關影片的「重新開始」——清浮層、搜尋框、全部 pill。
        _startFreshFilters() {
            this._teardownPillEditors();
            this.search = '';
            this.pills = [];
        },

        // TASK-115-T9: 搜尋框 Backspace 刪最後一枚 pill（IME 組字中一律不刪）
        onSearchBackspace(event) {
            if (event.isComposing) return;
            // 有字：交給瀏覽器原生刪字，不 preventDefault、不動 pill
            if (event.target.value !== '') return;
            // 游標必須在最左且選取為 collapsed；非 collapsed 選取不得刪 pill
            if (!(event.target.selectionStart === 0 && event.target.selectionEnd === 0)) return;
            if (this.pills.length === 0) return;
            var last = this.pills[this.pills.length - 1];
            this.removePill(last.dim, last.value);
        },

        clearAllFilters() {
            if (this.msActive) return; // 233b-T5 多選中忽略清除事件
            // 129-T1b / CD-129-1：只清當前分頁。另一分頁的搜尋狀態原封不動保留。
            // CD-116b-8b：teardown 維持無條件（本身冪等，release-pill-state.test.mjs:871 已鎖）——
            // 兩個浮層編輯器分屬兩個分頁，但「站在 A 分頁時 B 分頁的草稿還開著」本來就不可達，
            // 無條件收比分流安全，也讓既有兩支 DoD 守衛不必跟著改。
            this._teardownPillEditors();
            if (this.showFavoriteActresses) {
                this.actressSearch = '';
                this.actressPills = [];
                this._animateActressFilter();
                // ⚠ 不呼叫 _reconcileHeroCard()：它只判斷 pill／文字、不判斷 showFavoriteActresses
                //   （見本檔 :376-391 的明文不變式），在女優牆呼叫會拿影片牆還留著的 pill
                //   算出一張不該出現的資料卡。
            } else {
                this.search = '';
                this.pills = [];
                this._animateFilter();            // 影片格：CD-2 步驟 7-9（唯一一次），內含 applyFilterAndSort() + saveState()
                this._reconcileHeroCard();        // TASK-115-T8 / RULING 3：清 hero 狀態的單一判斷點
            }
            Alpine.store('ui').toolbarOpen = false;
            // 無條件執行：使用者主動按下的清除鈕，即使已空跑一次也無害，且維持「按下必清」的誠實承諾
        },

        // TASK-115-T8：hero card（女優資料卡＋搜尋列愛心鈕）唯一判斷點（CD-8）。
        // 無 pill：完全不限制，交給下面「無 pill 分支」的既有邏輯判斷（逐位元組保留
        // onSearchChange 舊有的 if/else 語意）。有 pill：僅當恰好一枚女優 pill 且
        // 自由文字為空才顯示（spec §4.8）。
        _shouldShowHeroCard() {
            if (this.pills.length === 0) return true;
            var dim = this.pills[0].dim;
            return this.pills.length === 1
                && (dim === 'actress' || dim === 'keyword')
                && this.search.trim() === '';
        },

        // 七個既有觸發點（CD-8 原列六個＋RULING 1 併入 searchActressFilms）全部間接透過
        // 本方法，不再各自決定。
        //
        // ⚠ 一個刻意的例外，新增呼叫點前先讀：`_shouldShowHeroCard()` 只判斷 pill／文字，
        // **不判斷 showFavoriteActresses**。因此 toggleActressMode() 進入女優模式那條
        // （state-actress.js）仍直接呼叫 _clearPreciseMatch() 而不走本方法——若走本方法，
        // 帶著一枚持久化的女優 pill 切進女優牆會把 _isPreciseActressMatch 設成 true，
        // 在女優牆上顯示一張不該出現的資料卡。**在 showFavoriteActresses 為 true 時可達的
        // 新程式碼，不要無條件呼叫本方法**；要讓它變成真正的單一判斷點，正解是把
        // !showFavoriteActresses 併進 _shouldShowHeroCard()，再把那個 bypass 收回來。
        //
        // 回傳 _checkPreciseActressMatch() 的 promise（若有呼叫），
        // 讓 searchActressFilms() 的 ghost-fly 主流程可以 await 到真正的比對結果；
        // 其餘呼叫端維持既有的 fire-and-forget 用法，忽略回傳值不影響行為。
        _reconcileHeroCard() {
            if (!this._shouldShowHeroCard()) {
                this._clearPreciseMatch();
                return;
            }
            if (this.pills.length === 1) {
                // 有 pill 分支：唯一一枚 actress／keyword pill、文字為空（_shouldShowHeroCard 已保證）
                // keyword 走 'keyword' source＝與搜尋框 manual 相同（查無不出佔位，CD-221c-6）
                var src = this.pills[0].dim === 'keyword' ? 'keyword' : 'pill';
                return this._checkPreciseActressMatch(this.pills[0].value, src);
            }
            // 無 pill 分支：逐位元組保留現況（onSearchChange 舊有的 if/else）
            var trimmed = this.search.trim();
            if (trimmed) {
                return this._checkPreciseActressMatch(trimmed, 'manual');
            }
            this._clearPreciseMatch();
        },

        onSortChange() {
            this._sortWithFlip(() => {
                this.applyFilterAndSort(false, { reorder: true });
            });
        },

        toggleOrder() {
            this._sortWithFlip(() => {
                this.order = this.order === 'asc' ? 'desc' : 'asc';
                this.applyFilterAndSort(false, { reorder: true });
            });
        },

        // --- 44c T6: Active grid helper ---
        _getActiveGrid() {
            return this.showFavoriteActresses
                ? document.querySelector('.actress-grid')
                : document.querySelector('.showcase-grid');
        },

        /**
         * B7/B15: 排序動畫共用 helper — flip-guard → capture → change → Flip reorder
         * @param {Function} changeFn - 執行 data change 的函數
         */
        _sortWithFlip(changeFn) {
            // 僅手機先套用未落地的搜尋字；桌機晚到的 debounce 會照常重套，先套反而套兩次（資料卡會停在半透明）
            if (this._pillPopoverEnabled === false) this._applyPendingSearch?.();
            this._returnVoid?.();
            var savedPage = this.page;
            var grid = null;
            var positionMap = null;

            // Step 0: capture（grid mode 或女優模式）
            if (this.mode === 'grid' || this.showFavoriteActresses) {
                grid = this._getActiveGrid();
                if (grid) {
                    grid.classList.add('flip-guard');
                    void grid.offsetHeight;  // force reflow
                    positionMap = window.ShowcaseAnimations?.capturePositions?.(grid) || null;
                }
            }

            // Step 1: data change
            changeFn();
            if (!this.showFavoriteActresses) {
                this.page = savedPage;
                this.updatePagination();
            }
            this.saveState();

            // Step 2: animate
            if (grid && positionMap) {
                var gen = ++this._animGeneration;
                afterAlpinePatch(() => { // 208b-T4 mut-s1
                    if (this._animGeneration !== gen) {
                        grid.classList.remove('flip-guard');
                        return;
                    }
                    var result = window.ShowcaseAnimations?.playFlipReorder?.(grid, positionMap);
                    if (!result) {
                        // fallback: Flip 回傳 null（delta 全零、reduced motion 等）
                        grid.classList.remove('flip-guard');
                        window.ShowcaseAnimations?.playEntry?.(grid);
                    }
                    // flip-guard 由 playFlipReorder 的 onComplete 移除
                });
            } else if (grid) {
                // capture 失敗 fallback
                grid.classList.remove('flip-guard');
                var gen = ++this._animGeneration;
                afterAlpinePatch(() => { // 208b-T4 mut-s2
                    if (this._animGeneration !== gen) return;
                    window.ShowcaseAnimations?.playEntry?.(grid);
                });
            }
        },

        /**
         * B8/B15: 篩選動畫共用 helper — flip-guard → capture → change → Flip filter
         * onSearchChange() 和 searchFromMetadata() 共用
         */
        _animateFilter(opts) {
            var action = this._returnBefore?.('video', opts) ?? null;
            var restoring = action?.type === 'restore';
            var grid = null;
            var state = null;

            if (restoring) {
                this._getActiveGrid()?.classList.remove('flip-guard');
                ++this._animGeneration;
            }

            // Step 0: capture（僅 grid mode，且僅影片模式）
            //
            // 影片與女優篩選各自處理動畫；此 helper 只處理影片牆。
            if (this.mode === 'grid' && !this.showFavoriteActresses && !restoring) {
                grid = this._getActiveGrid();
                if (grid) {
                    grid.classList.add('flip-guard');
                    void grid.offsetHeight;  // force reflow
                    state = action?.type === 'top' ? null : (window.ShowcaseAnimations?.captureFlipState?.(grid) || null);
                }
            }

            // Step 1: data change
            this.applyFilterAndSort(false, { resetPage: true, reorder: true });
            this._returnAfter?.('video', action);
            this.saveState();

            // Step 2: animate
            if (grid && state) {
                var gen = ++this._animGeneration;
                this.$nextTick(() => { requestAnimationFrame(() => {
                    if (this._animGeneration !== gen) {
                        grid.classList.remove('flip-guard');
                        return;
                    }
                    var result = window.ShowcaseAnimations?.playFlipFilter?.(grid, state);
                    if (!result) {
                        grid.classList.remove('flip-guard');
                        window.ShowcaseAnimations?.playEntry?.(grid);
                    }
                    // flip-guard 由 playFlipFilter 的 onComplete 移除
                }); });
            } else if (grid) {
                // capture 失敗 fallback
                grid.classList.remove('flip-guard');
                var gen = ++this._animGeneration;
                this.$nextTick(() => { requestAnimationFrame(() => {
                    if (this._animGeneration !== gen) return;
                    window.ShowcaseAnimations?.playEntry?.(grid);
                }); });
            }
        },

        /**
         * B9/B13: 分頁動畫 — state-first + playEntry
         * @param {string} direction - 'next' | 'prev'
         * @param {number} [targetPage] - 目標頁碼（goToPage 用，prevPage/nextPage 不傳）
         */
        _animatePageChange(direction, targetPage) {
            this._returnVoid?.();
            // 清理可能殘留的 flip-guard（sort/filter 動畫被翻頁打斷時）
            var grid = document.querySelector('.showcase-grid');
            if (grid) grid.classList.remove('flip-guard');

            // 計算目標頁碼
            var newPage = targetPage;
            if (newPage === undefined) {
                newPage = direction === 'next' ? this.page + 1 : this.page - 1;
            }

            // State mutation FIRST（不再困在回調中）
            this.page = newPage;
            this.updatePagination();
            this.saveState();
            window.scrollTo(0, 0);

            // Grid mode：播放進場動畫
            if (this.mode === 'grid') {
                var gen = ++this._animGeneration;
                afterAlpinePatch(() => { // 208b-T4 mut-s3
                    if (this._animGeneration !== gen) return;  // stale
                    var grid = document.querySelector('.showcase-grid');
                    window.ShowcaseAnimations?.playEntry?.(grid);
                });
            }
        },

        switchMode(m) {
            if (!['grid', 'table', 'list'].includes(m)) return;
            if (m === this.mode) return;
            var oldMode = this.mode;
            if (oldMode === 'table' && !tableRestorePending) {
                tableScrollLeft = window.document?.querySelector('.table-scroll-container')?.scrollLeft ?? tableScrollLeft;
            }
            var restoreScrollY = m === 'grid' && (oldMode === 'table' || oldMode === 'list') ? window.scrollY : null;
            this.mode = m;
            if (m === 'grid' && this.perPage == 0) {
                this.perPage = 120;
                this.updatePagination();
            }
            tableRestorePending = m === 'table' && Number.isFinite(tableScrollLeft);
            this.saveState();  // M2c: 持久化狀態
            afterAlpinePatch(() => { // 208b-T5 mut-s1
                window.ShowcaseAnimations?.playModeCrossfade?.(oldMode, m);
            });
            this.$nextTick(() => {
                if (m === 'table' && Number.isFinite(tableScrollLeft)) {
                    requestAnimationFrame(() => {
                        const container = this.mode === 'table' && window.document?.querySelector('.table-scroll-container');
                        if (container) {
                            container.scrollLeft = tableScrollLeft;
                            tableRestorePending = false;
                        }
                    });
                }
                if (Number.isFinite(restoreScrollY)) {
                    requestAnimationFrame(() => {
                        if (this.mode === 'grid') window.scrollTo(window.scrollX, restoreScrollY);
                    });
                }
            });
        },

        /**
         * TASK-119-T4 (CD-119-11): 四條選單項與 A 鍵的唯一可執行入口。
         * target ∈ {'cover','poster','table','list'}，其餘一律早退（fail-closed；
         * FE-JS-01：用白名單查表，不用 `target || 'cover'` 這種寫法吃掉合法空值/0）。
         *
         * CD-119-14：換模式一律委派給 switchMode()（perPage 降級／updatePagination／
         * saveState／crossfade 的唯一所有者）——本函式內零 `this.mode = ` 賦值。
         * ~~CD-119-12 / §0.3：capture 必須在 cardShape 寫入之前；playShapeMorph 必須在
         * $nextTick 之後～～~~ ← 2026-08-28 TASK-133a-T2 作廢
         * 作廢理由：$nextTick 保證的是「Alpine 的 DOM 更新已套用」，**不保證瀏覽器還沒上色**。
         * 那個空隙裡瀏覽器會先畫一幀新版面（spec §1.1 的 t=491ms），Flip 之後才把舊位置貼上 ⇒ 閃兩次。
         * 「同一 tick 會量到舊幾何」的顧慮不成立：Flip.from / getBoundingClientRect 呼叫當下
         * 會強制同步 layout，只要 class 已寫進 DOM 就量得到新幾何。
         * 取代它的是 CD-133a-2：capture → 同步切 class → 同步 morph → 最後寫 state。
         */
        selectPresentation(target) {
            const PRESENTATIONS = {
                cover: { mode: 'grid', shape: 'cover' },
                poster: { mode: 'grid', shape: 'poster' },
                table: { mode: 'table', shape: null },   // shape: null = 卡型不變
                list: { mode: 'list', shape: null },
            };
            const next = PRESENTATIONS[target];
            if (!next) return;  // 未知 target：零副作用早退

            const nextMode = next.mode;
            const nextShape = next.shape === null ? this.cardShape : next.shape;

            if (nextMode === this.mode && nextShape === this.cardShape) return;  // 點自己：零副作用

            if (nextMode !== this.mode) {
                this.cardShape = nextShape;   // 先落卡型（此路徑不播 morph）
                this.switchMode(nextMode);    // 既有所有者：perPage 降級 + updatePagination + saveState + crossfade
                return;
            }

            // 走到這裡 ＝ grid → grid，只有卡型變 → 同一工作單元完成（CD-133a-2 取代 CD-119-12）
            const gridEl = this._getActiveGrid();  // CD-119-15 ⑤：用既有 helper，不自己 querySelector
            const captured = window.ShowcaseAnimations?.captureShapeState?.(gridEl) || null;  // ★ 必須在寫入之前
            // ★ 同步套用新版面，不等 Alpine：$nextTick 只保證「Alpine 已改 DOM」，
            //   不保證「瀏覽器還沒上色」，舊做法就是在那個空隙裡多畫了一幀（spec §1.1）。
            gridEl?.classList?.toggle('shape-poster', nextShape === 'poster');
            // ★ 同步建動畫：Flip.from 會強制同步 layout，此時量到的就是真正的新幾何
            // try/catch 的理由（T2 review P3）：morph 現在排在 state 寫入**之前**，
            // 它若拋錯就會吃掉下面兩行 ⇒ 使用者按了鈕但畫面完全沒反應。重排之前它在
            // $nextTick 回呼裡、天生擋不到 state 寫入——這道 try/catch 是把那個保護補回來。
            try {
                window.ShowcaseAnimations?.playShapeMorph?.(captured, gridEl);
            } catch (err) {
                console.error('playShapeMorph failed (卡型仍會切換):', err);
            }
            // ★ 最後才寫 state：Alpine 的 :class 稍後算出同一個值，不會再動一次 DOM
            this.cardShape = nextShape;
            this.saveState();
        },

        // TASK-133b-T2：設定「顯示表格／清單」；預設關。hydrate 在 state-base restoreState。
        showTableList: false,

        // TASK-119-T5：選單「圖片」與 A 鍵窄序列共用的 grid target。
        // 窄螢幕不得寫死 'cover'——會把使用者在桌面選的 poster 靜默洗掉（AC-3.2）。
        _gridTarget() {
            return this.cardShape === 'poster' ? 'poster' : 'cover';
        },
        _currentPresentation() {
            if (this.mode === 'grid') return this._gridTarget();
            return this.mode === 'list' ? 'list' : 'table';
        },
        _presentationOrder() {
            if (!this.showTableList) {
                return this._isNarrow ? [this._gridTarget()] : ['cover', 'poster'];
            }
            return this._isNarrow
                ? [this._gridTarget(), 'list', 'table']
                : ['cover', 'poster', 'list', 'table'];
        },

        prevPage() {
            if (!_videosReady) return;
            if (this.page > 1) {
                this._animatePageChange('prev');
            }
        },

        nextPage() {
            if (!_videosReady) return;
            if (this.page < this.totalPages) {
                this._animatePageChange('next');
            }
        },

        // Status bar 頁面跳轉 (M3g)
        goToPage(p) {
            if (!_videosReady) return;
            const num = parseInt(p);
            if (Number.isNaN(num) || num < 1 || num > this.totalPages) return;
            if (num === this.page) return;
            var direction = num > this.page ? 'next' : 'prev';
            this._animatePageChange(direction, num);
        },

        /**
         * 49a-T4 / Codex P2: 開啟隱藏 select 的 native picker
         */
        openPagePicker(selectEl) {
            if (!selectEl) return;
            if (typeof selectEl.showPicker === 'function') {
                try { selectEl.showPicker(); return; } catch (e) { /* fall through */ }
            }
            selectEl.click();
        },

        // --- 資料處理 ---
        // 123-T8c（Codex PR review P2 ＋ grok Stage 1 P2，同一 artifact 連兩輪 → 重評方向）：
        // 把 applyFilterAndSort() 的**篩選那一半**原封不動抽成純函式。
        //
        // Why：`_pickFilterStale()` 原本用「掃 _filteredVideos 有沒有 rating 0」去**猜**
        // 牆面過期了沒。那個猜法天生單向（只看得到「該離開的」，看不到「該回來的」），
        // 而且 membership 同時受其他 pill 與搜尋字影響 —— 任何「補另一邊」的猜法都還有盲點
        // （例：某片是精選但被女優 pill 排除，補了就變成每次關燈箱都重篩）。
        // 方向改成**不猜、直接算**：算一次真實 membership 跟現況比對，兩個方向都準、沒有盲點。
        //
        // ⚠️ 本函式是 applyFilterAndSort() 第一半的**逐字搬移**，不得在此加入排序、分頁或
        //    任何寫入 state 的動作 —— 它的唯一用途就是「不動 state 地問：現在該是哪些片」。
        _computeFilteredVideos() {
            // --- Stage 1: pill 精準比對（TASK-115-T2, CD-6）---
            var pillPredicate = buildPillPredicate(this.pills, _nameToGroup, _tagToGroup);
            var hasPills = !!(this.pills && this.pills.length > 0);

            // --- Stage 2: 自由文字模糊比對 (M4a) — 唯一實作在 free-text-match.js（CD-221c-2）---
            // 198b-T6（CD-198b-9）：pill 與搜尋框合成「單一版本 dict 述詞」，牆上每部作品依 _versions 順序
            // 取第一個符合者當顯示版本（都不符 → 整部作品不在牆上）。無 pill 且無搜尋字 → 傳 null 取預設版本。
            var searchMatch = buildFreeTextMatcher(this.search, _nameToGroup, _tagToGroup);
            var matches = (hasPills || searchMatch)
                ? function (version) { return pillPredicate(version) && (!searchMatch || searchMatch(version)); }
                : null;
            return _videos.map(function (w) { return pickDisplayVersion(w, matches); }).filter(Boolean);
        },

        // opts.reorder＝使用者主動重排（換條件／排序）；沒帶就沿用牆上順序（見下方 keepOrder）。
        applyFilterAndSort(skipPagination, opts = {}) {
            if (this.msActive) return; // 233b-T5 匯合點 1
            this._appliedSearch = this.search;
            _setFilteredVideos(this._computeFilteredVideos());
            this.filteredCount = _filteredVideos.length;

            // --- 排序 (M4b) ---
            // 227d：隨機＝種子＋預設版本 path 的穩定亂數；每次排序每部只算一次
            if (this.sort === 'random' && (opts.reorder || this._randomSeed == null)) this._randomSeed = Math.floor(Math.random() * 0x100000000);
            const ranks = this.sort === 'random'
                ? new Map(_filteredVideos.map((w) => [w, seededRank(this._randomSeed, sortSource(w).path)]))
                : null;
            const compare = (a, b) => {
                // 1. 女優卡置頂邏輯
                const aIsHero = a.path && a.path.indexOf('actress:') === 0;
                const bIsHero = b.path && b.path.indexOf('actress:') === 0;
                if (aIsHero && !bIsHero) return -1;
                if (!aIsHero && bIsHero) return 1;

                // 2. Random 排序
                if (this.sort === 'random') {
                    return ranks.get(a) - ranks.get(b);
                }

                // 3. 其他排序：取得比較值
                // 198b-T6（CD-198b-9）：比較值取作品的預設版本（顯示版本可能是別的版本，但排序位置不隨篩選漂移）；
                // 唯一例外 mdate 取各版本最新的加入時間。
                const sa = sortSource(a);
                const sb = sortSource(b);
                let va, vb;
                switch (this.sort) {
                    case 'title':
                        va = sa.title || '';
                        vb = sb.title || '';
                        break;
                    case 'actor':
                        va = sa.actresses || '';
                        vb = sb.actresses || '';
                        break;
                    case 'num':
                        va = sa.number || '';
                        vb = sb.number || '';
                        break;
                    case 'maker':
                        va = sa.maker || '';
                        vb = sb.maker || '';
                        break;
                    case 'date':
                        va = sa.release_date || '';
                        vb = sb.release_date || '';
                        break;
                    case 'size':
                        va = sa.size || 0;
                        vb = sb.size || 0;
                        break;
                    case 'mdate':
                        va = workMtime(a);
                        vb = workMtime(b);
                        break;
                    default:
                        va = sa.path || '';
                        vb = sb.path || '';
                }

                // 4. 比較邏輯
                if (va < vb) return this.order === 'asc' ? -1 : 1;
                if (va > vb) return this.order === 'asc' ? 1 : -1;
                return 0;
            };
            const keepOrder = !opts.reorder && !!wallOrder && wallOrder.length > 0;
            if (keepOrder) _setFilteredVideos(arrangeWall(_filteredVideos, wallOrder, { changedPath: opts.changedPath, compare: this.sort === 'random' ? null : compare }));
            else _filteredVideos.sort(compare);
            if (_videosReady) wallOrder = recordWall(_filteredVideos, keepOrder ? wallOrder : null);
            if (!_videosReady && opts.reorder) wallOrder = null;

            // --- 更新分頁 ---
            if (!skipPagination) {
                if (opts.resetPage) this.page = 1;
                this.updatePagination();
                if (_videosReady) this._syncPageState();
            }
        },

        updatePagination() {
            // F2: grid mode 禁用「全部」— perPage=0 降級為 120
            if (parseInt(this.perPage) === 0 && this.mode === 'grid') {
                this.perPage = 120;
            }
            const perPage = Math.max(0, parseInt(this.perPage) || 0);
            var slice;
            if (perPage === 0) {
                slice = _filteredVideos.slice();
                this.totalPages = 1;
                if (_videosReady) this.page = 1;
            } else {
                this.totalPages = Math.max(1, Math.ceil(_filteredVideos.length / perPage));
                if (_videosReady && this.page > this.totalPages) this.page = this.totalPages;
                if (_videosReady && this.page < 1) this.page = 1;
                const start = (this.page - 1) * perPage;
                slice = _filteredVideos.slice(start, start + perPage);
            }
            slice.forEach(_recomputeCardActorAges);
            this.paginatedVideos = slice;
        },

        // 155a CD-155a-4：收藏清單變動後補算「已經在牆上」的卡片年齡。必須經由 this.paginatedVideos
        // 讀出的 Proxy 元素寫入（Proxy set 才會觸發已渲染卡片重繪）；不可改呼叫 updatePagination()——
        // 同 key 的原始物件重新賦值不會讓 keyed x-for 重跑卡片內的 binding（主 session 實測）。
        _refreshCardActorAges() {
            (this.paginatedVideos || []).forEach(_recomputeCardActorAges);
        },

        // --- 播放影片 (PyWebView 整合；實作在 shared/play-video.js，搜尋頁共用) ---
        playVideo: playVideoVr,

        // 工具方法：從 paginatedVideos 的 index 映射到 filteredVideos 的 index
        getCurrentFilteredIndex(paginatedIndex) {
            const perPage = parseInt(this.perPage);
            return perPage === 0 ? paginatedIndex : (this.page - 1) * perPage + paginatedIndex;
        },

        // 開啟資料夾（複製路徑到剪貼簿 + PyWebView 桌面模式額外開啟資料夾）
        openLocal,

    };
}
