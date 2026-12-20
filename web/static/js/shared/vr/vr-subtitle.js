// Subtitle source controller: list/content fetching, epoch guarding, memory writes.
import { readMemory, writeMemory } from './vr-memory.js';
import { SWITCH_TIMEOUT_MS } from './vr-switch.js';
import {
    SUB_MEMORY_KEY,
    parseVtt,
    indexCues,
    cuesAt,
    normalizeSubMemory,
    chooseSubtitle,
    memoryAfterClick,
    sanitizeScale,
} from './vr-subtitle-cues.js';

export function createSubtitles({ fetch, storage, setTimer, clearTimer, onEpoch, timeoutMs = SWITCH_TIMEOUT_MS }) {
    const doFetch = fetch;
    const startTimer = setTimer;
    const stopTimer = clearTimer;
    const notifyEpoch = onEpoch;

    let epoch = 0;
    let rev = 0;
    let target = null;
    let items = [];
    let selected = null;
    let index = null;
    let scale = 1;
    let lastText = '';
    let disposed = false;
    let mem = normalizeSubMemory(readMemory(storage, SUB_MEMORY_KEY));
    const timers = new Set();

    function clearAllTimers() {
        for (const id of timers) stopTimer(id);
        timers.clear();
    }

    function saveMemory(next) {
        mem = next;
        writeMemory(storage, SUB_MEMORY_KEY, next);
    }

    function bumpEpoch(reason) {
        epoch += 1;
        index = null;
        lastText = '';
        rev += 1;
        if (reason) notifyEpoch?.(reason);
    }

    async function guardedFetch(url, parse) {
        const mine = epoch;
        let timerId = null;
        let settled = false;
        const timeout = new Promise((_, reject) => {
            timerId = startTimer(() => {
                if (timerId !== null) timers.delete(timerId);
                if (!settled) reject(new Error('timeout'));
            }, timeoutMs);
            timers.add(timerId);
        });
        let value;
        try {
            const work = (async () => {
                const response = await doFetch(url);
                if (!response || !response.ok) throw new Error('http');
                return parse(response);
            })();
            value = await Promise.race([work, timeout]);
        } catch {
            return null;
        } finally {
            settled = true;
            if (timerId !== null && timers.has(timerId)) {
                timers.delete(timerId);
                stopTimer(timerId);
            }
        }
        if (mine !== epoch) return null;
        return { value };
    }

    async function loadContent(url) {
        const result = await guardedFetch(url, async (r) => indexCues(parseVtt(await r.text())));
        if (!result) return;
        index = result.value;
    }

    async function loadList(path) {
        const result = await guardedFetch(
            `/api/gallery/subtitles?path=${encodeURIComponent(path)}`,
            async (r) => {
                const data = await r.json();
                const raw = Array.isArray(data?.subtitles) ? data.subtitles : [];
                const valid = raw.filter((x) => x && typeof x.label === 'string' && typeof x.url === 'string');
                return { items: valid, scale: data?.scale };
            },
        );
        if (!result) return;
        items = result.value.items;
        scale = sanitizeScale(result.value.scale);
        selected = chooseSubtitle(items, mem.kind);
        rev += 1;
        if (selected && mem.on) loadContent(selected.url);
    }

    function setTarget(path) {
        if (disposed) return;
        const next = path ?? null;
        if (next === target) return;
        target = next;
        items = [];
        selected = null;
        mem = normalizeSubMemory(readMemory(storage, SUB_MEMORY_KEY));
        bumpEpoch('target');
        if (target !== null) loadList(target);
    }

    function read(t) {
        const enabled = items.length > 0 && mem.on;
        if (!enabled || !index) {
            lastText = '';
            return { enabled, cue: null, scale };
        }
        const active = cuesAt(index, t);
        if (!active.length) {
            lastText = '';
            return { enabled, cue: null, scale };
        }
        const sentences = active.map((c) => c.text);
        lastText = sentences.join('\n');
        return {
            enabled,
            cue: { key: `${epoch}:${active.map((c) => c.i).join(',')}`, sentences },
            scale,
        };
    }

    function select(label) {
        if (disposed) return false;
        const next = items.find((x) => x.label === label);
        if (!next) return false;
        const wasOn = items.length > 0 && mem.on;
        const wasLabel = wasOn ? (selected?.label ?? null) : null;
        saveMemory(memoryAfterClick(mem, { type: 'select', label }));
        selected = next;
        if (!wasOn || wasLabel !== next.label) {
            bumpEpoch('select');
            loadContent(next.url);
        } else {
            rev += 1;
        }
        return true;
    }

    function off() {
        if (disposed || items.length === 0) return;
        const wasOn = mem.on;
        saveMemory(memoryAfterClick(mem, { type: 'off' }));
        if (wasOn) {
            bumpEpoch('select');
        } else {
            rev += 1;
        }
    }

    function toggle() {
        if (disposed || items.length === 0) return;
        const wasOn = mem.on;
        saveMemory(memoryAfterClick(mem, { type: 'toggle' }));
        if (mem.on !== wasOn) {
            bumpEpoch('select');
            if (mem.on && selected) loadContent(selected.url);
        }
    }

    function state() {
        const on = items.length > 0 && mem.on;
        return {
            epoch,
            target,
            count: items.length,
            labels: items.map((x) => x.label),
            on,
            label: on ? (selected?.label ?? null) : null,
            text: lastText,
            scale,
        };
    }

    function revision() {
        return rev;
    }

    function dispose() {
        if (disposed) return;
        disposed = true;
        epoch += 1;
        clearAllTimers();
        target = null;
        items = [];
        selected = null;
        index = null;
        lastText = '';
        rev += 1;
    }

    return { setTarget, read, select, off, toggle, state, revision, dispose };
}
