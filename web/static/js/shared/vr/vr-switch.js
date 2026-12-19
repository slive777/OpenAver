// TASK-224b-T6a：換片狀態機（純邏輯；video／feed／計時器／fetch 全注入）

export const SWITCH_TIMEOUT_MS = 20000;

export function canCommit({ phase, video }) {
    return phase === 'loading'
        && video.readyState >= 2
        && video.videoWidth > 0;
}

export function commitFields({ path, url, partData, saved, memoryKey }) {
    const empty = { video_id: null, user_rating: 0, stills: [], justGold: false };
    const has = partData && Array.isArray(partData.parts) && partData.parts.length > 0;
    return {
        curPath: path,
        parts: has ? partData.parts : [{ url }],
        partIndex: has ? (partData.index ?? 0) : 0,
        keys: Array.isArray(partData?.keys) ? partData.keys : [],
        swap: Boolean(saved?.swap),
        projection: saved?.projection ?? null,
        memoryKey: memoryKey ?? '',
        waiting: false,
        hudView: { mode: null, text: '' },
        number: typeof partData?.number === 'string' ? partData.number : '',
        work: partData ? {
            video_id: partData.videoId ?? partData.video_id ?? null,
            user_rating: partData.userRating ?? partData.user_rating ?? 0,
            stills: Array.isArray(partData.stills) ? partData.stills : [],
            justGold: false,
        } : { ...empty },
        zoomed: false,
    };
}

export function createPreflight({ fetch: doFetch }) {
    return {
        start(url, { seq, onResult }) {
            Promise.resolve()
                .then(() => doFetch(url, { headers: { Range: 'bytes=0-0' } }))
                .then((res) => {
                    onResult({ ok: Boolean(res && (res.status === 200 || res.status === 206)), seq });
                })
                .catch(() => { onResult({ ok: false, seq }); });
        },
    };
}

function runCommitSteps(env, fields) {
    env.closeWalls?.();
    env.applyCommit(fields);
    env.gesturesReset();
    env.build();
}

