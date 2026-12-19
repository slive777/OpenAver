// TASK-224b-T6a：parts／keys 世代戳載入（純邏輯；fetch 注入）

function emptyWork() {
    return { video_id: null, user_rating: 0, stills: [], justGold: false };
}

function toWork(partData) {
    if (!partData) return emptyWork();
    return {
        video_id: partData.videoId ?? partData.video_id ?? null,
        user_rating: partData.userRating ?? partData.user_rating ?? 0,
        stills: Array.isArray(partData.stills) ? partData.stills : [],
        justGold: false,
    };
}

function keysOf(keysRaw) {
    return Array.isArray(keysRaw?.keys) ? keysRaw.keys : (Array.isArray(keysRaw) ? keysRaw : []);
}

export function createWorkLoader({ getParts, getKeys, apply }) {
    let workSeq = 0;
    const pref = new Map();

    function bump() {
        workSeq += 1;
        pref.clear();
        return workSeq;
    }

    function seq() {
        return workSeq;
    }

    // parts 與 keys 各自就緒就套用（世代不符丟棄）；失敗吞掉、不拋未捕捉 rejection
    async function load(path, { seq: expectSeq } = {}) {
        const s = expectSeq ?? bump();
        let partsRaw = null;
        let keys = [];
        await Promise.all([
            getParts(path).then((raw) => {
                partsRaw = raw;
                if (s !== workSeq) return;
                apply?.({
                    path,
                    seq: s,
                    parts: raw,
                    keys: null,
                    work: toWork(raw),
                    number: typeof raw?.number === 'string' ? raw.number : '',
                    kind: 'parts',
                });
            }).catch(() => {}),
            getKeys(path).then((raw) => {
                keys = keysOf(raw);
                if (s !== workSeq) return;
                apply?.({
                    path,
                    seq: s,
                    parts: null,
                    keys,
                    work: null,
                    number: '',
                    kind: 'keys',
                });
            }).catch(() => { keys = []; }),
        ]);
        if (s !== workSeq) return null;
        return {
            path,
            seq: s,
            parts: partsRaw,
            keys,
            work: toWork(partsRaw),
            number: typeof partsRaw?.number === 'string' ? partsRaw.number : '',
        };
    }

    async function prefetch(path, tag) {
        // parts 先寫入 pref，commit 可提早 take；keys 隨後補上同一物件
        let partsRaw;
        try {
            partsRaw = await getParts(path);
        } catch {
            return null;
        }
        const entry = {
            path,
            parts: partsRaw?.parts ?? partsRaw,
            index: partsRaw?.index ?? 0,
            number: typeof partsRaw?.number === 'string' ? partsRaw.number : '',
            videoId: partsRaw?.videoId ?? partsRaw?.video_id ?? null,
            userRating: partsRaw?.userRating ?? partsRaw?.user_rating ?? 0,
            stills: Array.isArray(partsRaw?.stills) ? partsRaw.stills : [],
            keys: [],
        };
        pref.set(tag, entry);
        try {
            const keysRaw = await getKeys(path);
            if (pref.get(tag) === entry) entry.keys = keysOf(keysRaw);
        } catch {
            if (pref.get(tag) === entry) entry.keys = [];
        }
        return entry;
    }

    function take(tag) {
        if (!pref.has(tag)) return null;
        const v = pref.get(tag);
        pref.delete(tag);
        return v;
    }

    return { bump, seq, load, prefetch, take };
}
