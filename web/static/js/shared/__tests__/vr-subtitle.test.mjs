import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { createSubtitles } from '../vr/vr-subtitle.js';
import { SUB_MEMORY_KEY } from '../vr/vr-subtitle-cues.js';
import { SWITCH_TIMEOUT_MS } from '../vr/vr-switch.js';

const settle = async () => {
    for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
};

const deferred = () => {
    let resolve, reject;
    const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
    return { promise, resolve, reject };
};

const okJson = (data) => ({ ok: true, json: async () => data });
const okText = (str) => ({ ok: true, text: async () => str });
const vttOf = (text) => `WEBVTT\n\n00:00:00.000 --> 00:00:10.000\n${text}`;

function makeTimers() {
    let nextId = 1;
    const map = new Map();
    return {
        map,
        setTimer: (fn) => { const id = nextId++; map.set(id, fn); return id; },
        clearTimer: (id) => { map.delete(id); },
        fireAll: () => { for (const [id, fn] of [...map]) { map.delete(id); fn(); } },
    };
}

function makeStorage(initial = null) {
    const data = new Map();
    if (initial !== null) data.set(SUB_MEMORY_KEY, initial);
    const writes = [];
    return {
        data,
        writes,
        getItem: (k) => (data.has(k) ? data.get(k) : null),
        setItem: (k, v) => { writes.push({ k, v }); data.set(k, v); },
    };
}

