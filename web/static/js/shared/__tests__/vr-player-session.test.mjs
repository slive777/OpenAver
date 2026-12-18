import test from 'node:test';
import assert from 'node:assert/strict';
import { playInVr, recenterPose } from '../vr/vr-player.js';
import { snapToKey } from '../vr/vr-seek.js';

function fixture() {
    const calls = [];
    const videos = [];
    const listeners = {};
    const session = {
        visibilityState: 'visible',
        addEventListener(type, fn) { listeners[type] = fn; },
        end() { calls.push('session.end'); return Promise.resolve(); },
        emit(type) { listeners[type]?.(); },
    };
    const document = {
        body: { appendChild(video) { videos.push(video); } },
        createElement(type) {
            if (type === 'canvas') return { getContext: () => ({ fillText() {} }) };
            const events = {};
            return {
                style: {}, readyState: 2, currentTime: 0, videoWidth: 320, videoHeight: 180,
                setAttribute() {}, removeAttribute(name) { calls.push(`remove:${name}`); },
                play() { calls.push('play'); return Promise.resolve(); },
                pause() { calls.push('pause'); }, load() { calls.push('load'); },
                remove() { calls.push('remove'); videos.splice(videos.indexOf(this), 1); },
                addEventListener(type, fn) { events[type] = fn; },
                emit(type) { events[type]?.(); },
            };
        },
    };
    let animationLoop, videoTexture;
    const renderer = { xr: { setReferenceSpaceType() {}, setSession: async () => {} }, setAnimationLoop(fn) { animationLoop = fn; if (!fn) calls.push('loop:null'); }, dispose() { calls.push('dispose'); }, forceContextLoss() { calls.push('forceContextLoss'); }, render() {} };
    class Obj { constructor() { this.layers = { set() {} }; this.position = {}; this.rotation = {}; this.attributes = { uv: { count: 0 }, position: { count: 0 } }; } add() {} remove() {} dispose() {} scale() {} translate() {} computeBoundingSphere() {} }
    let stage;
    const three = { WebGLRenderer: class { constructor() { return renderer; } }, Scene: Obj, PerspectiveCamera: Obj, Group: class extends Obj { constructor() { super(); stage = this; } }, VideoTexture: class extends Obj { constructor() { super(); this.updates = 0; videoTexture = this; } set needsUpdate(value) { if (value) this.updates++; } }, SphereGeometry: Obj, PlaneGeometry: Obj, MeshBasicMaterial: Obj, Mesh: class extends Obj { constructor(geometry, material) { super(); this.geometry = geometry; this.material = material; } }, CanvasTexture: Obj };
    const toasts = [], exits = [];
    const deps = { document, navigator: { xr: { requestSession() { calls.push('requestSession'); return Promise.resolve(session); } } }, fetch: async url => ({ ok: true, json: async () => url.includes('/parts') ? { parts: [{ url: '/api/gallery/video?path=%2Fa' }, { url: '/api/gallery/video?path=%2Fb' }], index: 0 } : { keys: [] } }), localStorage: { getItem() { return null; }, setItem() {} }, t: key => key, loadThree: async () => three, toast: (...args) => toasts.push(args), webPlay() {} };
    return { calls, videos, session, deps, toasts, exits, renderer, getStage: () => stage, tick: now => animationLoop(now), getTexture: () => videoTexture };
}
const settle = () => new Promise(resolve => setTimeout(resolve, 0));

test('T7a-teardown-reenter', async () => {
    const f = fixture();
    let finishSession;
    f.session.end = () => { f.calls.push('session.end'); return new Promise(resolve => { finishSession = resolve; }); };
    const handle = playInVr({ path: '/a', onExit: x => f.exits.push(x) }, f.deps);
    assert.deepEqual(f.calls.slice(0, 2), ['play', 'requestSession']);
    await settle();
    assert.equal(f.getStage().rotation.order, 'YXZ');
    handle.exit();
    assert.deepEqual(f.exits, [{ reason: 'user' }]);
    assert.ok(f.calls.includes('session.end'));
    assert.ok(!f.calls.includes('dispose'));
    assert.ok(!f.calls.includes('forceContextLoss'));
    finishSession();
    await settle();
    for (const call of ['remove:src', 'load', 'remove', 'loop:null', 'dispose', 'forceContextLoss']) assert.ok(f.calls.includes(call), call);
    assert.equal(f.videos.length, 0);
    playInVr({ path: '/a' }, f.deps);
    assert.equal(f.videos.length, 1);
    f.videos[0].emit('error');
});

test('PM1-zero-video-width-exits-with-fallback', async () => {
    const f = fixture();
    const handle = playInVr({ path: '/a', onExit: x => f.exits.push(x) }, f.deps);
    try {
        await settle();
        f.videos[0].videoWidth = 0;
        f.videos[0].emit('loadedmetadata');
        assert.deepEqual(f.exits, [{ reason: 'error' }]);
        assert.equal(f.toasts[0][3].label, 'showcase.vr.web_fallback');
    } finally { handle.exit(); }
});

test('PM1-frame-ticks-do-not-reupload-video', async () => {
    const f = fixture();
    const handle = playInVr({ path: '/a' }, f.deps);
    try {
        await settle();
        f.videos[0].paused = true;
        // build() 的 request 改在第一個 tick 的 flush 才放行
        f.tick(0);
        const before = f.getTexture().updates;
        f.tick(0); f.tick(16); f.tick(32);
        assert.equal(f.getTexture().updates, before);
        assert.equal(handle.state().phase, 'playing');
        f.videos[0].currentTime = 0.5;
        f.tick(48); f.tick(64);
        assert.equal(f.getTexture().updates, before + 1);
        handle.setSwap(true);
        f.tick(80);
        assert.equal(f.getTexture().updates, before + 2);
    } finally { handle.exit(); }
});

