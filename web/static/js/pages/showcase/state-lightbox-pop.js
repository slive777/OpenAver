/**
 * state-lightbox-pop.js — Showcase ESM（199a-T3）
 *
 * 影片燈箱浮層底座：單槽（同一時間最多一個浮層）＋ 單一 DOM 宿主（.lbx-pop-host，.showcase-lightbox 的直接子節點）。
 * 第一個消費者是規格帶版本膠囊的檔案提示 verTip；T4–T7 的片名／原文／女優／簡介等浮層共用這個底座。
 * mergeState 分片（plan-199a CD-199a-3／4）：不定義 init()（FE-ALPINE-05）、頂層 key 一律 lbxPop／_lbxPop 前綴；
 * 分片內不掛任何 $watch（換片收合的 watch 在 state-base.js，與 187b 簡介層同一個位置）。
 * 時序：定位量測延到 $nextTick（x-if 內容那時才存在，FE-ALPINE-03），用遞增整數世代 _lbxPopGen 擋遲到的定位，
 * 不比對物件身分（Alpine Proxy，FE-ALPINE-14）。
 * 分片頂層不 import 會寫 window 的檔、不讀 window／document（FE-GUARD-11）：window.pathToDisplay 在呼叫時才讀。
 */

import { versionsOf } from './work-versions.js';
import { bandParts, formatRuntime, placePop, isOutsidePop, menuItems, actressMenuItems, popPlacement, hasDistinctOtitle, parseActresses, workInfoFields, orderFavoritesFirst, actorCardLines, actorSubSegments, ghostOnClose, sourceDurationPillShown } from './lbx-logic.js';
import { placeWallMenu } from './wall-logic.js';

const LBX_POP_HOVER_CLOSE_MS = 160;
const LBX_POP_HOVER_OPEN_MS = 300;   // 滑鼠停在錨點多久才開（只用於 dwell 的錨點，199b-T3）
const LBX_POP_PRESS_BOX_SEL = '.lightbox-content, .lbx-pop, .actress-picker-overlay, .modal-box';
const LBX_POP_SELECT_SRC_SEL = '.lb-title, .lbx-otitle, .lbx-pop[data-kind="title"], .lbx-pop[data-kind="otitle"]';

let _lastPopPointerPos = null;
let _popPointerTrackerBound = false;

function isSamePopPointerPos(a, b) {
    if (!a || !b) return false;
    return Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1;
}

function recordPopPointerPos(e) {
    if (Number.isFinite(e?.clientX) && Number.isFinite(e?.clientY)) {
        _lastPopPointerPos = { x: e.clientX, y: e.clientY };
        return _lastPopPointerPos;
    }
    return null;
}

