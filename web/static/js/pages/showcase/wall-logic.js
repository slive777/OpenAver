/**
 * wall-logic.js — 影片牆右鍵選單純函式（TASK-233b-T2）
 *
 * 無 window／document／import。
 */

export function contextMenuVerdict({ shiftKey, ctrlKey, button, pointerType, inEditable, onSelection, blocked, inChrome }) {
    if (shiftKey && (button === 2 || ctrlKey)) return 'native';
    if (inEditable || blocked || inChrome) return 'native';
    if (onSelection) return 'native';
    if (pointerType === 'touch') return 'touch';
    return 'menu';
}

export function contextMenuSource({ button, ctrlKey }) {
    if (button === 2) return 'mouse';
    if (button === 0 && ctrlKey) return 'ctrlclick';
    return 'keyboard';
}

export function wallMenuItems(kind, video, { allPicked = false } = {}) {
    const multi = { id: 'multi', icon: 'bi-check2-square', labelKey: 'showcase.wall.multi_select' };
    const selectAll = { id: 'selectAll', icon: 'bi-check2-all', labelKey: 'showcase.wall.select_all' };
    if (kind === 'blank') return [multi, selectAll];
    if (kind === 'group') {
        return [
            {
                id: 'batchPick',
                icon: allPicked ? 'bi-star-fill' : 'bi-star',
                labelKey: allPicked ? 'showcase.pick.remove_aria' : 'showcase.wall.pick',
            },
            { id: 'batchTags', icon: 'bi-tags', labelKey: 'showcase.wall.tag' },
            { id: 'batchSamples', icon: 'bi-cloud-download', labelKey: 'showcase.samples.fetch_btn' },
            selectAll,
        ];
    }
    if (kind === 'blankMulti') return [selectAll];
    if (kind !== 'card') return [];
    const items = [];
    if (video) {
        const picked = Number(video.user_rating) > 0;
        items.push({
            id: 'pick',
            icon: picked ? 'bi-star-fill' : 'bi-star',
            labelKey: picked ? 'showcase.pick.remove_aria' : 'showcase.pick.add_aria',
        });
        if (video.number && (video.sample_images || []).length === 0) {
            items.push({
                id: 'samples',
                icon: 'bi-cloud-download',
                labelKey: 'showcase.samples.fetch_btn',
            });
        }
    }
    items.push({ id: 'rescrape', icon: 'bi-gear', labelKey: 'showcase.rescrape.entry_tooltip' });
    items.push(multi);
    return items;
}

function clamp(val, min, max) {
    if (max < min) return min;
    return Math.min(Math.max(val, min), max);
}

export function placeWallMenu({ x, y, width, height, viewportWidth, viewportHeight, margin = 8 }) {
    const rawLeft = x + width > viewportWidth - margin ? x - width : x;
    const rawTop = y + height > viewportHeight - margin ? y - height : y;
    const left = clamp(rawLeft, margin, viewportWidth - margin - width);
    const top = clamp(rawTop, margin, viewportHeight - margin - height);
    return { left, top };
}

export function hitsSelection(x, y, rects) {
    if (!rects || !rects.length) return false;
    for (const r of rects) {
        if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
            return true;
        }
    }
    return false;
}

export function planPick(works) {
    const list = (works || []).map((work) => ({
        work,
        path: work.path,
        prev: Number(work.user_rating) || 0,
    }));
    const unpicked = list.filter((it) => it.prev === 0);
    if (unpicked.length > 0) {
        return { mode: 'add', value: 3, items: unpicked };
    }
    return { mode: 'remove', value: 0, items: list };
}

export function groupByPrev(items) {
    const groups = new Map();
    for (const it of items || []) {
        const key = it.prev;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(it);
    }
    return [...groups].map(([value, list]) => ({ value, items: list }));
}

export function splitPickResults(items, data) {
    if (data?.success !== true) {
        return { ok: [], failed: items.length };
    }
    const ok = items.filter((_, i) => data.results?.[i]?.ok === true);
    return { ok, failed: items.length - ok.length };
}

