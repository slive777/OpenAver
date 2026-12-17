/**
 * state-lbx-stills.js — 劇照 Alpine 分片工廠（TASK-222-T3a）
 *
 * 無 init()（FE-ALPINE-05）；無 gsap／querySelector（root 由 deps 傳入）。
 * deps = { key, isOpen, urls, coverUrl, root, legacyOpen, motion?, coverAr? }
 * 皆以 (s) 傳入分片 this。
 */

import { clampIdx, stepIdx } from './lbx-stills.js';
import { createWheelNav } from './wheel-nav.js';
import { detectSwipe } from './swipe.js';

/**
 * @param {{
 *   key: (s: object) => string,
 *   isOpen: (s: object) => boolean,
 *   urls: (s: object) => string[],
 *   coverUrl: (s: object) => string,
 *   root: (s: object) => object | null,
 *   legacyOpen: (s: object, urls: string[]) => void,
 *   motion?: {
 *     enter?: Function,
 *     exit?: Function,
 *     step?: Function,
 *     kill?: Function,
 *     resize?: Function,
 *   },
 *   coverAr?: (s: object) => number | undefined,
 * }} deps
 */
export function lbxStillsState(deps = {}) {
    const keyFn = deps.key || (() => '');
    const openFn = deps.isOpen || (() => false);
    const urlsFn = deps.urls || (() => []);
    const coverUrlFn = deps.coverUrl || (() => '');
    const rootFn = deps.root || (() => null);
    const legacyOpenFn = deps.legacyOpen || (() => {});
    const motion = deps.motion;
    const coverArFn = deps.coverAr;
    const wheelH = createWheelNav();
    const wheelV = createWheelNav({ axis: 'vertical' });

    function urlsOf(s) {
        const u = urlsFn(s);
        return Array.isArray(u) ? u : [];
    }

    function arOf(s) {
        if (typeof coverArFn !== 'function') return undefined;
        return coverArFn(s);
    }

    return {
        lbxStillsOn: false,
        lbxStillsKey: '',
        lbxStillsIdx: 0,
        lbxStillsSig: '',

        lbxStillsWheel(event, horizontal) {
            const strip = event.target.closest('.lbx-stills-strip');
            if (strip) {
                const rail = deps.rail?.(strip);
                if (rail) rail.scrollLeft += horizontal ? event.deltaX : event.deltaY;
                event.preventDefault();
                return;
            }
            const callbacks = { onLeft: () => this.lbxStillsPrev(), onRight: () => this.lbxStillsNext(),
                onUp: () => this.lbxStillsPrev(), onDown: () => this.lbxStillsNext() };
            const triggered = (horizontal ? wheelH : wheelV).feed(event, callbacks);
            if (!horizontal || triggered) event.preventDefault();
        },

        lbxStillsTouchStart(event, startX, startY) {
            if (!event.target?.closest?.('.lbx-stills-stage')) {
                if (arguments.length > 1) return [null, null];
                this._lbTouchStartX = null;
                this._lbTouchStartY = null;
            }
        },

        lbxStillsTouchEnd(endX, endY, startX = this._lbTouchStartX, startY = this._lbTouchStartY) {
            const dir = detectSwipe(startX, startY, endX, endY, 50);
            if (arguments.length < 3) {
                this._lbTouchStartX = null;
                this._lbTouchStartY = null;
            }
            if (dir === 'left') this.lbxStillsNext();
            else if (dir === 'right') this.lbxStillsPrev();
        },

        lbxStillsActive() {
            return this.lbxStillsOn && this.lbxStillsKey === keyFn(this) && openFn(this);
        },

        lbxStillsUrls() {
            return urlsOf(this);
        },

        lbxStillsCoverUrl() {
            const v = coverUrlFn(this);
            return typeof v === 'string' ? v : '';
        },

        lbxStillsGateOk() {
            const root = rootFn(this);
            if (!root) return false;
            const cs = globalThis.getComputedStyle(root);
            const raw = cs && typeof cs.getPropertyValue === 'function'
                ? cs.getPropertyValue('--lbx-stills-ok')
                : '';
            return String(raw).trim() === '1';
        },

        lbxStillsEnter() {
            const urls = urlsOf(this);
            if (!urls.length) return;
            this.cancelAddLbTag?.();
            this.lbxPopClose?.({ immediate: true });
            // INV-S0：Key → Sig → Idx → On（同步；其後才准非同步）
            this.lbxStillsKey = keyFn(this);
            this.lbxStillsSig = urls.join('\n');
            this.lbxStillsIdx = 0;
            this.lbxStillsOn = true;
            const root = rootFn(this);
            motion?.enter?.(root, { urls, idx: this.lbxStillsIdx, ar: arOf(this) });
        },

        lbxStillsExit() {
            const root = rootFn(this);
            const ar = arOf(this);
            this.lbxStillsOn = false;
            this.lbxStillsKey = '';
            this.lbxStillsSig = '';
            this.lbxStillsIdx = 0;
            motion?.exit?.(root, { ar });
        },

        lbxStillsReset() {
            const root = rootFn(this);
            this.lbxStillsOn = false;
            this.lbxStillsKey = '';
            this.lbxStillsSig = '';
            this.lbxStillsIdx = 0;
            motion?.kill?.(root);
        },

        lbxStillsToggle() {
            if (this.lbxStillsActive()) {
                this.lbxStillsExit();
                return;
            }
            if (this.lbxStillsGateOk()) {
                this.lbxStillsEnter();
                return;
            }
            legacyOpenFn(this, urlsOf(this));
        },

        lbxStillsJump(i) {
            if (!this.lbxStillsActive()) return;
            const urls = urlsOf(this);
            const n = urls.length;
            if (n <= 0) return;
            const next = clampIdx(i, n);
            if (next === this.lbxStillsIdx) return;
            const dir = next > this.lbxStillsIdx ? 1 : -1;
            this.lbxStillsIdx = next;
            motion?.step?.(rootFn(this), { idx: next, dir, urls });
        },

        lbxStillsPrev() {
            if (!this.lbxStillsActive()) return;
            const urls = urlsOf(this);
            const n = urls.length;
            const next = stepIdx(this.lbxStillsIdx, -1, n);
            if (next === this.lbxStillsIdx) return;
            this.lbxStillsIdx = next;
            motion?.step?.(rootFn(this), { idx: next, dir: -1, urls });
        },

        lbxStillsNext() {
            if (!this.lbxStillsActive()) return;
            const urls = urlsOf(this);
            const n = urls.length;
            const next = stepIdx(this.lbxStillsIdx, 1, n);
            if (next === this.lbxStillsIdx) return;
            this.lbxStillsIdx = next;
            motion?.step?.(rootFn(this), { idx: next, dir: 1, urls });
        },

        lbxStillsSync() {
            const key = keyFn(this);
            const open = openFn(this);
            if (!this.lbxStillsOn) return;
            if (!open || this.lbxStillsKey !== key) {
                this.lbxStillsReset();
            }
        },

        lbxStillsOnResize() {
            if (!this.lbxStillsOn) return;
            if (!this.lbxStillsGateOk()) {
                this.lbxStillsReset();
                return;
            }
            motion?.resize?.(rootFn(this), { idx: this.lbxStillsIdx });
        },

        lbxStillsOnDataChange() {
            if (!this.lbxStillsOn) return;
            const sig = urlsOf(this).join('\n');
            if (sig !== this.lbxStillsSig) {
                this.lbxStillsReset();
            }
        },
    };
}
