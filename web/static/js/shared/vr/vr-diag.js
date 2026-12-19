// VR owner diagnostic flags from ?vrdiag= / localStorage (no window/three).
const KEY = 'oa-vr-diag';
const TOKENS = {
    'no-init': 'preUpload',
    'no-freeze': 'freeze',
    'hud-on': 'hudOverTray',
    'old-tray': 'oldTray',
    'aa-off': 'aa',
};
const BADGE = { aa: 'AA0', preUpload: 'NI', freeze: 'NF', hudOverTray: 'HU', oldTray: 'OT' };
const BADGE_ORDER = ['aa', 'preUpload', 'freeze', 'hudOverTray', 'oldTray'];
const DEFAULT = { preUpload: true, freeze: true, hudOverTray: false, oldTray: false, aa: false };

function tokensOf(raw) {
    if (!raw || typeof raw !== 'string') return [];
    return raw.split(/[,\s]+/).map((t) => t.trim()).filter(Boolean);
}

function applyTokens(tokens) {
    const diag = { ...DEFAULT };
    for (const token of tokens) {
        const key = TOKENS[token];
        if (!key) continue;
        diag[key] = key === 'preUpload' || key === 'freeze' || key === 'aa' ? false : true;
    }
    return diag;
}

function knownTokens(tokens) {
    return tokens.filter((t) => TOKENS[t]);
}

function normalize(tokens) {
    const known = knownTokens(tokens);
    const order = ['aa-off', 'no-init', 'no-freeze', 'hud-on', 'old-tray'];
    const set = new Set(known);
    return order.filter((t) => set.has(t));
}

export function parseDiag(search, stored) {
    let raw = null;
    try {
        const q = typeof search === 'string' ? search : '';
        const m = /(?:^|[?&])vrdiag=([^&]*)/.exec(q);
        if (m) raw = decodeURIComponent(m[1].replace(/\+/g, ' '));
        else if (stored != null && stored !== '') raw = String(stored);
    } catch { /* ignore */ }
    return applyTokens(tokensOf(raw));
}

export function captureDiag(search, storage) {
    try {
        const q = typeof search === 'string' ? search : '';
        const m = /(?:^|[?&])vrdiag=([^&]*)/.exec(q);
        if (!m || !storage) return;
        const raw = decodeURIComponent(m[1].replace(/\+/g, ' '));
        if (raw === 'reset' || tokensOf(raw).includes('reset')) {
            storage.removeItem(KEY);
            return;
        }
        const norm = normalize(tokensOf(raw));
        if (!norm.length) return;
        storage.setItem(KEY, norm.join(','));
    } catch { /* storage unavailable */ }
}

export function diagBadge(diag) {
    if (!diag) return '';
    const parts = [];
    for (const key of BADGE_ORDER) {
        const def = DEFAULT[key];
        if (diag[key] !== def) parts.push(BADGE[key]);
    }
    return parts.length ? `D:${parts.join(',')}` : '';
}