export function createSwitcher(env) {
    const video = env.video;
    const timeoutMs = env.timeoutMs ?? SWITCH_TIMEOUT_MS;
    let phase = 'idle', seq = 0, touched = false, from = null, pauseIntent = false;
    let targetPath = null, freezeGen = 0, timerId = null, restoreTimeSet = false;
    let disposed = false, committing = false;

    const state = () => ({
        phase, seq, touched, from: from ? { ...from } : null, pauseIntent, targetPath,
    });

    function clearTimer() {
        if (timerId != null) { env.clearTimer(timerId); timerId = null; }
    }
    function armTimer() {
        clearTimer();
        const mySeq = seq;
        timerId = env.setTimer(() => {
            timerId = null;
            if (!disposed && mySeq === seq) onTimeout();
        }, timeoutMs);
    }
    // from 空＝還沒動過元素，不改使用者當下的靜音
    function unmuteFrom() {
        if (!from) return;
        video.muted = from.muted;
    }
    function finishUnfreeze() {
        if (!freezeGen) return;
        const g = freezeGen; freezeGen = 0;
        env.feedUnfreeze(g);
    }
    function clearFlow() {
        from = null; touched = false; targetPath = null; restoreTimeSet = false; freezeGen = 0;
    }
    function enterIdleAfterFail(kind) {
        clearTimer(); env.onFail?.(kind); unmuteFrom(); finishUnfreeze(); clearFlow(); phase = 'idle';
    }
    function beginRestoring(kind) {
        clearTimer(); env.onFail?.(kind); phase = 'restoring'; restoreTimeSet = false;
        if (from) video.src = from.url;
        armTimer();
    }
    function onTimeout() {
        if (phase === 'checking') {
            if (!touched) { video.pause(); enterIdleAfterFail('timeout'); }
            else beginRestoring('timeout');
        } else if (phase === 'loading') beginRestoring('timeout');
        else if (phase === 'restoring') enterIdleAfterFail('timeout');
    }
    function enterLoading(path) {
        if (!from) from = env.snapshotFrom();
        touched = true; phase = 'loading';
        if (!freezeGen) freezeGen = env.feedFreeze();
        video.muted = true;
        video.src = env.videoUrl(path);
        if (!pauseIntent) video.play().catch(() => {});
        env.prefetchWork?.(path, seq);
        env.feedReset?.();
    }
    function doCommit() {
        if (committing || phase !== 'loading') return;
        committing = true; clearTimer();
        const path = targetPath, mySeq = seq;
        const pref = env.takePrefetch?.(mySeq) ?? null;
        const fields = commitFields({
            path, url: env.videoUrl(path), partData: pref,
            saved: pref?.saved ?? null, memoryKey: pref?.memoryKey ?? '',
        });
        runCommitSteps(env, fields);
        unmuteFrom();
        // unfreeze 最後補那一格：reset 須在它之前
        env.feedReset?.();
        finishUnfreeze();
        clearFlow();
        phase = 'idle';
        committing = false;
        // prefetch 的 keys 可能尚空；一律補 loadKeys（keyRequest 世代擋晚到舊片）
        env.loadKeys?.(path);
        if (!pref) env.loadWork?.(path);
    }
    function tryCommit() {
        if (phase === 'loading' && !committing && canCommit({ phase, video })) doCommit();
    }
    function tickRestoring() {
        if (!from) { enterIdleAfterFail('error'); return; }
        if (video.readyState >= 1 && !restoreTimeSet) {
            video.currentTime = from.time; restoreTimeSet = true;
        }
        if (video.readyState >= 2 && !video.seeking) {
            clearTimer(); unmuteFrom(); env.feedReset?.(); finishUnfreeze(); video.pause();
            clearFlow(); phase = 'idle';
        }
    }
    function tick() {
        if (disposed) return;
        if (phase === 'loading') tryCommit();
        else if (phase === 'restoring') tickRestoring();
    }
    function onLoadedData() {
        if (disposed) return;
        if (phase === 'loading') tryCommit();
        else if (phase === 'restoring') tickRestoring();
    }
    // idle 且換過片：只暫停＋提示，不踢出（seq===0 放行給 player end）
    function idlePostSwitchFail() {
        if (seq > 0) {
            video.pause();
            env.onFail?.('error');
            return true;
        }
        return false;
    }
    function onLoadedMetadata() {
        if (disposed) return false;
        if (phase !== 'idle') {
            if (phase === 'loading' && video.videoWidth === 0) beginRestoring('error');
            else if (phase === 'restoring') tickRestoring();
            return true;
        }
        if (video.videoWidth === 0) return idlePostSwitchFail();
        return false;
    }
    function onError() {
        if (disposed) return false;
        if (phase === 'checking') return true;
        if (phase !== 'idle') {
            if (phase === 'loading') beginRestoring('error');
            else if (phase === 'restoring') enterIdleAfterFail('error');
            return true;
        }
        return idlePostSwitchFail();
    }
    function onPreflightResult(ok, resultSeq) {
        if (disposed || resultSeq !== seq || phase !== 'checking') return;
        if (ok) { enterLoading(targetPath); return; }
        if (!touched) { video.pause(); enterIdleAfterFail('preflight'); }
        else beginRestoring('preflight');
    }
    function switchTo({ path }) {
        if (disposed || !path) return false;
        if ((phase === 'checking' || phase === 'loading') && path === targetPath) return true;
        const keepFrom = phase === 'loading' || phase === 'restoring' || (phase === 'checking' && touched);
        const keepFreeze = phase === 'loading' || phase === 'restoring' || (touched && freezeGen);
        clearTimer();
        seq += 1;
        targetPath = path;
        pauseIntent = false;
        phase = 'checking';
        if (!keepFrom) { from = null; touched = false; }
        if (!keepFreeze) freezeGen = 0;
        env.gesturesCancel();
        env.inputReset();
        armTimer();
        const mySeq = seq;
        Promise.resolve(env.startPreflight(env.videoUrl(path), mySeq))
            .then((ok) => onPreflightResult(ok, mySeq))
            .catch(() => onPreflightResult(false, mySeq));
        return true;
    }
    function setPauseIntent(v) { pauseIntent = Boolean(v); }
    function dispose() {
        if (disposed) return;
        disposed = true; clearTimer(); phase = 'idle'; clearFlow();
    }
    return { switchTo, tick, onLoadedData, onError, onLoadedMetadata, setPauseIntent, dispose, state };
}
