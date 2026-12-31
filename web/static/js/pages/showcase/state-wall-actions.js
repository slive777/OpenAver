/**
 * state-wall-actions.js — 影片牆精選寫入核心、單片入口、復原（TASK-233b-T3）
 *
 * mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */

import { versionsOf } from '@/showcase/work-versions.js';
import { pickTierName } from '@/shared/pick-tier.js';
import { planPick, groupByPrev, splitPickResults } from '@/showcase/wall-logic.js';

const PICK_BATCH_SIZE = 500;
const PICK_UNDO_TOAST_MS = 6000;

export function stateWallActions() {
    return {
        async _wallPickSend(groups, { shouldStop, onProgress } = {}) {
            const lockedPaths = [];
            const prepared = [];
            for (const group of groups || []) {
                const items = [];
                for (const item of group.items || []) {
                    const vers = versionsOf(item.work);
                    if (vers.some((v) => this._pickInFlight[v.path])) continue;
                    for (const v of vers) {
                        this._pickInFlight[v.path] = true;
                        lockedPaths.push(v.path);
                    }
                    items.push(item);
                }
                if (items.length > 0) prepared.push({ value: group.value, items });
            }

            const ok = [];
            let failed = 0;
            try {
                for (const group of prepared) {
                    const tier = pickTierName(group.value) ?? 'none';
                    for (let i = 0; i < group.items.length; i += PICK_BATCH_SIZE) {
                        if (shouldStop?.()) return { ok, failed };
                        const batch = group.items.slice(i, i + PICK_BATCH_SIZE);
                        const paths = batch.map((it) => it.path);
                        let data = null;
                        try {
                            const resp = await fetch('/api/user-rating', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ paths, tier }),
                            });
                            if (resp.ok) {
                                data = await resp.json();
                            }
                        } catch {
                            data = null;
                        }
                        const res = splitPickResults(batch, data);
                        ok.push(...res.ok);
                        failed += res.failed;
                        if (data?.success) {
                            this.applyPickToWall?.(data.affected_paths, group.value);
                        }
                        onProgress?.(batch.length);
                    }
                }
            } finally {
                for (const p of lockedPaths) {
                    delete this._pickInFlight[p];
                }
            }
            return { ok, failed };
        },

        async wallPickRun(works, opts) {
            const { mode, value, items } = planPick(works);
            const { ok, failed } = await this._wallPickSend([{ value, items }], opts);
            return { mode, ok, failed };
        },

        async wallPickRestore(ok, opts) {
            return this._wallPickSend(groupByPrev(ok), opts);
        },

        async wallPickSingle(video) {
            const res = await this.wallPickRun([video]);
            this._wallPickRefilter();
            if (res.ok.length > 0) {
                const msgKey = res.mode === 'add' ? 'showcase.wall.pick_added' : 'showcase.wall.pick_removed';
                this.showToast(window.t(msgKey), 'success', PICK_UNDO_TOAST_MS, {
                    label: window.t('showcase.wall.undo'),
                    onClick: () => this.wallPickUndoSingle(res.ok),
                });
            } else if (res.failed > 0) {
                this.showToast(window.t('showcase.pick.save_failed'), 'error');
            }
        },

        async wallPickUndoSingle(ok) {
            const res = await this.wallPickRestore(ok);
            this._wallPickRefilter();
            if (res.ok.length > 0) {
                this.showToast(window.t('showcase.wall.undone'), 'success');
            } else if (res.failed > 0) {
                this.showToast(window.t('showcase.pick.save_failed'), 'error');
            }
        },

        _wallPickRefilter() {
            if (!this.lightboxOpen && !this._pickHasInFlight?.() && this._pickFilterStale?.()) {
                this.applyFilterAndSort?.();
            }
        },
    };
}
