/**
 * state-wall-menu.js — 影片牆右鍵選單狀態與事件分片（TASK-233b-T2）
 *
 * mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */

import {
    contextMenuVerdict,
    contextMenuSource,
    wallMenuItems,
    placeWallMenu,
    hitsSelection,
    canStartPress,
    pressMoved,
} from '@/showcase/wall-logic.js';

const EDITABLE_SEL = 'input, textarea, [contenteditable]:not([contenteditable="false"])';
const CHROME_SEL = '.showcase-toolbar, .showcase-conditions, .showcase-footer, .fluent-toast';
const LONG_PRESS_MS = 500;
const PRESS_EXCLUDE_SEL = 'button, a, .card-info';

export function stateWallMenu() {
    return {
        wallMenu: null,
        _wallMenuGen: 0,
        _wallMenuReturnFocus: null,
        _wallEatClick: false,
        _wallSelHit: false,
        _wallHadSel: false,
        _wallPointerType: '',
        _wallPress: null,

        wallMenuMouseDown(e) {
            const sel = window.getSelection?.();
            const hasSel = !!(sel && !sel.isCollapsed && String(sel.toString?.() || '').length > 0);
            this._wallHadSel = hasSel;
            if (hasSel && typeof sel.getRangeAt === 'function') {
                const range = sel.getRangeAt(0);
                const rects = range?.getClientRects ? Array.from(range.getClientRects()) : [];
                this._wallSelHit = hitsSelection(e.clientX, e.clientY, rects);
            } else {
                this._wallSelHit = false;
            }
        },

        wallMenuPointerDown(e) {
            this._wallEatClick = false; // 233b-T6 每次按下歸零
            this._wallPointerType = e?.pointerType || '';
            if (this.wallMenu && !e?.target?.closest?.('.wall-menu')) {
                this.wallMenuClose();
                if (e.button === 0) this._wallEatClick = true;
            }
            this.wallPressStart(e);
        },

        wallMenuClickCapture(e) {
            if (!this._wallEatClick) return this.wallTagsClickCapture?.(e);
            this._wallEatClick = false;
            e?.preventDefault?.();
            e?.stopPropagation?.();
        },

        wallMenuContextMenu(e) {
            const target = e?.target;
            if (target?.closest?.('.wall-menu')) {
                e.preventDefault();
                return;
            }
            if (this.lightboxOpen && target?.closest?.('.showcase-lightbox')) {
                this._lbxContextMenu(e);
                return;
            }

            const blocked = !!(
                this.showFavoriteActresses ||
                this.lightboxOpen ||
                this.sampleGalleryOpen ||
                this.similarModeOpen ||
                this.similarModeMobileOpen ||
                this.rescrapeOpen ||
                this.removeActressModalOpen ||
                this.deleteVideoModalOpen ||
                this.actressAddPanelOpen ||
                this._pickerOpen ||
                this.advEditOpen ||
                this.actressEditOpen
            );

            const verdict = contextMenuVerdict({
                shiftKey: !!e?.shiftKey,
                ctrlKey: !!e?.ctrlKey,
                button: e?.button,
                pointerType: e?.pointerType || this._wallPointerType,
                inEditable: !!target?.closest?.(EDITABLE_SEL),
                onSelection: !!this._wallSelHit,
                blocked,
                inChrome: !!target?.closest?.(CHROME_SEL),
            });

            if (verdict === 'native') {
                this.wallMenuClose();
                return;
            }
            if (verdict === 'touch') {
                if (target?.closest?.('.card-info')) {
                    this.wallMenuClose();
                    return;
                }
                e.preventDefault();
                this.wallMenuClose();
                this.wallPressFire();
                return;
            }
            if (this.wallJobLocked?.()) {
                e.preventDefault();
                return;
            }

            const card = target?.closest?.('[data-wall-path]');
            const path = card ? card.getAttribute('data-wall-path') : null;
            const video = path
                ? (this.paginatedVideos || []).find((v) => v.path === path)
                : undefined;
            const kind = this.msActive
                ? (card ? 'group' : 'blankMulti')
                : (card ? 'card' : 'blank');
            const items = wallMenuItems(kind, video);
            if (!items.length) {
                this.wallMenuClose();
                return;
            }

            e.preventDefault();
            if (this.msActive && path && !this.msMarks[path]) this.msEnter?.(path);
            const source = contextMenuSource(e);
            if (source !== 'keyboard' && !this._wallHadSel) {
                window.getSelection?.()?.removeAllRanges?.();
            }
            if (source === 'ctrlclick') this._wallEatClick = true;

            this.wallMenuClose();
            const gen = ++this._wallMenuGen;
            this._wallMenuReturnFocus = source === 'keyboard' ? target : null;
            const rect = source === 'keyboard' ? target?.getBoundingClientRect?.() : null;
            const x = source === 'keyboard' && rect ? rect.left + 8 : e.clientX;
            const y = source === 'keyboard' && rect ? rect.top + 8 : e.clientY;
            this.wallMenu = {
                path,
                items: wallMenuItems(kind, video, { allPicked: this.msAllPicked }),
                left: 0,
                top: 0,
                placed: false,
            };

            this.$nextTick?.(() => {
                if (gen !== this._wallMenuGen || !this.wallMenu) return;
                const el = this.$refs?.wallMenuHost?.querySelector?.('.wall-menu');
                if (!el) return;
                const { left, top } = placeWallMenu({
                    x,
                    y,
                    width: el.offsetWidth,
                    height: el.offsetHeight,
                    viewportWidth: document.documentElement.clientWidth,
                    viewportHeight: document.documentElement.clientHeight,
                });
                this.wallMenu = { ...this.wallMenu, left, top, placed: true };
                if (source === 'keyboard') {
                    setTimeout(() => {
                        if (gen !== this._wallMenuGen || !this.wallMenu) return;
                        this.$refs?.wallMenuHost?.querySelector?.('[role="menuitem"]')?.focus?.({ preventScroll: true });
                    }, 0);
                }
            });
        },

        _lbxContextMenu(e) {
            const target = e?.target;
            if (!target.closest('.lightbox-content, .lbx-pop') || target.closest('.lbx-stills-stage')) return;
            const verdict = contextMenuVerdict({
                shiftKey: !!e?.shiftKey,
                ctrlKey: !!e?.ctrlKey,
                button: e?.button,
                pointerType: e?.pointerType || this._wallPointerType,
                inEditable: !!target.closest(EDITABLE_SEL),
                onSelection: !!this._wallSelHit,
                blocked: false,
                inChrome: false,
            });
            if (verdict === 'native' || verdict === 'touch') return;
            if (this._maskVisible) {
                e.preventDefault();
                return;
            }
            if (target.closest('.lbx-pop') && (this.lbxPop?.kind === 'menu' || this.lbxPop?.kind === 'actressMenu')) {
                e.preventDefault();
                return;
            }
            const moreBtn = target.closest('.showcase-lightbox')?.querySelector('[data-lbx-anchor="menu"], [data-lbx-anchor="actressMenu"]');
            if (!moreBtn) return;
            const kind = moreBtn.getAttribute('data-lbx-anchor');
            e.preventDefault();
            const source = contextMenuSource(e);
            if (source !== 'keyboard' && !this._wallHadSel) {
                window.getSelection?.()?.removeAllRanges?.();
            }
            if (source === 'ctrlclick') this._wallEatClick = true; // Mac 的 Ctrl＋點按放開時還會送一次 click，要吃掉它，否則會觸發底下的東西
            const opts = { mode: 'click', anchorKey: kind };
            if (source !== 'keyboard') opts.point = { x: e.clientX, y: e.clientY };
            this.lbxPopOpen(kind, moreBtn, opts);
        },

        wallMenuKeydown(e) {
            this._wallEatClick = false;
            this._wallPointerType = '';
            this._wallSelHit = false;
            if (!this.wallMenu) return false;
            if (e?.isComposing) return true;
            if (e?.key === 'Escape') {
                e.preventDefault();
                this.wallMenuClose({ restoreFocus: true });
                return true;
            }
            if (e?.key === 'ArrowDown' || e?.key === 'ArrowUp') {
                e.preventDefault();
                const items = Array.from(this.$refs?.wallMenuHost?.querySelectorAll?.('[role="menuitem"]:not([disabled])') || []);
                if (!items.length) return true;
                const idx = items.indexOf(document.activeElement);
                const nextIdx = e.key === 'ArrowDown'
                    ? (idx === -1 ? 0 : (idx + 1) % items.length)
                    : (idx === -1 ? items.length - 1 : (idx - 1 + items.length) % items.length);
                items[nextIdx]?.focus?.({ preventScroll: true });
                return true;
            }
            if (e?.key === 'Tab') {
                this.wallMenuClose({ restoreFocus: true });
                return true;
            }
            return true;
        },

        wallMenuWheel() {
            if (!this.wallMenu) return false;
            this.wallMenuClose();
            return true;
        },

        wallMenuClose({ restoreFocus = false } = {}) {
            if (!this.wallMenu) return;
            this._wallMenuGen++;
            const returnEl = this._wallMenuReturnFocus;
            this._wallMenuReturnFocus = null;
            this.wallMenu = null;
            if (restoreFocus && returnEl?.isConnected) {
                returnEl.focus?.({ preventScroll: true });
            }
        },

        wallMenuRun(id) {
            const path = this.wallMenu?.path;
            this.wallMenuClose();
            if (id === 'multi') {
                this.msEnter?.(path);
                return;
            }
            if (id === 'selectAll') {
                this.msSelectPage?.();
                return;
            }
            if (id === 'batchPick') {
                this.wallPickBatch?.();
                return;
            }
            if (id === 'batchTags') {
                this.wallTagsOpen?.();
                return;
            }
            if (id === 'batchSamples') {
                this.wallStillsBatch?.();
                return;
            }
            if (!path) return;
            const video = (this.paginatedVideos || []).find((v) => v.path === path);
            if (!video) return;
            if (id === 'pick') {
                this.wallPickSingle?.(video);
            } else if (id === 'samples') {
                if (this._fetchSamplesLoading || !video.path || !video.number) return;
                delete this._fetchSamplesFailed[video.path];
                this.showToast(window.t('showcase.wall.samples_downloading'), 'info', 600000);
                this.fetchSamples?.(video);
            } else if (id === 'rescrape') {
                this.openRescrape(video, 'lightbox');
            }
        },

        wallPressStart(e) {
            this.wallPressCancel();
            const work = e?.target?.closest?.('[data-wall-path]');
            if (!canStartPress({
                pointerType: e?.pointerType,
                isPrimary: e?.isPrimary,
                msActive: this.msActive,
                onWork: !!work,
                onExcluded: !!e?.target?.closest?.(PRESS_EXCLUDE_SEL),
            })) return;
            const path = work.getAttribute('data-wall-path');
            this._wallPress = {
                id: e.pointerId,
                path,
                x: e.clientX,
                y: e.clientY,
                timer: setTimeout(() => this.wallPressFire(), LONG_PRESS_MS),
            };
        },

        wallPressCancel() {
            if (!this._wallPress) return;
            clearTimeout(this._wallPress.timer);
            this._wallPress = null;
        },

        wallPressMove(e) {
            if (!this._wallPress || e?.pointerId !== this._wallPress.id) return;
            if (pressMoved(this._wallPress, e)) this.wallPressCancel();
        },

        wallPressEnd(e) {
            if (!this._wallPress || e?.pointerId !== this._wallPress.id) return;
            this.wallPressCancel();
        },

        wallPressFire() {
            const press = this._wallPress;
            if (!press) return;
            this.wallPressCancel();
            if (!(this.paginatedVideos || []).some((v) => v.path === press.path)) return;
            if (!this.msEnter?.(press.path)) return;
            this._wallEatClick = true; // 233b-T6 吃掉放開那一下
            window.getSelection?.()?.removeAllRanges?.();
        },
    };
}
