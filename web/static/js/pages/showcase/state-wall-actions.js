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
const PICK_BATCH_TOAST_MS = 8000;

function showPickBatchToast(ctx, res, { mode, stopped = false, undo = false, remaining = [] }) {
    const okCount = res?.ok?.length || 0;
    const failCount = res?.failed || 0;
    if (okCount === 0 && failCount === 0) return;

    if (undo && okCount > 0 && failCount === 0 && !stopped) {
        ctx.showToast(window.t('showcase.wall.undone'), 'success');
        return;
    }

    const head = stopped ? window.t('showcase.wall.job_stopped') : '';
    const parts = [];
    if (okCount > 0) {
        const okKey = undo
            ? 'showcase.wall.undone_count'
            : (mode === 'add' ? 'showcase.wall.pick_added_count' : 'showcase.wall.pick_removed_count');
        parts.push(window.t(okKey, { count: okCount }));
    }
    if (failCount > 0) {
        parts.push(window.t('showcase.wall.pick_failed_count', { count: failCount }));
    }

    const msg = [head, parts.join(window.t('showcase.wall.job_summary_sep'))].filter(Boolean).join('\n');
    const type = (failCount > 0 && okCount === 0)
        ? 'error'
        : ((failCount > 0 || stopped) ? 'warning' : 'success');
    const undoList = undo
        ? ((stopped || failCount > 0) && remaining.length > 0 ? remaining : [])
        : (okCount > 0 ? res.ok : []);
    const action = undoList.length > 0
        ? {
            label: window.t('showcase.wall.undo'),
            onClick: () => ctx.wallPickBatchUndo(undoList),
        }
        : undefined;

    if (action) {
        ctx.showToast(msg, type, PICK_BATCH_TOAST_MS, action);
    } else {
        ctx.showToast(msg, type, PICK_BATCH_TOAST_MS);
    }
}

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

        wallPickBatch() {
            const works = this.wallSelectedWorks?.() || [];
            const { mode, items } = planPick(works);
            const labelKey = mode === 'add' ? 'showcase.wall.pick' : 'showcase.pick.remove_aria';
            let res = { mode, ok: [], failed: 0 };
            return this.wallJobStart({
                labelKey,
                total: items.length,
                run: async ({ shouldStop, tick }) => {
                    res = await this.wallPickRun(works, { shouldStop, onProgress: tick });
                },
                finish: ({ stopped }) => {
                    showPickBatchToast(this, res, { mode: res.mode, stopped });
                },
            });
        },

        wallPickBatchUndo(ok) {
            const list = Array.isArray(ok) ? ok : [];
            if (list.length === 0) return false;
            const remainingFrom = (res) => {
                const donePaths = new Set((res?.ok || []).map((it) => it.path));
                return list.filter((it) => !donePaths.has(it.path));
            };
            if (this.msActive) {
                let res = { ok: [], failed: 0 };
                return this.wallJobStart({
                    labelKey: 'showcase.wall.undo',
                    total: list.length,
                    run: async ({ shouldStop, tick }) => {
                        res = await this.wallPickRestore(list, { shouldStop, onProgress: tick });
                    },
                    finish: ({ stopped }) => {
                        showPickBatchToast(this, res, {
                            stopped,
                            undo: true,
                            remaining: remainingFrom(res),
                        });
                    },
                });
            }
            return (async () => {
                const run = () => this.wallPickRestore(list);
                const res = await (this.wallQuietRun ? this.wallQuietRun(run) : run());
                showPickBatchToast(this, res, {
                    stopped: false,
                    undo: true,
                    remaining: remainingFrom(res),
                });
                if (!this.lightboxOpen && !this._pickHasInFlight?.() && this._wallSetStale?.()) this.applyFilterAndSort?.();
                return res;
            })();
        },

        _wallPickRefilter() {
            if (!this.lightboxOpen && !this._pickHasInFlight?.() && this._pickFilterStale?.()) {
                this.applyFilterAndSort?.();
            }
        },
    };
}
