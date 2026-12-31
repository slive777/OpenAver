/**
 * state-wall-select.js — 影片牆多選狀態與事件分片（TASK-233b-T4）
 *
 * mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */

import { _videosReady, _filteredVideos } from '@/showcase/state-base.js';
import { canEnterSelect, msRange, planPick } from '@/showcase/wall-logic.js';

export function stateWallSelect() {
    return {
        msActive: false,
        msMarks: {},
        msCount: 0,
        msAllPicked: false,
        _msAnchor: null,
        _msPendingReload: null,

        msCanEnter() {
            return canEnterSelect({
                videosReady: _videosReady,
                heroPending: this._heroCardReconcilePending,
                search: this.search,
                appliedSearch: this._appliedSearch,
                actressWall: this.showFavoriteActresses,
            });
        },

        msEnter(path) {
            if (!this.msActive) {
                if (!this.msCanEnter()) return false;
                this.msActive = true;
                this._teardownPillEditors?.();
                this.sortOpen = false;
                this.modeOpen = false;
                const ui = globalThis.Alpine?.store?.('ui');
                if (ui) ui.toolbarOpen = false;
            }
            if (path && !this.wallJobLocked?.()) {
                this._msSetMany([path]);
                this._msAnchor = path;
            }
            return true;
        },

        _msSetMany(paths, on = true) {
            if (this.wallJobLocked?.()) return; // 233b-T7 長跑中勾選不變
            let delta = 0;
            for (const p of paths) {
                if (on) {
                    if (!this.msMarks[p]) {
                        this.msMarks[p] = true;
                        delta++;
                    }
                } else if (this.msMarks[p]) {
                    delete this.msMarks[p];
                    delta--;
                }
            }
            if (delta !== 0) {
                this.msCount += delta;
                this._msSyncPicked();
                this.wallTagsRecount?.(); // 233b-T9 勾選變了重算標籤計數
            }
        },

        msToggleClick(path, shiftKey) {
            if (this.wallJobLocked?.()) return; // 233b-T7 長跑中點卡不動連選起點
            if (shiftKey && this._msAnchor) {
                const pagePaths = (this.paginatedVideos || []).map((v) => v.path);
                const range = msRange(pagePaths, this._msAnchor, path);
                if (range !== null) {
                    this._msSetMany(range);
                    return;
                }
            }
            const next = !this.msMarks[path];
            this._msSetMany([path], next);
            this._msAnchor = path;
            if (this.msCount === 0) this.msExit();
        },

        msSelectPage() {
            if (!this.msEnter()) return;
            this._msSetMany((this.paginatedVideos || []).map((v) => v.path));
        },

        msSelectAll() {
            this._msSetMany(_filteredVideos.map((v) => v.path));
        },

        msShowSelectAll() {
            const page = this.paginatedVideos || [];
            return (
                this.msActive &&
                this.msCount < this.filteredCount &&
                page.length > 0 &&
                page.every((v) => this.msMarks[v.path])
            );
        },

        msExit() {
            if (this.wallJobLocked?.()) return; // 233b-T7 長跑中不能離開多選
            for (const k of Object.keys(this.msMarks)) delete this.msMarks[k];
            this.msCount = 0;
            this.msAllPicked = false;
            this._msAnchor = null;
            this.msActive = false;
            this.wallJobReset?.();
            this.wallTagsClose?.();
            this._msApplyDeferred();
        },

        _msSyncPicked() {
            this.msAllPicked = this.msCount > 0 && planPick(this.wallSelectedWorks()).mode === 'remove';
        },

        wallSelectedWorks() {
            return _filteredVideos.filter((v) => this.msMarks[v.path]);
        },

        _msApplyDeferred() {
            const pending = this._msPendingReload;
            this._msPendingReload = null;
            if (pending) this._reloadWallKeepLightbox?.(null, pending.opts);
            else this._hsRefresh?.();
            if (this._wallSetStale?.()) this.applyFilterAndSort?.();
        },

        wallSelectClickCapture(e) {
            if (!this.msActive) return;
            const card = e?.target?.closest?.('[data-wall-path]');
            if (!card && !e?.target?.closest?.('.hero-card')) return;
            e.preventDefault();
            e.stopPropagation();
            if (card) {
                this.msToggleClick(card.getAttribute('data-wall-path'), e.shiftKey === true);
            }
        },

        wallSelectMouseDown(e) {
            if (this.msActive && e?.shiftKey && e?.button === 0 && e?.target?.closest?.('[data-wall-path]')) {
                e.preventDefault();
            }
        },

        wallSelectKeydown(e) {
            if (this.msActive && e?.key === 'Escape' && !e?.isComposing) {
                e.preventDefault();
                if (this.wallJob?.phase === 'confirm') this.wallJobCancel?.();
                else if (!this.wallJob) {
                    if (this.wallTags) this.wallTagsClose?.();
                    else this.msExit();
                }
                return true;
            }
            return false;
        },
    };
}
