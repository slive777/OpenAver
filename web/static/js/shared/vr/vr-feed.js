// TASK-224b-T4b：影片貼圖閘門。
// 子類別避開：不用 class field（super 返回後才初始化）；setter 只記待更新；
// super.needsUpdate 只在 _release；覆寫 update() 為空（無 rVFC 時 renderer 每格會呼叫，繞過 poll）。

export const FREEZE_AFTER_SEEKED_MS = 300;
export const FREEZE_MAX_MS = 8000;

export function createFeed({ three, video, diag, setTimer = setTimeout, clearTimer = clearTimeout }) {
    class FeedTexture extends three.VideoTexture {
        constructor(v) {
            super(v);
        }
        set needsUpdate(value) {
            if (value === true) this._onFrame?.();
        }
        update() {
            // renderer 每格呼叫；更新改走 poll／rVFC setter
        }
        _release() {
            super.needsUpdate = true;
        }
    }

    const texture = new FeedTexture(video);
    let pending = false;
    let would = false;
    let kind = null;
    let gen = 0;
    let seekedSeen = false;
    let seekedAtTime = null;
    let lastVideoTime = video.currentTime;
    let uploads = 0;
    let disposed = false;
    let maxTimer = null;
    let afterSeekedTimer = null;

    function enforceFlag() {
        return diag?.freeze !== false;
    }

    function clearTimers() {
        if (maxTimer != null) { clearTimer(maxTimer); maxTimer = null; }
        if (afterSeekedTimer != null) { clearTimer(afterSeekedTimer); afterSeekedTimer = null; }
    }

    function markPending() { pending = true; }

    function release() {
        texture._release();
        pending = false;
        uploads += 1;
    }

    function lift() {
        would = false;
        kind = null;
        seekedSeen = false;
        seekedAtTime = null;
        clearTimers();
    }

    function armMax(g) {
        maxTimer = setTimer(() => {
            if (disposed || g !== gen) return;
            maxTimer = null;
            // 只解除凍結，待更新留到條件成立才放行
            would = false;
            kind = null;
            seekedSeen = false;
            seekedAtTime = null;
            if (afterSeekedTimer != null) { clearTimer(afterSeekedTimer); afterSeekedTimer = null; }
        }, FREEZE_MAX_MS);
    }

    function armAfterSeeked(g) {
        if (afterSeekedTimer != null) { clearTimer(afterSeekedTimer); afterSeekedTimer = null; }
        afterSeekedTimer = setTimer(() => {
            if (disposed || g !== gen) return;
            afterSeekedTimer = null;
            request();
            lift();
        }, FREEZE_AFTER_SEEKED_MS);
    }

    function request() {
        if (disposed) return;
        markPending();
    }

    function onFrame() {
        if (disposed) return;
        markPending();
        // seeked 後第一新格（rVFC）：與 poll 離開 seekedAtTime 先到先解凍
        if (kind === 'seek' && seekedSeen) {
            request();
            lift();
        }
    }

    texture._onFrame = onFrame;

    function poll() {
        if (disposed) return;
        if (video.readyState >= 2 && video.currentTime !== lastVideoTime) {
            lastVideoTime = video.currentTime;
            request();
            // seeked 後 currentTime 離開 seeked 當下值 → 新格訊號（無 rVFC 播放中）
            if (kind === 'seek' && seekedSeen && video.currentTime !== seekedAtTime) {
                request();
                lift();
            }
        }
    }

    function flush() {
        if (disposed) return false;
        const enforce = enforceFlag();
        let frozen = would && enforce;
        if (frozen && kind === 'source' && video.readyState >= 2) request();
        if (frozen && kind === 'source' && video.readyState >= 2) lift();
        frozen = would && enforce;
        if (!pending) return false;
        if (enforce && (frozen || video.readyState < 2 || video.seeking)) return false;
        release();
        return true;
    }

    function freezeSeek() {
        if (disposed || kind === 'switch') return;
        // source 凍結期間保持 source（換段中的 seek 漏斗不降級）
        if (kind === 'source') return;
        gen += 1;
        clearTimers();
        would = true;
        kind = 'seek';
        seekedSeen = false;
        seekedAtTime = null;
        armMax(gen);
    }

    function freezeSource() {
        if (disposed || kind === 'switch') return;
        gen += 1;
        clearTimers();
        would = true;
        kind = 'source';
        seekedSeen = false;
        seekedAtTime = null;
        armMax(gen);
    }

    function onSeeked() {
        if (disposed || kind !== 'seek' || video.seeking) return;
        seekedSeen = true;
        seekedAtTime = video.currentTime;
        armAfterSeeked(gen);
    }

    function freeze() {
        if (disposed) return gen;
        gen += 1;
        clearTimers();
        would = true;
        kind = 'switch';
        seekedSeen = false;
        seekedAtTime = null;
        return gen;
    }

    function unfreeze(g) {
        if (disposed || g !== gen || kind !== 'switch') return false;
        request();
        lift();
        return true;
    }

    function reset() {
        if (disposed) return;
        pending = false;
        lastVideoTime = video.currentTime;
    }

    function dispose() {
        if (disposed) return;
        disposed = true;
        gen += 1;
        clearTimers();
        texture._onFrame = null;
    }

    function state() {
        const enforce = enforceFlag();
        return {
            frozen: would && enforce,
            would,
            kind,
            gen,
            pending,
            uploads,
            enforce,
        };
    }

    return {
        texture, poll, request, flush,
        freezeSeek, freezeSource, onSeeked,
        freeze, unfreeze, reset, state, dispose,
    };
}
