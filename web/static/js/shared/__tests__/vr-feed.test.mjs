// TASK-224b-T4b：影片貼圖閘門 — 假 three／假 video／假計時器。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    createFeed, FREEZE_AFTER_SEEKED_MS, FREEZE_MAX_MS,
} from '../vr/vr-feed.js';

function fakeThree() {
    class VideoTexture {
        constructor(video) {
            this.image = video;
            this.versionBumps = 0;
            this.updates = 0;
        }
        set needsUpdate(value) {
            if (value === true) {
                this.versionBumps += 1;
                this.updates += 1;
            }
        }
    }
    return { VideoTexture };
}

function fakeVideo({ rVFC = false } = {}) {
    const v = {
        readyState: 4,
        seeking: false,
        currentTime: 0,
        HAVE_CURRENT_DATA: 2,
    };
    if (rVFC) {
        v._rVFC = [];
        v.requestVideoFrameCallback = (fn) => {
            v._rVFC.push(fn);
            return v._rVFC.length;
        };
        v.cancelVideoFrameCallback = () => {};
    }
    return v;
}

function fakeTimers() {
    let now = 0;
    let seq = 0;
    const list = [];
    return {
        now: () => now,
        setTimer(fn, ms) {
            const id = ++seq;
            list.push({ id, fn, at: now + ms, cleared: false });
            return id;
        },
        clearTimer(id) {
            const t = list.find((x) => x.id === id);
            if (t) t.cleared = true;
        },
        advance(ms) {
            now += ms;
            const due = list.filter((t) => !t.cleared && t.at <= now).sort((a, b) => a.at - b.at);
            for (const t of due) {
                if (t.cleared) continue;
                t.cleared = true;
                t.fn();
            }
        },
        pending() { return list.filter((t) => !t.cleared); },
    };
}

function harness({ rVFC = false, diag = { freeze: true } } = {}) {
    const three = fakeThree();
    const video = fakeVideo({ rVFC });
    const timers = fakeTimers();
    const feed = createFeed({
        three, video, diag,
        setTimer: timers.setTimer,
        clearTimer: timers.clearTimer,
    });
    return { feed, video, timers, three };
}

test('T4b-U2a：同格 request 後 freezeSeek → flush 0 上傳', () => {
    const { feed, video } = harness();
    feed.request();
    assert.equal(feed.state().pending, true);
    // 模擬 rVFC／setter 也標了待更新
    feed.texture.needsUpdate = true;
    const bumpsBeforeSetter = feed.texture.versionBumps;
    assert.equal(bumpsBeforeSetter, 0, 'setter 不得直接 bump');
    feed.freezeSeek();
    // F1：凍結窗內即使 seeking=false、readyState=4、有待更新也不放行
    video.seeking = false;
    video.readyState = 4;
    assert.equal(feed.flush(), false, '凍結窗內不放行');
    video.seeking = true;
    assert.equal(feed.flush(), false);
    assert.equal(feed.state().uploads, 0);
    assert.equal(feed.texture.versionBumps, 0);
    assert.equal(feed.state().would, true);
    assert.equal(feed.state().kind, 'seek');
});

test('T4b-U2b：freezeSource 不等 seeked；seek 於 seeked 後新格或 300ms 解凍', () => {
    // 自動接段：readyState 0→4，從未 onSeeked
    const a = harness();
    a.feed.freezeSource();
    a.video.readyState = 0;
    assert.equal(a.feed.flush(), false);
    assert.equal(a.feed.state().uploads, 0);
    // F3：source 期間 freezeSeek 保持 source
    const genSrc = a.feed.state().gen;
    a.feed.freezeSeek();
    assert.equal(a.feed.state().kind, 'source', 'source 期間 freezeSeek 不換 kind');
    assert.equal(a.feed.state().gen, genSrc, 'source 期間 freezeSeek 不 gen++');
    a.video.readyState = 4;
    assert.equal(a.feed.flush(), true, 'source 第一格 readyState>=2 即放行');
    assert.equal(a.feed.state().uploads, 1);
    assert.equal(a.feed.state().would, false);

    // seek：seeked 後第一新格（setter）解凍
    const b = harness();
    b.feed.freezeSeek();
    b.video.seeking = true;
    b.feed.texture.needsUpdate = true; // 3b：等 seeked 前 setter 不解凍
    assert.equal(b.feed.state().would, true);
    assert.equal(b.feed.flush(), false);
    b.video.seeking = false;
    b.feed.onSeeked();
    assert.equal(b.feed.state().would, true, 'seeked 後仍等新格');
    b.feed.texture.needsUpdate = true; // row 3
    assert.equal(b.feed.state().would, false);
    assert.equal(b.feed.flush(), true);
    assert.equal(b.feed.state().uploads, 1);

    // seek：無 rVFC → 300ms 退路
    const c = harness();
    c.feed.freezeSeek();
    c.video.seeking = false;
    c.feed.onSeeked();
    c.timers.advance(FREEZE_AFTER_SEEKED_MS - 1);
    assert.equal(c.feed.state().would, true);
    c.timers.advance(1);
    assert.equal(c.feed.state().would, false);
    assert.equal(c.feed.flush(), true);
    assert.equal(c.feed.state().uploads, 1);

    // F7：無 rVFC、播放中 seek → onSeeked 後 currentTime 前進＋poll 即解凍（不靠 300ms）
    const p = harness({ rVFC: false });
    p.video.currentTime = 10;
    p.feed.reset();
    p.feed.freezeSeek();
    p.video.currentTime = 20; // seek 目標寫入
    p.video.seeking = true;
    p.feed.poll(); // seeked 前：只記待更新，不解凍
    assert.equal(p.feed.state().would, true, 'seeked 前 poll 不得解凍');
    assert.equal(p.feed.flush(), false);
    p.video.seeking = false;
    p.feed.onSeeked(); // 記下 seekedAtTime=20
    assert.equal(p.feed.state().would, true);
    p.feed.poll(); // currentTime 仍 20 → 不解凍
    assert.equal(p.feed.state().would, true);
    p.video.currentTime = 20.04; // 播放前進
    p.feed.poll();
    assert.equal(p.feed.state().would, false, 'poll 見新格即解凍');
    assert.equal(p.timers.pending().length, 0, '解凍後 300ms 計時器已清');
    assert.equal(p.feed.flush(), true);
    assert.equal(p.feed.state().uploads, 1);
});

