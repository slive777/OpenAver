// TASK-224b-T7：PICK-U1／PICK-U2 星鈕條件、POST、飛行中歸屬、justGold 集合
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pickButton, createPicker } from '../vr/vr-pick.js';

function makeFetch(handlers) {
    const calls = [];
    const fetch = (url, opts) => {
        const body = opts?.body ? JSON.parse(opts.body) : {};
        const entry = {
            url,
            method: opts?.method,
            body,
            headers: opts?.headers,
        };
        calls.push(entry);
        return new Promise((resolve, reject) => {
            entry.resolve = resolve;
            entry.reject = reject;
            if (typeof handlers === 'function') handlers(entry);
        });
    };
    return { fetch, calls };
}

function okResp(overrides = {}) {
    return {
        ok: true,
        json: async () => ({
            success: true,
            results: [{ ok: true }],
            ...overrides,
        }),
    };
}

function harness(init = {}) {
    let work = {
        video_id: 7,
        user_rating: 0,
        stills: [],
        justGold: false,
        ...init.work,
    };
    let path = init.path ?? '/a.mp4';
    const justGoldPaths = init.justGoldPaths ?? new Set();
    const picks = [];
    const fails = [];
    const { fetch, calls } = makeFetch(init.onFetch);
    const picker = createPicker({
        fetch,
        getWork: () => work,
        getPath: () => path,
        patchWork: (f) => { work = { ...work, ...f }; },
        onPick: (p) => picks.push(p),
        onFail: () => fails.push(1),
        justGoldPaths,
    });
    return {
        picker,
        get work() { return work; },
        set work(v) { work = v; },
        get path() { return path; },
        set path(v) { path = v; },
        justGoldPaths,
        picks,
        fails,
        calls,
        resolveOk() { calls.at(-1).resolve(okResp()); },
        resolveFail(shape) {
            const last = calls.at(-1);
            if (shape === 'throw') last.reject(new Error('net'));
            else if (shape === 'http') last.resolve({ ok: false, json: async () => ({}) });
            else if (shape === 'success') last.resolve({
                ok: true,
                json: async () => ({ success: false, results: [{ ok: true }] }),
            });
            else if (shape === 'result') last.resolve({
                ok: true,
                json: async () => ({ success: true, results: [{ ok: false }] }),
            });
        },
    };
}

test('PICK-U1 pickButton truth table and POST gold/none', async () => {
    assert.deepEqual(pickButton({ video_id: null, user_rating: 0, justGold: false }), { visible: false, filled: false });
    assert.deepEqual(pickButton({ video_id: 1, user_rating: 0, justGold: false }), { visible: true, filled: false });
    assert.deepEqual(pickButton({ video_id: 1, user_rating: 2, justGold: false }), { visible: false, filled: false });
    assert.deepEqual(pickButton({ video_id: 1, user_rating: 3, justGold: true }), { visible: true, filled: true });
    assert.deepEqual(pickButton({ video_id: 1, user_rating: 0, justGold: true }), { visible: true, filled: true });

    const h = harness();
    const p1 = h.picker.click();
    assert.equal(h.calls.length, 1);
    assert.equal(h.calls[0].url, '/api/user-rating');
    assert.equal(h.calls[0].method, 'POST');
    assert.deepEqual(h.calls[0].body, { file_path: '/a.mp4', tier: 'gold' });
    assert.equal(h.work.user_rating, 3);
    assert.equal(h.work.justGold, true);
    h.resolveOk();
    await p1;
    assert.deepEqual(h.picks, [{ path: '/a.mp4', value: 3 }]);
    assert.equal(h.fails.length, 0);
    assert.ok(h.justGoldPaths.has('/a.mp4'));

    const p2 = h.picker.click();
    assert.equal(h.calls.length, 2);
    assert.deepEqual(h.calls[1].body, { file_path: '/a.mp4', tier: 'none' });
    assert.equal(h.work.user_rating, 0);
    assert.equal(h.work.justGold, false);
    h.resolveOk();
    await p2;
    assert.deepEqual(h.picks[1], { path: '/a.mp4', value: 0 });
    assert.equal(h.justGoldPaths.has('/a.mp4'), false);

    // 在飛時再點忽略
    const gated = harness();
    const g1 = gated.picker.click();
    assert.equal(gated.calls.length, 1);
    gated.picker.click();
    assert.equal(gated.calls.length, 1);
    gated.resolveOk();
    await g1;

    // video_id null 忽略
    const nullId = harness({ work: { video_id: null, user_rating: 0, justGold: false } });
    await nullId.picker.click();
    assert.equal(nullId.calls.length, 0);
    assert.equal(nullId.picks.length, 0);
});