export function canEnterSelect({ videosReady, heroPending, search, appliedSearch, actressWall }) {
    return !!videosReady && !heroPending && !actressWall && search === appliedSearch;
}

export function msRange(pagePaths, anchor, target) {
    const from = pagePaths.indexOf(anchor);
    const to = pagePaths.indexOf(target);
    if (from < 0 || to < 0) return null;
    const start = Math.min(from, to);
    const end = Math.max(from, to);
    return pagePaths.slice(start, end + 1);
}

export function classifySampleFetch({ status, data, hasStills }) {
    if (status === 503 && data?.reason === 'closing') return { kind: 'closing', streak: 'keep' };
    if (!data) return { kind: 'failed', streak: 'keep' };
    const downloaded = Number(data.extrafanart_written) > 0;
    if (data.error === 'multi_video_folder') return { kind: 'multi', streak: 'keep' };
    if (data.lookup === 'unreachable' && !downloaded) return { kind: 'unreachable', streak: 'inc' };
    if (downloaded || hasStills) return { kind: 'ok', streak: 'reset' };
    if (data.lookup === 'empty' || data.reason === 'not_found') return { kind: 'not_found', streak: 'reset' };
    if (data.success === true && data.reason === 'error') return { kind: 'failed', streak: 'reset' };
    return { kind: 'failed', streak: 'keep' };
}

export function canStartPress({ pointerType, isPrimary, msActive, onWork, onExcluded }) {
    return pointerType === 'touch' && isPrimary !== false && !msActive && !!onWork && !onExcluded;
}

export function pressMoved(start, point, slop = 10) {
    return Math.hypot(point.clientX - start.x, point.clientY - start.y) > slop;
}

const STILLS_TALLY_ORDER = ['ok', 'not_found', 'unreachable', 'multi', 'failed'];

export function stillsTargets(works, got = {}) {
    return (works || []).filter((w) => (
        w &&
        w.number &&
        (w.sample_images || []).length === 0 &&
        !got[w.path]
    ));
}

export function stillsSummary(tally, end) {
    let headKey = null;
    if (end === 'halt') headKey = 'showcase.wall.stills_halted';
    else if (end === 'closing') headKey = 'showcase.wall.job_closing';
    else if (end === 'stopped') headKey = 'showcase.wall.job_stopped';

    const parts = [];
    for (const name of STILLS_TALLY_ORDER) {
        const count = Number(tally?.[name]) || 0;
        if (count > 0) parts.push([`showcase.wall.stills_${name}`, count]);
    }

    let type = 'info';
    if (end === 'halt' || end === 'closing' || (tally?.unreachable || 0) > 0 || (tally?.failed || 0) > 0) {
        type = 'warning';
    } else if ((tally?.ok || 0) > 0) {
        type = 'success';
    }

    return { headKey, parts, type };
}

export function tagUniverse(works, isHidden) {
    const counts = new Map();
    for (const work of works || []) {
        const seen = new Set();
        for (const tag of work?.user_tags || []) {
            if (!tag || seen.has(tag)) continue;
            seen.add(tag);
            if (isHidden?.(tag)) continue;
            counts.set(tag, (counts.get(tag) || 0) + 1);
        }
    }
    return [...counts.entries()]
        .sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]))
        .map(([tag]) => tag);
}

export function tagChips(order, works) {
    const list = works || [];
    const total = list.length;
    return (order || []).map((tag) => {
        let have = 0;
        for (const work of list) {
            if ((work?.user_tags || []).includes(tag)) have += 1;
        }
        const state = have === 0 ? 'none' : (have === total ? 'all' : 'some');
        return { tag, have, state };
    });
}

export function planTag(works, tag) {
    const list = works || [];
    const without = list.filter((w) => !(w?.user_tags || []).includes(tag));
    return without.length ? { mode: 'add', items: without } : { mode: 'remove', items: works };
}