test('T4b-U2c：暫停中 seek 上傳 1 次；FREEZE_MAX 保留待更新到可放行', () => {
    const { feed, video, timers } = harness();
    // 暫停中快轉：seeked 後 setter 放行 1
    feed.freezeSeek();
    video.seeking = false;
    feed.onSeeked();
    feed.texture.needsUpdate = true;
    assert.equal(feed.flush(), true);
    assert.equal(feed.state().uploads, 1);

    // 到期時仍 seeking：只解凍不放行；seeking 結束後下一次 flush 放行
    feed.request();
    feed.freezeSeek();
    video.seeking = true;
    timers.advance(FREEZE_MAX_MS);
    assert.equal(feed.state().would, false);
    assert.equal(feed.flush(), false, 'seeking 中不放行');
    assert.equal(feed.state().uploads, 1);
    assert.equal(feed.state().pending, true);
    video.seeking = false;
    assert.equal(feed.flush(), true);
    assert.equal(feed.state().uploads, 2);
});

test('T4b-G：舊世代計時器／seeked 失效；dispose 後無動作；300ms 退路與二次 seek', () => {
    const { feed, video, timers } = harness();
    feed.freezeSeek();
    const gen1 = feed.state().gen;
    video.seeking = false;
    feed.onSeeked(); // arms 300ms for gen1
    feed.freezeSeek(); // gen2，清舊計時器
    const gen2 = feed.state().gen;
    assert.ok(gen2 > gen1);
    timers.advance(FREEZE_AFTER_SEEKED_MS + 10);
    assert.equal(feed.state().would, true, '舊 300ms 不得解凍新世代');
    assert.equal(feed.state().kind, 'seek');

    // 舊 onSeeked：第二次 seek 後 seeking 仍 true 時呼叫無效
    video.seeking = true;
    feed.onSeeked();
    assert.equal(feed.state().would, true);
    video.seeking = false;
    feed.onSeeked();
    timers.advance(FREEZE_AFTER_SEEKED_MS);
    assert.equal(feed.state().would, false);

    // seek 到原時間（無 rVFC、無新格）→ 300ms 退路
    const d = harness();
    d.video.currentTime = 5;
    d.feed.reset();
    d.feed.freezeSeek();
    // currentTime 不變、無 setter
    d.video.seeking = false;
    d.feed.onSeeked();
    d.timers.advance(FREEZE_AFTER_SEEKED_MS);
    assert.equal(d.feed.state().would, false);
    assert.equal(d.feed.flush(), true, '300ms 退路 request+lift 後可放行');

    // dispose 後無動作
    const e = harness();
    e.feed.request();
    e.feed.dispose();
    e.feed.freezeSeek();
    e.feed.request();
    e.feed.texture.needsUpdate = true;
    e.timers.advance(FREEZE_MAX_MS);
    assert.equal(e.feed.flush(), false);
    assert.equal(e.feed.state().uploads, 0);
});

test('T4b-S：freeze/unfreeze 世代；switch 無逾時；期間 freezeSeek 忽略；無 rVFC 只靠 poll', () => {
    const { feed, video, timers } = harness();
    const g = feed.freeze();
    assert.equal(feed.state().kind, 'switch');
    assert.equal(feed.state().would, true);
    feed.freezeSeek();
    assert.equal(feed.state().kind, 'switch', 'switch 期間 freezeSeek 忽略');
    feed.freezeSource();
    assert.equal(feed.state().kind, 'switch');
    feed.onSeeked();
    timers.advance(FREEZE_MAX_MS + FREEZE_AFTER_SEEKED_MS);
    assert.equal(feed.state().would, true, 'switch 無逾時');
    assert.equal(feed.unfreeze(g - 1), false);
    assert.equal(feed.state().would, true);
    assert.equal(feed.unfreeze(g), true);
    assert.equal(feed.state().would, false);
    assert.equal(feed.flush(), true);

    // 邊界 5：無 rVFC — 凍結靠 onSeeked+300ms；更新只靠 poll；不卡死、不每格自動請求
    const n = harness({ rVFC: false });
    n.video.currentTime = 1;
    n.feed.poll();
    assert.equal(n.feed.state().pending, true);
    assert.equal(n.feed.flush(), true);
    const uploadsAfterPoll = n.feed.state().uploads;
    n.feed.poll(); // currentTime 未變
    n.feed.poll();
    assert.equal(n.feed.flush(), false, 'currentTime 不變不每格請求');
    assert.equal(n.feed.state().uploads, uploadsAfterPoll);

    n.feed.freezeSeek();
    n.video.seeking = false;
    n.feed.onSeeked();
    n.timers.advance(FREEZE_AFTER_SEEKED_MS);
    assert.equal(n.feed.state().would, false, '無 rVFC 不卡死');
    // 300ms 退路會 request；下一次 flush 放行
    assert.equal(n.feed.flush(), true);
});