test('PICK-U2 failure rollback, switch ownership, exit-safe, A-B-A justGold', async () => {
    for (const shape of ['throw', 'http', 'success', 'result']) {
        const h = harness();
        const before = { ...h.work };
        const p = h.picker.click();
        assert.equal(h.work.justGold, true);
        h.resolveFail(shape);
        await p;
        assert.equal(h.work.user_rating, before.user_rating);
        assert.equal(h.work.justGold, before.justGold);
        assert.equal(h.picks.length, 0);
        assert.equal(h.fails.length, 1);
        assert.equal(h.justGoldPaths.size, 0);
    }

    // 飛行中換片：成功仍 onPick；失敗不碰新片
    {
        const h = harness();
        const p = h.picker.click();
        h.path = '/b.mp4';
        h.work = { video_id: 99, user_rating: 0, stills: [], justGold: false };
        h.resolveOk();
        await p;
        assert.deepEqual(h.picks, [{ path: '/a.mp4', value: 3 }]);
        assert.equal(h.work.video_id, 99);
        assert.equal(h.work.justGold, false);
        assert.ok(h.justGoldPaths.has('/a.mp4'));
    }
    {
        const h = harness();
        const p = h.picker.click();
        h.path = '/b.mp4';
        h.work = { video_id: 99, user_rating: 1, stills: [], justGold: false };
        h.resolveFail('success');
        await p;
        assert.equal(h.picks.length, 0);
        assert.equal(h.fails.length, 1);
        assert.equal(h.work.user_rating, 1);
        assert.equal(h.work.justGold, false);
        assert.equal(h.justGoldPaths.size, 0);
    }

    // 退出後失敗不丟例外（同片仍在；回滾可發生，但不得 throw）
    {
        const h = harness();
        const p = h.picker.click();
        h.resolveFail('throw');
        await assert.doesNotReject(p);
        assert.equal(h.picks.length, 0);
    }

    // A→B→A：集合讓剛點成金的 A 回來仍實心
    {
        const justGoldPaths = new Set();
        const h = harness({ justGoldPaths, path: '/a.mp4' });
        const p = h.picker.click();
        h.resolveOk();
        await p;
        assert.ok(justGoldPaths.has('/a.mp4'));

        h.path = '/b.mp4';
        h.work = { video_id: 2, user_rating: 0, stills: [], justGold: justGoldPaths.has('/b.mp4') };
        assert.equal(h.work.justGold, false);

        h.path = '/a.mp4';
        h.work = { video_id: 7, user_rating: 3, stills: [], justGold: justGoldPaths.has('/a.mp4') };
        assert.equal(h.work.justGold, true);
        assert.deepEqual(pickButton(h.work), { visible: true, filled: true });

        // 取消失敗：集合仍含 A、回滾後 justGold 仍 true
        const cancel = h.picker.click();
        assert.equal(h.work.justGold, false);
        h.resolveFail('success');
        await cancel;
        assert.ok(justGoldPaths.has('/a.mp4'));
        assert.equal(h.work.justGold, true);
        assert.equal(h.work.user_rating, 3);
        assert.deepEqual(pickButton(h.work), { visible: true, filled: true });
    }
});