function ensurePopPointerTracker() {
    if (_popPointerTrackerBound || typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    _popPointerTrackerBound = true;
    window.addEventListener('pointermove', recordPopPointerPos, { passive: true });
}

// 橫向溢出或 line-clamp 生效時縱向溢出才算截斷；FE-REVIEW-16：inline 元素量不到恆 0；FE-CSS-16：驗截斷看行為不看 computed display
function isTruncated(el) {
    if (!el) return false;
    if (el.scrollWidth > el.clientWidth + 1) return true;
    const clamp = window.getComputedStyle?.(el)?.webkitLineClamp;
    return !!clamp && clamp !== 'none' && el.scrollHeight > el.clientHeight + 1;
}

// pop 底座選項（預設＝Showcase 今天）：getVideo 影片來源、avatarClick 滑鼠點頭像。
// metaRef／hostRef 為兩個 ref 名；選項一律以 this 現算、不快取。
export function stateLightboxPop({
    getVideo = (self) => self.currentLightboxVideo,
    avatarClick = (self, name) => self.searchFromMetadata(name, 'actress'),
    metaRef = () => 'lbxMeta',
    hostRef = () => 'lbxPopHost',
} = {}) {
    return {
        // null | { kind, mode: 'hover'|'click', anchorKey, placed, style: { left, top, maxHeight? } }
        lbxPop: null,
        _lbxPopAnchorEl: null,
        _lbxPopGen: 0,
        _lbxPopTimer: null,
        _lbxPopOpenTimer: null,
        _lbxPopSwallowClick: false,
        _lbxPopPressTarget: null,
        _lbxPopIsPressing: false,
        _lbxPopSelectEl: null,
        _lbxPopSelectCleanup: null,
        _lbxPopSuppressPos: null,
        _lbxPopSuppressCleanup: null,
        _lbxPopPointerInput: false,

        _lbxPopIsTextPop() {
            return !!this.lbxPop && (this.lbxPop.kind === 'title' || this.lbxPop.kind === 'otitle');
        },

        _lbxPopHasSelectionIn(el) {
            const sel = window.getSelection?.();
            if (!sel || sel.isCollapsed || !el) return false;
            const inside = (node) => !!node && (node === el || !!el.contains?.(node));
            if (inside(sel.anchorNode) || inside(sel.focusNode)) return true;
            if (sel.rangeCount > 0 && typeof sel.getRangeAt === 'function') {
                try {
                    return inside(sel.getRangeAt(0)?.commonAncestorContainer);
                } catch (_) {
                    return false;
                }
            }
            return false;
        },

        _lbxPopHasSelection() {
            const panel = this.$refs?.[hostRef(this)]?.querySelector?.('.lbx-pop');
            return this._lbxPopHasSelectionIn(panel);
        },

        _lbxPopIsPointerOnPopOrAnchor() {
            const panel = this.$refs?.[hostRef(this)]?.querySelector?.('.lbx-pop');
            const anchor = this._lbxPopAnchorEl;
            const hovered = (el) => {
                if (!el || typeof el.matches !== 'function') return false;
                try { return !!el.matches(':hover'); } catch (_) { return false; }
            };
            return hovered(panel) || hovered(anchor);
        },

        _lbxPopShouldBlockTextOpen(el) {
            let active = false;
            if (el && typeof el.matches === 'function') {
                try { active = !!el.matches(':active'); } catch (_) { active = false; }
            }
            return active || this._lbxPopHasSelectionIn(el);
        },

        _lbxPopClearSelectLock() {
            this._lbxPopIsPressing = false;
            this._lbxPopSelectEl?.classList?.remove?.('lbx-select-target');
            this._lbxPopSelectEl = null;
            if (typeof document !== 'undefined') document.documentElement?.classList?.remove?.('lbx-select-lock');
            this._lbxPopSelectCleanup?.();
        },

        _lbxPopStartSelectLock(e) {
            this._lbxPopClearSelectLock();
            if (e?.button !== 0 || e?.pointerType === 'touch') return;
            const src = e?.target?.closest?.(LBX_POP_SELECT_SRC_SEL);
            if (!src) return;
            this._lbxPopIsPressing = true;
            this._lbxPopSelectEl = src;
            src.classList?.add?.('lbx-select-target');
            if (typeof document !== 'undefined') document.documentElement?.classList?.add?.('lbx-select-lock');
            if (typeof window.addEventListener !== 'function') return;
            const onRelease = () => {
                this._lbxPopClearSelectLock();
                if (this._lbxPopIsTextPop() && this.lbxPop.mode === 'hover' && !this._lbxPopIsPointerOnPopOrAnchor() && !this._lbxPopHasSelection()) {
                    this.lbxPopHoverEnd();
                }
            };
            window.addEventListener('pointerup', onRelease, { passive: true });
            window.addEventListener('pointercancel', onRelease, { passive: true });
            window.addEventListener('blur', onRelease);
            this._lbxPopSelectCleanup = () => {
                window.removeEventListener?.('pointerup', onRelease);
                window.removeEventListener?.('pointercancel', onRelease);
                window.removeEventListener?.('blur', onRelease);
                this._lbxPopSelectCleanup = null;
            };
        },

        _lbxPopArmHoverSuppress() {
            ensurePopPointerTracker();
            if (!_lastPopPointerPos) {
                this._lbxPopClearHoverSuppress();
                return;
            }
            this._lbxPopSuppressPos = { x: _lastPopPointerPos.x, y: _lastPopPointerPos.y };
            if (this._lbxPopSuppressCleanup || typeof window.addEventListener !== 'function') return;
            const onMove = (e) => {
                const pos = recordPopPointerPos(e);
                if (pos && !isSamePopPointerPos(pos, this._lbxPopSuppressPos)) {
                    this._lbxPopClearHoverSuppress();
                }
            };
            window.addEventListener('pointermove', onMove, { passive: true });
            this._lbxPopSuppressCleanup = () => {
                window.removeEventListener?.('pointermove', onMove);
                this._lbxPopSuppressCleanup = null;
            };
        },

        _lbxPopClearHoverSuppress() {
            this._lbxPopSuppressPos = null;
            this._lbxPopSuppressCleanup?.();
        },

        _lbxPopClearTimer() {
            if (this._lbxPopTimer) {
                clearTimeout(this._lbxPopTimer);
                this._lbxPopTimer = null;
            }
        },

        _lbxPopClearOpenTimer() {
            if (this._lbxPopOpenTimer) {
                clearTimeout(this._lbxPopOpenTimer);
                this._lbxPopOpenTimer = null;
            }
        },

        // 取代現有浮層（單槽）。anchorEl 只存起來，量測延到 $nextTick。
        lbxPopOpen(kind, anchorEl, { mode = 'click', anchorKey = '', point = null } = {}) {
            if (this._navBlockedByFocalEdit?.()) return;
            window.ShowcaseAnimations?.killGhosts?.('pop');
            this._lbxPopClearTimer();
            this._lbxPopClearOpenTimer();
            const gen = ++this._lbxPopGen;
            this._lbxPopAnchorEl = anchorEl || null;
            this.lbxPop = { kind, mode, anchorKey, point, placed: false, style: { left: '0px', top: '0px' } };
            this.$nextTick?.(() => this._lbxPopPlace(gen));
        },

        // 量完一次寫入（整包替換才會重繪）；任何量測值取不到 → 維持不可見、不 throw
        _lbxPopPlace(gen, settle = false) {
            if (gen !== this._lbxPopGen || !this.lbxPop) return;
            const panel = this.$refs?.[hostRef(this)]?.querySelector?.('.lbx-pop');
            if (!panel) return;
            if (this.lbxPop.point) {
                const pos = placeWallMenu({
                    x: this.lbxPop.point.x,
                    y: this.lbxPop.point.y,
                    width: panel.offsetWidth,
                    height: panel.offsetHeight,
                    viewportWidth: document.documentElement.clientWidth,
                    viewportHeight: document.documentElement.clientHeight,
                });
                this.lbxPop = { ...this.lbxPop, placed: true, style: { left: pos.left + 'px', top: pos.top + 'px' } };
                return;
            }
            const anchor = this._lbxPopAnchorEl;
            if (!anchor || typeof anchor.getBoundingClientRect !== 'function') return;
            // 限定在燈箱內查封面（搜尋頁兩個燈箱共用 .showcase-lightbox，FE-JS-03）
            const coverEl = anchor.closest?.('.lightbox-content')?.querySelector('.lightbox-cover');
            if (!coverEl) return;
            let anchorRect = anchor.getBoundingClientRect();
            // 片名錨點是整個 .lb-title（★＋片名文字）：浮層左緣要從片名文字起算，免得蓋住 ★。
            // 模板裡 .lb-title 的直接子 <span> 只有片名文字那一個（★ 是 <button>，內含 <i>）
            if (this.lbxPop.kind === 'title') {
                const textLeft = anchor.querySelector?.(':scope > span')?.getBoundingClientRect?.().left;
                if (Number.isFinite(textLeft)) {
                    anchorRect = { left: textLeft, right: anchorRect.right, top: anchorRect.top, bottom: anchorRect.bottom };
                }
            }
            const coverBottom = coverEl.getBoundingClientRect().bottom;
            let titleMaxW = null;
            if (this.lbxPop.kind === 'title') {
                const actsLeft = anchor.closest?.('.lbx-title-row')?.querySelector?.('.lbx-title-acts')?.getBoundingClientRect?.().left;
                const w = actsLeft - anchorRect.left;
                if (Number.isFinite(w) && w > 0) titleMaxW = w;
            }
            const isCard = this.lbxPop.kind === 'actorCard';
            if (isCard && !settle) panel.style?.removeProperty?.('--lbx-card-photo-h');
            const prevMaxW = panel.style?.getPropertyValue?.('max-width') ?? '';
            if (titleMaxW !== null) {
                panel.style?.setProperty?.('max-width', titleMaxW + 'px');
            } else {
                panel.style?.removeProperty?.('max-width');
            }
            const popSize = { w: panel.offsetWidth, h: panel.offsetHeight };
            if (prevMaxW) panel.style?.setProperty?.('max-width', prevMaxW);
            else panel.style?.removeProperty?.('max-width');
            const photo = isCard && !settle ? panel.querySelector?.('.lbx-actor-card__photo') : null;
            const photoH = photo ? photo.offsetHeight : 0;
            const shrinkMax = Math.max(0, photoH - 120);
            const vw = window.innerWidth;
            const vh = window.innerHeight;
            const nums = [anchorRect.left, anchorRect.right, anchorRect.top, anchorRect.bottom, coverBottom, popSize.w, popSize.h, vw, vh];
            if (!nums.every(Number.isFinite)) return;
            const placement = popPlacement(this.lbxPop.kind);
            const pos = placePop({
                anchorRect,
                coverBottom,
                vw,
                vh,
                popSize,
                mode: placement.mode,
                align: placement.align,
                interactive: this.lbxPop.mode === 'click',
                ...(isCard ? { shrinkMax } : {}),
            });
            const style = { left: pos.left + 'px', top: pos.top + 'px' };
            if (titleMaxW !== null) style.maxWidth = titleMaxW + 'px';
            const shrink = isCard && !settle ? pos.shrink || 0 : 0;
            if (shrink > 0) style['--lbx-card-photo-h'] = (photoH - shrink) + 'px';
            if (shrink > 0) {
                this.lbxPop = { ...this.lbxPop, placed: false, style };
                this.$nextTick?.(() => this._lbxPopPlace(gen, true));
                return;
            }
            if (isCard && settle && this.lbxPop.style['--lbx-card-photo-h'] !== undefined) {
                style['--lbx-card-photo-h'] = this.lbxPop.style['--lbx-card-photo-h'];
            }
            if (pos.maxHeight !== undefined) style.maxHeight = pos.maxHeight + 'px';
            this.lbxPop = { ...this.lbxPop, placed: true, style };
        },

        // 同 kind＋同 anchorKey＋click 模式 → 收；否則開
        lbxPopToggle(kind, anchorEl, opts) {
            const cur = this.lbxPop;
            if (cur && cur.kind === kind && cur.mode === 'click' && cur.anchorKey === (opts?.anchorKey ?? '')) {
                this.lbxPopClose();
                return;
            }
            this.lbxPopOpen(kind, anchorEl, opts);
        },

        lbxMetaToTop() {
            const meta = this.$refs?.[metaRef(this)];
            if (meta) meta.scrollTop = 0;
        },

        // lbxPop 已是 null 時零成本早退（@resize.window 與 closeLightbox 會在浮層沒開時也呼叫）
        lbxPopClose({ restoreFocus = false, immediate = false } = {}) {
            this._lbxPopClearTimer();
            this._lbxPopClearOpenTimer();   // 關閉一律取消尚未到期的停留計時（浮層為空時也要清）
            this._lbxPopClearSelectLock();
            this._lbxPopGen++;
            const cur = this.lbxPop;
            if (immediate) window.ShowcaseAnimations?.killGhosts?.('pop');
            if (!cur) return;
            const anchor = this._lbxPopAnchorEl;
            if (ghostOnClose({ placed: cur.placed, immediate, prefersReducedMotion: window.OpenAver?.prefersReducedMotion })) {
                const host = this.$refs?.[hostRef(this)];
                const panel = host?.querySelector?.('.lbx-pop');
                if (panel) window.ShowcaseAnimations?.createGhost?.(panel, { parent: host.parentElement, kind: 'pop' })?.release();
            }
            this.lbxPop = null;
            this._lbxPopAnchorEl = null;
            this._lbxPopArmHoverSuppress();
            if (restoreFocus && cur.mode === 'click' && anchor && anchor.isConnected) anchor.focus?.();
        },

        // hover／鍵盤焦點開浮層（綁 @pointerenter 與 @focus）。忽略條件全在這一處。
        // opts.dwell（只對滑鼠 pointerenter 生效）：停留 LBX_POP_HOVER_OPEN_MS 才開；鍵盤 focus 不等
        lbxPopHoverStart(e, kind, anchorKey, opts = {}) {
            const el = e?.currentTarget;
            if (!el) return;
            if (this._lightboxAnimating) return;
            if (this.lbxPop && this.lbxPop.mode === 'click') return;
            if (e.type === 'pointerenter') {
                ensurePopPointerTracker();
                const pos = recordPopPointerPos(e);
                if (this._lbxPopSuppressPos) {
                    if (pos && !isSamePopPointerPos(pos, this._lbxPopSuppressPos)) {
                        this._lbxPopClearHoverSuppress();
                    } else {
                        return;
                    }
                }
                if (e.pointerType !== 'mouse' && e.pointerType !== 'pen') return;
                if ((kind === 'title' || kind === 'otitle') && e.buttons) return;
                // hover 能力檢查只對指標；鍵盤 focus（:focus-visible）在無 hover 裝置（平板接鍵盤）上也要能開
                if (window.matchMedia?.('(any-hover: hover)')?.matches === false) return;
            }
            if (e.type === 'focus') {
                let visible = false;
                try { visible = !!el.matches?.(':focus-visible'); } catch (_) { visible = false; }
                if (!visible) return;
            }
            if ((kind === 'title' || kind === 'otitle') && !isTruncated(el)) return;
            if (this._lbxPopIsTextPop() && this._lbxPopHasSelection()) return;
            this._lbxPopClearTimer();
            const cur = this.lbxPop;
            if (cur && cur.mode === 'hover' && cur.kind === kind && cur.anchorKey === anchorKey) return;
            if (opts.dwell && e.type === 'pointerenter') {
                this._lbxPopClearOpenTimer();
                this._lbxPopOpenTimer = setTimeout(() => {
                    this._lbxPopOpenTimer = null;
                    if ((kind === 'title' || kind === 'otitle') && this._lbxPopShouldBlockTextOpen(el)) return;
                    if (this._lbxPopIsTextPop() && this._lbxPopHasSelection()) return;
                    this.lbxPopOpen(kind, el, { mode: 'hover', anchorKey });
                }, LBX_POP_HOVER_OPEN_MS);
                return;
            }
            this.lbxPopOpen(kind, el, { mode: 'hover', anchorKey });
        },

        // 離開錨點：只在 hover 模式、160ms 後才收；期間再進任何錨點就不收
        lbxPopHoverEnd() {
            this._lbxPopClearOpenTimer();   // 離開錨點即取消尚未到期的停留計時（此時還沒有浮層也要清）
            if (!this.lbxPop || this.lbxPop.mode !== 'hover') return;
            this._lbxPopClearTimer();
            this._lbxPopTimer = setTimeout(() => {
                this._lbxPopTimer = null;
                if (!this.lbxPop || this.lbxPop.mode !== 'hover') return;
                if (this._lbxPopIsTextPop()) {
                    if (this._lbxPopHasSelection()) return;
                    if (this._lbxPopIsPressing || this._lbxPopIsPointerOnPopOrAnchor()) return;
                }
                this.lbxPopClose();
            }, LBX_POP_HOVER_CLOSE_MS);
        },

        // 主 session 裁決（觸控／無 hover 裝置）：點「目前這顆」版本膠囊 → 開關 verTip（click 模式）；
        // 點別顆照舊切版本。綁在膠囊的 @click.capture，必須先於 T2 的 @click.stop="switchLightboxVersion(...)" 執行，
        // 否則切版本後 currentLightboxVideo 已變，會把「剛切過去的那顆」誤判成目前這顆。
        lbxVerCapTap(e, path) {
            const el = e?.currentTarget;
            if (!el || path !== getVideo(this)?.path) return;
            const touch = e.pointerType === 'touch' || window.matchMedia?.('(hover: none)')?.matches === true;
            if (!touch) return;
            this.lbxPopToggle('verTip', el, { mode: 'click', anchorKey: path });
        },

        // 觸控／無 hover 裝置：點片名／原文開關全文浮層（click 模式——hover 模式會被觸控放開後的 pointerleave 立刻收掉）。
        // 滑鼠使用者點片名什麼都不發生（hover 已開，click 再 toggle 會把它關掉）。未截斷的片名不開。
        lbxPopTapOpen(e, kind, anchorKey) {
            const el = e?.currentTarget;
            if (!el) return;
            const noHover = window.matchMedia?.('(any-hover: hover)')?.matches === false;
            if (e.pointerType !== 'touch' && !noHover) return;
            if ((kind === 'title' || kind === 'otitle') && !isTruncated(el)) return;
            this.lbxPopToggle(kind, el, { mode: 'click', anchorKey });
        },

        // 收藏女優頭像（199b-T3）：滑鼠點＝看她的片（hover 已開小卡）；觸控／無 hover 裝置點＝開關小卡；
        // 鍵盤 Enter／Space 觸發的 click（detail 0）一律看她的片——小卡只經鍵盤 focus 開，不經 click。
        lbxActorAvatarTap(e, name) {
            if (e.detail === 0) { this.searchFromMetadata(name, 'actress'); return; }
            const touch = e.pointerType === 'touch' || window.matchMedia?.('(any-hover: hover)')?.matches === false;
            if (touch) {
                this.lbxPopToggle('actorCard', e.currentTarget, { mode: 'click', anchorKey: name });
                return;
            }
            avatarClick(this, name);
        },

        // 小卡內容（199b-T3）：anchorKey＝片上寫的名字；開啟當下現讀（片數會隨「隱藏未連線硬碟」變動）。
        // 永遠回物件：x-if 拆除重繪時 lbxPop 可能已是 null
        lbxActorCard() {
            const name = this.lbxPop?.kind === 'actorCard' ? this.lbxPop.anchorKey : '';
            const entity = name ? this.lbxActorEntity?.(name) : null;
            if (!entity) return { name: '', photo: '', rows: [] };
            return actorCardLines(entity, {
                ageAtRelease: this._lbActorAges?.[name] ?? null,
                count: this.actressWorkCount(entity),
                t: (k, p) => window.t(k, p),
            });
        },

        // ⋯ 選單項目（條件在 lbx-logic.menuItems；模板只讀 lbxMenuHas，不再各自寫一份 gate）
        lbxMenuItems() {
            return menuItems(getVideo(this), {
                sampleCount: (getVideo(this)?.sample_images || []).length,
                trVisible: this.lbTrShowOnTitle() || this.lbTrShowOnOtitle(),
                hasPath: !!getVideo(this)?.path,
                canFocal: !!getVideo(this)?.path && !this.lbIsBorrowed?.() && !!getVideo(this)?.has_cover,
                hasNumber: !!getVideo(this)?.number,
            });
        },

        lbxMenuHas(id) {
            return this.lbxMenuItems().some((i) => i.id === id);
        },

        actressMenuItems() {
            // 無條件讀取，讓 Alpine 訂閱照片載入後的對焦狀態。
            const focalVisible = this._focalIconVisible();
            return actressMenuItems({
                isFavorite: this.currentLightboxActress?.is_favorite,
                favoriteMode: this.showFavoriteActresses,
                focalVisible,
                maskVisible: this._maskVisible,
            });
        },

        actressMenuHas(id) {
            return this.actressMenuItems().some((item) => item.id === id);
        },

        actressMenuShown() {
            return this.actressMenuItems().length > 0;
        },

        lbxHasOtitle() {
            return hasDistinctOtitle(getVideo(this));
        },

        // 燈箱根節點 @pointerdown.window：點在浮層與其自己的開鈕之外 → 收（不還焦點）
        // 同一下點擊若收掉了浮層，記下來：接著的 backdrop click 只當作「收浮層」，不關燈箱（與 Esc 先收浮層一致）
        lbxPopOnPointerDown(e) {
            ensurePopPointerTracker();
            recordPopPointerPos(e);
            this._lbxPopPressTarget = e?.target ?? null;
            this._lbxPopSwallowClick = false;
            if (this.lbxPop) {
                const panel = this.$refs?.[hostRef(this)]?.querySelector?.('.lbx-pop');
                if (isOutsidePop(e?.target, panel, this._lbxPopAnchorEl)) {
                    this.lbxPopClose();
                    this._lbxPopSwallowClick = true;
                }
            }
            this._lbxPopStartSelectLock(e);
        },

        lbxPopNoteInput(isPointer) {
            this._lbxPopPointerInput = !!isPointer;
        },

        lbxPressedInBox() {
            return !!this._lbxPopPressTarget?.closest?.(LBX_POP_PRESS_BOX_SEL);
        },

        lbxPopIs(kind, anchorKey) {
            return !!this.lbxPop && this.lbxPop.kind === kind && this.lbxPop.anchorKey === anchorKey;
        },

        // verTip 內容：檔名（路徑最後一段）＋ 編碼／實際片長／大小（與規格帶同源 bandParts，去掉等級）
        lbxVerTipParts() {
            const key = this.lbxPop?.anchorKey;
            const ver = versionsOf(getVideo(this)).find((x) => x.path === key);
            if (!ver) return { name: '', specs: [] };
            const shown = typeof window.pathToDisplay === 'function' ? window.pathToDisplay(ver.path) : ver.path;
            const name = String(shown || '').split(/[\\/]/).pop();
            const specs = bandParts(ver, { formatSize: (b) => this.formatSize(b), formatRuntime })
                .filter((p) => p.id !== 'tier')
                .map((p) => p.text);
            return { name, specs };
        },

        // 第 3 列（199a-T5）：女優名單／作品資訊欄位。讀 currentLightboxVideo，屬 pop 分片的外求（CD-199a-3 已接受）；不放進 fit 分片
        lbxActressList() {
            return orderFavoritesFirst(parseActresses(getVideo(this)), (n) => !!this._lbActorFavs?.[n]);
        },

        lbxActorSub(name) {
            const fav = this._lbActorFavs?.[name];
            if (!fav) return [];
            return actorSubSegments({ ageAtRelease: this._lbActorAges?.[name] ?? null, height: fav.height, cup: fav.cup, t: (k, p) => window.t(k, p) });
        },

        // 頭像表鍵集合（199b-T1，D3）：排序後串成字串，餵給 lbxFitSig 的第三引數；放這裡不放 fit 分片（fit 外求 0）
        lbxFavKey() {
            return Object.keys(this._lbActorFavs || {}).sort().join('\u0000');
        },

        lbxInfoField(id) {
            return workInfoFields(getVideo(this), { releaseClickable: this._isReleaseClickable(getVideo(this)) }).find((f) => f.id === id);
        },

        lbxInfoHas(id) {
            return !!this.lbxInfoField(id);
        },

        // 文字區「來源 xxx 分」膠囊開關（207a-T1）：實際片長可信時藏起；ⓘ 那列不受影響
        lbxSrcPillShown() {
            return sourceDurationPillShown(getVideo(this));
        },
    };
}
