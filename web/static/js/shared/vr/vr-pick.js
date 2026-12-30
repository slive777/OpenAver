// 托盤星鈕條件與 POST（純邏輯；fetch 注入）

export function pickButton(work) {
    const visible = work.video_id != null && (work.user_rating === 0 || work.justGold === true);
    return { visible, filled: work.justGold === true };
}

export function createPicker({
    fetch: doFetch,
    getWork,
    getPath,
    patchWork,
    onPick,
    onFail,
    justGoldPaths,
}) {
    let inflight = false;

    async function click() {
        if (inflight) return;
        const before = { ...getWork() };
        if (before.video_id == null) return;
        if (!pickButton(before).visible) return;

        inflight = true;
        const path = getPath();
        const videoId = before.video_id;
        const tier = before.justGold ? 'none' : 'gold';
        const value = tier === 'gold' ? 3 : 0;
        const nextJustGold = !before.justGold;
        patchWork({ user_rating: value, justGold: nextJustGold });

        try {
            let ok = false;
            let data = {};
            try {
                const resp = await doFetch('/api/user-rating', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ file_path: path, tier }),
                });
                try { data = await resp.json(); } catch { /* non-json */ }
                ok = resp.ok && data.success === true && data.results?.[0]?.ok === true;
            } catch { ok = false; }

            if (ok) {
                if (justGoldPaths) {
                    if (nextJustGold) justGoldPaths.add(path);
                    else justGoldPaths.delete(path);
                }
                onPick?.(Array.isArray(data.affected_paths)
                    ? { path, value, affected_paths: data.affected_paths }
                    : { path, value });
            } else {
                if (getPath() === path && getWork().video_id === videoId) {
                    patchWork(before);
                }
                onFail?.();
            }
        } finally {
            inflight = false;
        }
    }

    return { click };
}
