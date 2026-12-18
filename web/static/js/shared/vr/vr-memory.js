export function videoMemoryKey(path, parts = []) {
    if (parts.length) path = new URL(parts[0].url, 'http://localhost').searchParams.get('path') ?? path;
    let hash = 2166136261;
    for (const char of path) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
    return `oa-vr-video-${hash >>> 0}`;
}

export function readMemory(storage, key, fallback = {}) {
    try { return JSON.parse(storage?.getItem(key) || '{}') ?? fallback; } catch { return fallback; }
}

export function writeMemory(storage, key, value) {
    try { storage?.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
}
