import test from 'node:test';
import assert from 'node:assert/strict';
import { playInVr } from '../vr/vr-player.js';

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
                style: {}, readyState: 2, videoWidth: 320, videoHeight: 180,
                setAttribute() {}, removeAttribute(name) { calls.push(`remove:${name}`); },
                play() { calls.push('play'); return Promise.resolve(); },
                pause() { calls.push('pause'); }, load() { calls.push('load'); },
                remove() { calls.push('remove'); videos.splice(videos.indexOf(this), 1); },
                addEventListener(type, fn) { events[type] = fn; },
                emit(type) { events[type]?.(); },
            };
        },
    };
    const renderer = { xr: { setReferenceSpaceType() {}, setSession: async () => {} }, setAnimationLoop(fn) { if (!fn) calls.push('loop:null'); }, dispose() { calls.push('dispose'); }, render() {} };
    class Obj { constructor() { this.layers = { set() {} }; this.position = {}; this.rotation = {}; this.attributes = { uv: { count: 0 }, position: { count: 0 } }; } add() {} remove() {} dispose() {} scale() {} translate() {} computeBoundingSphere() {} }
    const three = { WebGLRenderer: class { constructor() { return renderer; } }, Scene: Obj, PerspectiveCamera: Obj, Group: Obj, VideoTexture: Obj, SphereGeometry: Obj, PlaneGeometry: Obj, MeshBasicMaterial: Obj, Mesh: class extends Obj { constructor(geometry, material) { super(); this.geometry = geometry; this.material = material; } }, CanvasTexture: Obj };
    const toasts = [], exits = [];
    const deps = { document, navigator: { xr: { requestSession() { calls.push('requestSession'); return Promise.resolve(session); } } }, fetch: async url => ({ ok: true, json: async () => url.includes('/parts') ? { parts: [{ url: '/api/gallery/video?path=%2Fa' }, { url: '/api/gallery/video?path=%2Fb' }], index: 0 } : { keys: [] } }), localStorage: { getItem() { return null; }, setItem() {} }, t: key => key, loadThree: async () => three, toast: (...args) => toasts.push(args), webPlay() {} };
    return { calls, videos, session, deps, toasts, exits, renderer };
}
const settle = () => new Promise(resolve => setTimeout(resolve, 0));

test('T7a-teardown-reenter', async () => {
    const f = fixture();
    const handle = playInVr({ path: '/a', onExit: x => f.exits.push(x) }, f.deps);
    assert.deepEqual(f.calls.slice(0, 2), ['play', 'requestSession']);
    await settle();
    handle.exit();
    await settle();
    for (const call of ['remove:src', 'load', 'remove', 'loop:null', 'dispose']) assert.ok(f.calls.includes(call), call);
    assert.equal(f.videos.length, 0);
    playInVr({ path: '/a' }, f.deps);
    assert.equal(f.videos.length, 1);
    f.videos[0].emit('error');
});

test('T7a-video-error-exit', async () => {
    for (const entering of [true, false]) {
        const f = fixture();
        playInVr({ path: '/a', onExit: x => f.exits.push(x) }, f.deps);
        assert.equal(f.videos.length, 1);
        if (!entering) await settle();
        f.videos[0].emit('error');
        await settle();
        assert.deepEqual(f.exits, [{ reason: 'error' }]);
        assert.equal(f.toasts[0][3].label, 'showcase.vr.web_fallback');
        assert.ok(f.calls.includes('session.end'));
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
