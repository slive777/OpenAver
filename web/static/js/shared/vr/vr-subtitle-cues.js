// Pure subtitle parsing, cue lookup, selection, and memory rules.
export const SUB_MEMORY_KEY = 'oa-vr-sub';

const TIME_RE = /^(\d+):(\d{2}):(\d{2})\.(\d{3}) --> (\d+):(\d{2}):(\d{2})\.(\d{3})$/;
const unescapeVtt = (s) => s.replace(/&(lt|amp);/g, (_, n) => (n === 'lt' ? '<' : '&'));

function toSeconds(h, m, s, ms) {
    return Number(h) * 3600 + Number(m) * 60 + Number(s) + Number(ms) / 1000;
}

export function parseVtt(text) {
    if (typeof text !== 'string' || !text) return [];
    const blocks = text.replace(/\r/g, '').split(/\n{2,}/);
    const parsed = [];
    for (const block of blocks) {
        const lines = block.split('\n');
        const match = TIME_RE.exec(lines[0]);
        if (!match) continue;
        const start = toSeconds(match[1], match[2], match[3], match[4]);
        const end = toSeconds(match[5], match[6], match[7], match[8]);
        const body = lines.slice(1).join('\n');
        if (!body || end <= start) continue;
        parsed.push({ i: 0, start, end, text: unescapeVtt(body) });
    }
    parsed.sort((a, b) => a.start - b.start);
    return parsed.map((cue, i) => ({ ...cue, i }));
}

export function indexCues(cues) {
    const list = Array.isArray(cues) ? cues : [];
    const prefixMaxEnd = new Array(list.length);
    let maxEnd = -Infinity;
    for (let j = 0; j < list.length; j += 1) {
        if (list[j].end > maxEnd) maxEnd = list[j].end;
        prefixMaxEnd[j] = maxEnd;
    }
    return { cues: list, prefixMaxEnd };
}

export function cuesAt(index, t) {
    if (!index || !Array.isArray(index.cues) || index.cues.length === 0) return [];
    const { cues, prefixMaxEnd } = index;
    let lo = 0;
    let hi = cues.length - 1;
    let last = -1;
    while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (cues[mid].start <= t) {
            last = mid;
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    const hits = [];
    for (let j = last; j >= 0 && prefixMaxEnd[j] > t; j -= 1) {
        if (cues[j].start <= t && t < cues[j].end) hits.push(cues[j]);
    }
    hits.reverse();
    return hits;
}

export function normalizeSubMemory(raw) {
    const obj = raw && typeof raw === 'object' ? raw : {};
    return {
        on: typeof obj.on === 'boolean' ? obj.on : true,
        kind: typeof obj.kind === 'string' ? obj.kind : null,
    };
}

export function chooseSubtitle(items, kind) {
    if (!Array.isArray(items) || items.length === 0) return null;
    if (typeof kind === 'string') {
        const exact = items.find((item) => item?.label === kind);
        if (exact) return exact;
    }
    const fallback = items.find((item) => item?.default === true);
    return fallback ?? items[0];
}

export function memoryAfterClick(mem, action) {
    if (action?.type === 'toggle') return { on: !mem.on, kind: mem.kind };
    if (action?.type === 'off') return { on: false, kind: mem.kind };
    if (action?.type === 'select') return { on: true, kind: action.label };
    return { on: mem.on, kind: mem.kind };
}

export function sanitizeScale(x) {
    return typeof x === 'number' && Number.isFinite(x) && x >= 0.5 && x <= 2 ? x : 1;
}