test('T7a-video-error-exit', async () => {
    for (const entering of [true, false]) {
        const f = fixture();
        if (!entering) f.session.end = () => { f.calls.push('session.end'); return Promise.reject(new Error('end failed')); };
        playInVr({ path: '/a', onExit: x => f.exits.push(x) }, f.deps);
        assert.equal(f.videos.length, 1);
        if (!entering) await settle();
        f.videos[0].emit('error');
        await settle();
        assert.deepEqual(f.exits, [{ reason: 'error' }]);
        assert.equal(f.toasts[0][3].label, 'showcase.vr.web_fallback');
        assert.ok(f.calls.includes('session.end'));
        if (!entering) assert.ok(f.calls.includes('dispose') && f.calls.includes('forceContextLoss'));
    }
});

test('T7a-visibility-pause', async () => {
    const f = fixture();
    playInVr({ path: '/a' }, f.deps);
    assert.equal(f.videos.length, 1);
    await settle();
    const plays = f.calls.filter(x => x === 'play').length;
    f.session.visibilityState = 'hidden'; f.session.emit('visibilitychange');
    assert.ok(f.calls.includes('pause'));
    f.session.visibilityState = 'visible'; f.session.emit('visibilitychange');
    assert.equal(f.calls.filter(x => x === 'play').length, plays);
    f.videos[0].emit('error');
});

test('T7a-parts-advance', async () => {
    const f = fixture(); let summons = 0;
    const writes = [];
    f.deps.localStorage.setItem = key => writes.push(key);
    const handle = playInVr({ path: '/a', onSummon: () => summons++ }, f.deps);
    assert.equal(f.videos.length, 1);
    handle.setSwap(true);
    assert.ok(!writes.includes(''));
    await settle();
    handle.setSwap(true);
    f.videos[0].emit('ended');
    assert.ok(f.videos[0].src.includes(encodeURIComponent('/b')));
    assert.equal(handle.state().swap, true);
    assert.equal(f.calls.filter(x => x === 'play').length, 2);
    f.videos[0].emit('ended');
    assert.equal(summons, 1);
    assert.ok(!f.calls.includes('session.end'));
    handle.exit();
});

test('BR1-segment-keyframes-follow-current-part', async () => {
    const f = fixture(), requests = [], pending = new Map();
    f.deps.fetch = async url => {
        const parsed = new URL(url, 'http://localhost');
        if (parsed.pathname.endsWith('/parts')) return { ok: true, json: async () => ({ parts: [{ url: '/api/gallery/video?path=%2Fa' }, { url: '/api/gallery/video?path=%2Fb' }], index: 0 }) };
        const path = parsed.searchParams.get('path');
        requests.push(path);
        return new Promise(resolve => pending.set(path, keys => resolve({ ok: true, json: async () => ({ keys }) })));
    };
    const handle = playInVr({ path: '/a' }, f.deps);
    try {
        await settle();
        assert.ok(requests.includes('/a'));
        pending.get('/a')([1, 3]);
        await settle();
        assert.deepEqual(handle.state().keys, [1, 3]);
        f.videos[0].emit('ended');
        assert.deepEqual(handle.state().keys, []);
        assert.ok(requests.includes('/b'));
        pending.get('/b')([2, 4]);
        await settle();
        assert.deepEqual(handle.state().keys, [2, 4]);
        assert.equal(snapToKey([0, 9.5, 10], 9.5, 0, 10), 9.5);
    } finally { handle.exit(); }
    const second = fixture();
    second.deps.fetch = f.deps.fetch;
    const nextHandle = playInVr({ path: '/a' }, second.deps);
    try {
        await settle();
        second.videos[0].emit('ended');
        assert.deepEqual(nextHandle.state().keys, []);
        pending.get('/a')([1, 3]);
        await settle();
        assert.deepEqual(nextHandle.state().keys, []);
        pending.get('/b')([2, 4]);
        await settle();
        assert.deepEqual(nextHandle.state().keys, [2, 4]);
    } finally { nextHandle.exit(); }
});

test('BR1-recenter-follows-head-position-and-orientation', async () => {
    const quaternion = (pitch, yaw) => ({
        x: Math.sin(pitch / 2) * Math.cos(yaw / 2),
        y: Math.cos(pitch / 2) * Math.sin(yaw / 2),
        z: -Math.sin(pitch / 2) * Math.sin(yaw / 2),
        w: Math.cos(pitch / 2) * Math.cos(yaw / 2),
    });
    const position = { x: 1.25, y: 0.7, z: -2 };
    for (const [pitch, yaw, expectedTilt] of [[0.1, 1.1, 0], [0.8, -0.6, 0.8]]) {
        const pose = recenterPose(position, quaternion(pitch, yaw));
        assert.deepEqual(pose.position, position);
        assert.ok(Math.abs(pose.yaw - yaw) < 1e-10);
        assert.ok(Math.abs(pose.tilt - expectedTilt) < 1e-10);
    }
    const three = await import('../../../vendor/three/three.module.js');
    const head = new three.Quaternion().setFromEuler(new three.Euler(0.6, 0.8, 0, 'YXZ'));
    const pose = recenterPose(position, head);
    const stage = new three.Group();
    stage.rotation.order = 'YXZ';
    stage.rotation.set(pose.tilt, pose.yaw, 0);
    const forward = new three.Vector3(0, 0, -1);
    const angle = forward.clone().applyEuler(stage.rotation).angleTo(forward.clone().applyQuaternion(head));
    assert.ok(angle < 0.5 * Math.PI / 180, `angle ${angle} rad`);
});