describe('vr-subtitle', () => {
    it('225b-T3-C2 target and selection epoch', async () => {
        const timers = makeTimers();
        const storage = makeStorage();
        const epochs = [];
        const queue = [];
        const sub = createSubtitles({
            fetch: (url) => {
                const d = deferred();
                queue.push({ url, d });
                return d.promise;
            },
            storage,
            setTimer: timers.setTimer,
            clearTimer: timers.clearTimer,
            onEpoch: (r) => epochs.push(r),
            timeoutMs: SWITCH_TIMEOUT_MS,
        });

        const listUrl = (p) => `/api/gallery/subtitles?path=${encodeURIComponent(p)}`;
        const nextReq = (url) => {
            const idx = queue.findIndex((r) => r.url === url);
            assert.notEqual(idx, -1, `missing request for ${url}`);
            return queue.splice(idx, 1)[0];
        };

        // setTarget loads list, same target is no-op
        sub.setTarget('v1.mp4');
        assert.equal(sub.read(1).cue, null);
        const ep1 = sub.state().epoch;
        sub.setTarget('v1.mp4');
        assert.equal(sub.state().epoch, ep1);
        assert.equal(queue.length, 1);

        const list1 = nextReq(listUrl('v1.mp4'));
        list1.d.resolve(okJson({
            success: true,
            scale: 1.2,
            subtitles: [
                { name: 'v1.A.srt', label: 'A', url: '/sub/v1-A', default: true },
                { name: 'v1.B.srt', label: 'B', url: '/sub/v1-B', default: false },
            ],
        }));
        await settle();
        const initA = nextReq('/sub/v1-A');
        initA.d.resolve(okText(vttOf('init-A')));
        await settle();
        assert.deepEqual(sub.read(1).cue.sentences, ['init-A']);
        assert.equal(sub.read(1).scale, 1.2);

        // A -> B race: B resolves first, late A must not overwrite B
        assert.equal(sub.select('A'), true);
        assert.deepEqual(sub.read(1).cue.sentences, ['init-A']);
        assert.equal(sub.select('B'), true);
        assert.equal(sub.read(1).cue, null);
        const reqB = nextReq('/sub/v1-B');
        assert.equal(sub.select('A'), true);
        assert.equal(sub.read(1).cue, null);
        const reqA = nextReq('/sub/v1-A');
        assert.equal(sub.select('B'), true);
        assert.equal(sub.read(1).cue, null);
        const reqB2 = nextReq('/sub/v1-B');
        reqB2.d.resolve(okText(vttOf('from-B')));
        await settle();
        reqA.d.resolve(okText(vttOf('late-A')));
        reqB.d.resolve(okText(vttOf('stale-B')));
        await settle();
        assert.deepEqual(sub.read(1).cue.sentences, ['from-B']);

        // off() -> toggle() invalidates in-flight response
        sub.off();
        assert.equal(sub.read(1).cue, null);
        sub.toggle();
        assert.equal(sub.read(1).cue, null);
        const reopen = nextReq('/sub/v1-B');
        sub.off();
        assert.equal(sub.read(1).cue, null);
        reopen.d.resolve(okText(vttOf('after-off')));
        await settle();
        assert.equal(sub.read(1).cue, null);
        sub.toggle();
        assert.equal(sub.read(1).cue, null);
        nextReq('/sub/v1-B').d.resolve(okText(vttOf('reopened')));
        await settle();
        assert.deepEqual(sub.read(1).cue.sentences, ['reopened']);

        // target switch: late old list must not overwrite new target
        sub.setTarget('old.mp4');
        assert.equal(sub.read(1).cue, null);
        const oldList = nextReq(listUrl('old.mp4'));
        sub.setTarget('new.mp4');
        assert.equal(sub.read(1).cue, null);
        const newList = nextReq(listUrl('new.mp4'));
        newList.d.resolve(okJson({
            success: true,
            subtitles: [{ name: 'new.B.srt', label: 'B', url: '/sub/new-B', default: true }],
        }));
        await settle();
        nextReq('/sub/new-B').d.resolve(okText(vttOf('from-new')));
        await settle();
        oldList.d.resolve(okJson({
            success: true,
            subtitles: [{ name: 'old.B.srt', label: 'B', url: '/sub/old-B', default: true }],
        }));
        await settle();
        assert.equal(queue.length, 0);
        assert.deepEqual(sub.read(1).cue.sentences, ['from-new']);
        assert.equal(sub.state().target, 'new.mp4');

        // failures: 404, bad JSON, network error, timeout -> silent, no retry, timers cleared
        const writesBeforeFail = storage.writes.length;
        for (const [target, fail] of [
            ['f404.mp4', (d) => d.resolve({ ok: false })],
            ['fjson.mp4', (d) => d.resolve({ ok: true, json: async () => { throw new Error('bad'); } })],
            ['fnet.mp4', (d) => d.reject(new Error('net'))],
            ['ftime.mp4', () => timers.fireAll()],
        ]) {
            sub.setTarget(target);
            assert.equal(sub.read(1).cue, null);
            const r = nextReq(listUrl(target));
            fail(r.d);
            await settle();
            assert.equal(sub.state().count, 0);
            assert.equal(sub.read(1).cue, null);
            assert.equal(timers.map.size, 0);
        }
        assert.equal(storage.writes.length, writesBeforeFail);
        assert.ok(epochs.includes('target') && epochs.includes('select'));

        sub.dispose();
        assert.equal(timers.map.size, 0);
    });

    it('225b-T3-C3 memory writes only on click', async () => {
        const timers = makeTimers();
        const initialRaw = JSON.stringify({ on: true, kind: '.zz' });
        const storage = makeStorage(initialRaw);
        const fetchedUrls = [];

        const sub = createSubtitles({
            fetch: async (url) => {
                fetchedUrls.push(url);
                if (url.startsWith('/api/gallery/subtitles?')) {
                    return okJson({
                        success: true,
                        subtitles: [
                            { name: 'a.en.srt', label: '.en', url: '/sub/en', default: false },
                            { name: 'a.zh.srt', label: '.zh', url: '/sub/zh', default: true },
                        ],
                    });
                }
                return okText(vttOf('hello'));
            },
            storage,
            setTimer: timers.setTimer,
            clearTimer: timers.clearTimer,
            onEpoch: () => {},
        });

        assert.equal(storage.writes.length, 0);

        // Missing kind falls back to default without writing memory
        sub.setTarget('v1.mp4');
        await settle();
        assert.equal(sub.state().label, '.zh');
        assert.equal(storage.writes.length, 0);
        assert.equal(storage.getItem(SUB_MEMORY_KEY), initialRaw);

        // toggle changes only on, keeps kind
        sub.toggle();
        assert.equal(storage.writes.length, 1);
        assert.deepEqual(JSON.parse(storage.getItem(SUB_MEMORY_KEY)), { on: false, kind: '.zz' });

        // Memory on:false fetches only list, never content
        fetchedUrls.length = 0;
        sub.setTarget('v2.mp4');
        await settle();
        assert.deepEqual(fetchedUrls, ['/api/gallery/subtitles?path=v2.mp4']);
        assert.equal(storage.writes.length, 1);

        // select writes {on:true, kind:label}, off writes {on:false, kind:label}
        assert.equal(sub.select('.nope'), false);
        assert.equal(storage.writes.length, 1);
        assert.equal(sub.select('.en'), true);
        await settle();
        assert.deepEqual(JSON.parse(storage.getItem(SUB_MEMORY_KEY)), { on: true, kind: '.en' });
        sub.off();
        assert.deepEqual(JSON.parse(storage.getItem(SUB_MEMORY_KEY)), { on: false, kind: '.en' });

        sub.dispose();
        assert.equal(timers.map.size, 0);
    });
});
