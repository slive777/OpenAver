export function sha1Hex(str) {
    const bytes = Array.from(new TextEncoder().encode(str));
    const bits = bytes.length * 8;
    bytes.push(128);
    while (bytes.length % 64 !== 56) bytes.push(0);
    const high = Math.floor(bits / 0x100000000);
    for (let i = 3; i >= 0; i--) bytes.push((high >>> (i * 8)) & 255);
    for (let i = 3; i >= 0; i--) bytes.push((bits >>> (i * 8)) & 255);
    let h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0];
    const rol = (x, n) => (x << n) | (x >>> (32 - n));
    for (let offset = 0; offset < bytes.length; offset += 64) {
        const w = [];
        for (let i = 0; i < 16; i++) w[i] = (bytes[offset + i * 4] << 24) | (bytes[offset + i * 4 + 1] << 16) | (bytes[offset + i * 4 + 2] << 8) | bytes[offset + i * 4 + 3];
        for (let i = 16; i < 80; i++) w[i] = rol(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
        let [a, b, c, d, e] = h;
        for (let i = 0; i < 80; i++) {
            const f = i < 20 ? (b & c) | (~b & d) : i < 40 ? b ^ c ^ d : i < 60 ? (b & c) | (b & d) | (c & d) : b ^ c ^ d;
            const k = i < 20 ? 0x5a827999 : i < 40 ? 0x6ed9eba1 : i < 60 ? 0x8f1bbcdc : 0xca62c1d6;
            const temp = (rol(a, 5) + f + e + k + w[i]) | 0;
            e = d; d = c; c = rol(b, 30); b = a; a = temp;
        }
        h = h.map((v, i) => (v + [a, b, c, d, e][i]) | 0);
    }
    return h.map(v => (v >>> 0).toString(16).padStart(8, '0')).join('');
}
export function normalizeSources(sources) {
    return (Array.isArray(sources) ? sources : []).flatMap(s => {
        const path = typeof s === 'string' ? s : s?.path;
        return typeof path === 'string' && path ? [{ path, readonly: typeof s === 'object' && s.readonly === true }] : [];
    });
}
export function canonicalSnapshot(directories, mappings, mode) {
    const rows = normalizeSources(directories).map(d => [d.path, d.readonly]);
    mappings = Array.isArray(mappings) ? mappings : Object.entries(mappings || {});
    const payload = { mappings: mappings.map(([k, v]) => [k, v]), mode, sources: rows };
    return JSON.stringify(payload);
}
export function computeSourcesHash(directories, mappings, mode) { return sha1Hex(canonicalSnapshot(directories, mappings, mode)); }
export function buildSnapshot(data) {
    const directories = normalizeSources(data?.gallery?.directories);
    const mode = data?.scraper?.external_manager ?? 'off';
    return { directories, mode, sourcesHash: computeSourcesHash(directories, data?.gallery?.path_mappings || {}, mode) };
}
export function buildForgetBody(path, action, snapshot) { return { path, action, expect: { sources_hash: snapshot.sourcesHash, external_manager: snapshot.mode } }; }
export function buildSwitchBody(val, snapshot) { return { external_manager: val, expect: { sources_hash: snapshot.sourcesHash, from_mode: snapshot.mode, readonly_sources: snapshot.directories.filter(d => d.readonly).map(d => d.path) } }; }
export function interpretForgetResponse(result, { path, action }) {
    if (!result?.success) {
        const reason = result?.reason;
        const outcome = reason === 'stale_scope' ? 'stale_scope' : ['generate_in_progress', 'switch_in_progress', 'config_save_in_progress'].includes(reason) ? 'busy' : 'failed';
        const key = outcome === 'busy' ? (reason === 'generate_in_progress' ? reason : 'busy') : outcome;
        return { outcome, forgotten: false, toasts: [{ key: `scanner.forget_toast.${key}`, params: {}, type: 'error' }] };
    }
    const toasts = [{ key: `scanner.forget_toast.${action === 'remove' ? 'done_remove' : 'done_toggle'}`, params: { count: result.deleted_cards || 0 }, type: 'success' }];
    if (result.kept_output) toasts.push({ key: `scanner.forget_toast.kept_${result.kept_output}`, params: { folder: path }, type: 'warning' });
    return { outcome: 'ok', forgotten: result.forgotten === true, toasts };
}
export function applyForgetToList(directories, snapshotStr, { path, action, forgotten, serverDirectories }) {
    const dropLocal = action === 'remove';
    const server = normalizeSources(serverDirectories).find(d => d.path === path);
    const update = d => ({ ...d, readonly: server ? server.readonly : action === 'readonly_on' });
    const local = directories.filter(d => !(dropLocal && d.path === path)).map(d => d.path === path && !dropLocal ? update(d) : { ...d });
    if (snapshotStr === null || !forgotten) return { directories: local, snapshotStr };
    const saved = JSON.parse(snapshotStr).filter(d => !(dropLocal && d.path === path)).map(d => d.path === path && !dropLocal ? update(d) : { ...d });
    return { directories: local, snapshotStr: JSON.stringify(saved) };
}
export function mergeServerDirectories(directories, snapshotStr, serverDirectories) {
    const previous = snapshotStr === null ? [] : JSON.parse(snapshotStr);
    const serverRows = (Array.isArray(serverDirectories) ? serverDirectories : []).flatMap(d => {
        const normalized = normalizeSources([d])[0];
        return normalized ? [{ ...(typeof d === 'object' ? d : {}), ...normalized }] : [];
    });
    const result = directories.map(local => {
        const old = previous.find(d => d.path === local.path);
        const server = serverRows.find(d => d.path === local.path);
        const localChanged = !old || JSON.stringify(local) !== JSON.stringify(old);
        return localChanged ? local : server;
    }).filter(Boolean).map(d => ({ ...d }));
    for (const server of serverRows) if (!directories.some(d => d.path === server.path) && !previous.some(d => d.path === server.path)) result.push({ ...server });
    return { directories: result, snapshotStr: JSON.stringify(serverRows) };
}
