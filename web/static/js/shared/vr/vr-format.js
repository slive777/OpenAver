// TASK-224a-T1：時間／跳轉量／標題字串格式純函式。

/** @param {number} sec */
export function formatClock(sec) {
    let t = Number.isFinite(sec) && sec > 0 ? Math.floor(sec) : 0;
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const s = t % 60;
    const mm = String(m).padStart(2, '0');
    const ss = String(s).padStart(2, '0');
    return `${h}:${mm}:${ss}`;
}

/** @param {number} sec */
export function formatSigned(sec) {
    let t = Number.isFinite(sec) ? sec : 0;
    let sign = t < 0 ? '-' : '+';
    t = Math.floor(Math.abs(t));
    if (t === 0) sign = '+';
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const s = t % 60;
    if (h >= 1) {
        return `${sign}${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    }
    return `${sign}${m}:${String(s).padStart(2, '0')}`;
}


/** @param {{number?:string,path?:string}|null|undefined} opts */
export function titleOf(opts) {
    if (!opts) return '';
    const num = typeof opts.number === 'string' ? opts.number.trim() : '';
    if (num) return num;
    const path = typeof opts.path === 'string' ? opts.path : '';
    if (!path) return '';
    const parts = path.split(/[/\\]/);
    const base = parts[parts.length - 1] || '';
    const dot = base.lastIndexOf('.');
    if (dot <= 0) return base;
    return base.slice(0, dot);
}
