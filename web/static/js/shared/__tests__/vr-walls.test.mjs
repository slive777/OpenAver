// T9b-W3：開關牆乾淨（真 three＋假 loadImage／makeCanvas）。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as three from '../../../vendor/three/three.module.js';
import { createUploadQueue } from '../vr/vr-upload.js';
import { createWallLoader } from '../vr/vr-wall-load.js';
import { createWalls } from '../vr/vr-walls.js';
import { containScale } from '../vr/vr-wall-layout.js';

const makeCanvas = () => {
    const ctx = {
        fillStyle: '#000', strokeStyle: '#000', font: '', textAlign: 'left', textBaseline: 'alphabetic',
        lineWidth: 1, lineJoin: 'miter',
        setTransform() {}, clearRect() {}, fillText() {},
        measureText: (s) => ({ width: String(s).length * 10 }),
        fill() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {},
        arc() {}, stroke() {},
    };
    return { width: 0, height: 0, getContext: () => ctx };
};

function pendingImage(w = 400, h = 300) {
    let resolve;
    const promise = new Promise((res) => { resolve = res; });
    let closed = 0;
    const image = { naturalWidth: w, naturalHeight: h, close() { closed += 1; } };
    return { promise, resolve: () => resolve(image), get closed() { return closed; } };
}

/** url 決定假圖尺寸：cover 800×500；still 偶數 562×800、奇數 840×472。 */
function sizeForUrl(url) {
    if (typeof url === 'string' && url.includes('still')) {
        const n = Number((/(\d+)/.exec(url) || [])[1] || 0);
        return n % 2 === 0 ? [562, 800] : [840, 472];
    }
    return [800, 500];
}

function coverAspectOf(root) {
    const out = [];
    root.traverse((o) => {
        if (o.isMesh && o.renderOrder === 8.1 && o.visible && o.geometry?.parameters) {
            const { width: w, height: h } = o.geometry.parameters;
            out.push((w * o.scale.x) / (h * o.scale.y));
        }
    });
    return out;
}

/** Deduped geometry / material / map sets on a root. */
function collectOwned(root) {
    const geos = new Set(), mats = new Set(), maps = new Set();
    root.traverse((obj) => {
        if (obj.geometry) geos.add(obj.geometry);
        for (const m of (obj.material ? [].concat(obj.material) : [])) {
            mats.add(m);
            if (m.map) maps.add(m.map);
        }
    });
    return { geos, mats, maps };
}

function watchDispose(objs) {
    const disposed = new Set();
    for (const o of objs) o.addEventListener('dispose', () => disposed.add(o));
    return disposed;
}

function assertAllDisposed(owned, disposed, label) {
    assert.equal(disposed.geos.size, owned.geos.size, `${label} geos`);
    assert.equal(disposed.mats.size, owned.mats.size, `${label} mats`);
    assert.equal(disposed.maps.size, owned.maps.size, `${label} maps`);
    assert.ok(owned.maps.size > 0, `${label} had textures`);
}

function wallRootOf(targets) {
    let root = targets[0].mesh;
    while (root.parent && root.parent.type !== 'Scene') root = root.parent;
    return root;
}

const ANCHOR = { head: { x: 0.1, y: 1.4, z: -0.3 }, yaw: 0.2, pitch: -0.1 };
const STAR = { bronze: '#b87333', silver: '#c0c0c0', gold: '#ffcb63' };
const similar = (n) => Array.from({ length: n }, (_, i) => ({
    videoId: i + 1, path: `/p${i}`, number: `N-${i}`, title: `T${i}`,
    coverUrl: `cover://${i}`, coverFullUrl: `full://${i}`, actresses: ['A'],
    userRating: (i % 3) + 1, isVr: true, focal: { auto_focal: '', crop_mode: '' },
}));
const tick = async () => { await Promise.resolve(); await Promise.resolve(); };

test('T9b-W3 open/close releases resources and drops stale loads', async () => {
    const scene = new three.Scene();
    const queue = createUploadQueue({ uploader: { upload() {} } });
    const pending = new Map();
    const loader = createWallLoader({
        loadImage: (url) => {
            const [w, h] = sizeForUrl(url);
            const p = pendingImage(w, h);
            pending.set(url, p);
            return p.promise;
        },
        maxParallel: 3, timeoutMs: 15000, setTimer: (fn) => ({ fn }),
    });
    const walls = createWalls({
        three, scene, queue, loader, makeCanvas,
        measureText: (s, px) => String(s).length * px * 0.6, t: (k) => k,
    });

    assert.equal(walls.open('similar', { items: similar(4), anchor: ANCHOR, kind: 'vr', starColors: STAR }), true);
    assert.equal(walls.openKind(), 'similar');
    const targets = walls.targets();
    assert.equal(targets.length, 5);
    assert.ok(targets.some((t) => t.id === 'wall'));
    const root = wallRootOf(targets);
    assert.equal(root.rotation.order, 'YXZ');
    await tick();
    assert.equal(pending.size, 3, 'WALL_FETCH_PARALLEL');
    assert.ok(walls.state().cards.every((c) => c.status === 'pending'));

    let coverVisible = null;
    root.traverse((o) => { if (o.isMesh && o.renderOrder === 8.1) coverVisible = o.visible; });
    assert.equal(coverVisible, false);

    // Keep A’s in-flight handles; collect every owned resource before switching.
    const aPending = [...pending.values()];
    const ownedA = collectOwned(root);
    const dispA = {
        geos: watchDispose(ownedA.geos),
        mats: watchDispose(ownedA.mats),
        maps: watchDispose(ownedA.maps),
    };
    assert.ok(ownedA.maps.size > 0, 'similar wall has label/star maps');

    // Open B while A still loading — do not pending.clear().
    assert.equal(walls.open('stills', {
        items: ['still://0', 'still://1'], anchor: ANCHOR, starColors: STAR,
    }), true);
    assert.equal(walls.openKind(), 'stills');
    assertAllDisposed(ownedA, dispA, 'reopen');

    const qAfterB = queue.size();
    for (const p of aPending) p.resolve();
    await tick();
    assert.equal(queue.size(), qAfterB, 'stale A must not enqueue');
    assert.ok(aPending.some((p) => p.closed > 0), 'cancelled image.close');

    await tick();
    const rootB = wallRootOf(walls.targets());
    // Load stills so cover maps exist, then close() must dispose every owned resource.
    for (const p of [...pending.values()].filter((p) => !aPending.includes(p))) p.resolve();
    await tick();
    while (queue.size() > 0) queue.drain(0, false);
    const ownedB = collectOwned(rootB);
    const dispB = {
        geos: watchDispose(ownedB.geos),
        mats: watchDispose(ownedB.mats),
        maps: watchDispose(ownedB.maps),
    };
    walls.close();
    assert.deepEqual(walls.targets(), []);
    assertAllDisposed(ownedB, dispB, 'close');

    let seen = [];
    const spyQ = createUploadQueue({ uploader: { upload(tex) { seen.push(tex); } } });
    const spyPending = new Map();
    const spyLoader = createWallLoader({
        loadImage: (url) => {
            const [w, h] = sizeForUrl(url);
            const p = pendingImage(w, h);
            spyPending.set(url, p);
            return p.promise;
        },
        setTimer: (fn) => ({ fn }),
    });
    const w2 = createWalls({
        three, scene: new three.Scene(), queue: spyQ, loader: spyLoader, makeCanvas,
        measureText: (s, px) => String(s).length * px * 0.6, t: (k) => k,
    });
    w2.open('similar', { items: similar(1), anchor: ANCHOR, kind: 'vr', starColors: STAR });
    await tick();
    for (const p of spyPending.values()) p.resolve();
    await tick();
    while (spyQ.size() > 0) spyQ.drain(0, false);
    assert.ok(seen.length > 0);
    assert.ok(seen.every((tex) => tex.generateMipmaps === false && tex.colorSpace === 'srgb'));
    let whiteCover = false;
    w2.targets()[0].mesh.parent.traverse((o) => {
        if (o.isMesh && o.renderOrder === 8.1 && o.visible) {
            whiteCover = o.material.color?.getHex?.() === 0xffffff;
        }
    });
    assert.equal(whiteCover, true);

    seen = [];
    spyPending.clear();
    w2.open('stills', { items: ['still://a'], anchor: ANCHOR, starColors: STAR });
    await tick();
    for (const p of spyPending.values()) p.resolve();
    await tick();
    while (spyQ.size() > 0) spyQ.drain(0, false);
    assert.ok(seen.some((tex) => tex.generateMipmaps === true));
    assert.ok(seen.every((tex) => tex.colorSpace === 'srgb'));

    const root2 = wallRootOf(w2.targets());
    const seenBefore = seen.length;
    const targetsBefore = w2.targets().length;
    const childrenBefore = root2.children.length;
    w2.relayout({ ...ANCHOR, yaw: 1 });
    w2.setHover('still');
    assert.equal(w2.state().hover, null, 'stills hover stays null');
    assert.equal(seen.length, seenBefore, 'relayout/setHover upload 0');
    assert.equal(w2.targets().length, targetsBefore);
    assert.equal(root2.children.length, childrenBefore);

    assert.equal(w2.open('stills', { items: [], anchor: ANCHOR }), false);
    assert.equal(w2.openKind(), 'stills');
    w2.close();
    assert.doesNotThrow(() => w2.close());
    assert.doesNotThrow(() => { w2.dispose(); w2.dispose(); });
    walls.dispose();
});

test('T9b-W3 F9 cover contain keeps source aspect', async () => {
    const a = containScale(800 / 500, 4 / 3);
    assert.ok(Math.abs(a.x - 1) < 1e-12 && Math.abs(a.y - (4 / 3) / 1.6) < 1e-12, JSON.stringify(a));
    const b = containScale(562 / 800, 3 / 2);
    assert.ok(Math.abs(b.x - (562 / 800) / 1.5) < 1e-12 && Math.abs(b.y - 1) < 1e-12, JSON.stringify(b));
    const c = containScale(800 / 534, 3 / 2);
    assert.ok(Math.abs(c.x - (800 / 534) / 1.5) < 1e-12 && Math.abs(c.y - 1) < 1e-12, JSON.stringify(c));
    assert.deepEqual(containScale(0, 1.5), { x: 1, y: 1 });
    assert.deepEqual(containScale(1.5, NaN), { x: 1, y: 1 });
    const scene = new three.Scene();
    const queue = createUploadQueue({ uploader: { upload() {} } });
    const pending = new Map();
    const loader = createWallLoader({
        loadImage: (url) => {
            const [w, h] = sizeForUrl(url);
            const p = pendingImage(w, h);
            pending.set(url, p);
            return p.promise;
        },
        maxParallel: 20, setTimer: (fn) => ({ fn }),
    });
    const walls = createWalls({
        three, scene, queue, loader, makeCanvas,
        measureText: (s, px) => String(s).length * px * 0.6, t: (k) => k,
    });

    async function settle() {
        for (let i = 0; i < 8; i++) {
            await tick();
            for (const p of pending.values()) p.resolve();
            await tick();
            while (queue.size() > 0) queue.drain(0, false);
            if (walls.state().cards.every((c) => c.status === 'ready')) break;
        }
    }

    function assertAspects(expectList, label) {
        const got = coverAspectOf(wallRootOf(walls.targets()));
        assert.equal(got.length, expectList.length, `${label} cover count ${got.length}`);
        for (let i = 0; i < expectList.length; i++) {
            const err = Math.abs(got[i] / expectList[i] - 1);
            assert.ok(err <= 0.01, `${label}[${i}] aspect ${got[i]} vs ${expectList[i]} err=${err}`);
        }
    }

    // VR 12：上排與末排封面 800×500
    assert.equal(walls.open('similar', {
        items: similar(12), anchor: ANCHOR, kind: 'vr', starColors: STAR,
    }), true);
    await settle();
    assertAspects(Array(12).fill(800 / 500), 'vr');

    pending.clear();
    const stillItems = Array.from({ length: 18 }, (_, i) => `still://${i}`);
    assert.equal(walls.open('stills', { items: stillItems, anchor: ANCHOR }), true);
    await settle();
    assertAspects(stillItems.map((u) => {
        const [w, h] = sizeForUrl(u);
        return w / h;
    }), 'stills');

    walls.dispose();
});

test('T9b-W3 F10 vr cover shows whole image while flat crops', async () => {
    const scene = new three.Scene();
    const queue = createUploadQueue({ uploader: { upload() {} } });
    const pending = new Map();
    const loader = createWallLoader({
        loadImage: (url) => {
            const [w, h] = sizeForUrl(url);
            const p = pendingImage(w, h);
            pending.set(url, p);
            return p.promise;
        },
        maxParallel: 20, setTimer: (fn) => ({ fn }),
    });
    const walls = createWalls({
        three, scene, queue, loader, makeCanvas,
        measureText: (s, px) => String(s).length * px * 0.6, t: (k) => k,
    });
    const items = similar(4);

    async function settle() {
        for (let i = 0; i < 8; i++) {
            await tick();
            for (const p of pending.values()) p.resolve();
            await tick();
            while (queue.size() > 0) queue.drain(0, false);
            if (walls.state().cards.every((c) => c.status === 'ready')) break;
        }
    }

    for (const kind of ['vr', 'flat']) {
        pending.clear();
        assert.equal(walls.open('similar', { items, anchor: ANCHOR, kind, starColors: STAR }), true);
        await settle();
        const maps = [];
        wallRootOf(walls.targets()).traverse((o) => {
            if (o.isMesh && o.renderOrder === 8.1) maps.push(o.material.map);
        });
        assert.equal(maps.length, items.length);
        for (const map of maps) {
            assert.ok(map, `${kind} cover loaded`);
            if (kind === 'vr') {
                assert.equal(map.repeat.x, 1);
                assert.equal(map.repeat.y, 1);
                assert.equal(map.offset.x, 0);
                assert.equal(map.offset.y, 0);
            } else {
                assert.ok(map.repeat.x < 1, `flat repeat.x ${map.repeat.x}`);
            }
        }
        walls.close();
    }
    walls.dispose();
});

test('cardInfo retains bitmap dimensions after upload closes it', async () => {
    let closed = 0;
    const bitmap = { width: 512, height: 320, close() { closed++; this.width = 0; this.height = 0; } };
    const queue = createUploadQueue({ uploader: { upload(tex) { tex.onUpdate?.(); } } });
    const loader = createWallLoader({ loadImage: async () => bitmap, setTimer: (fn) => ({ fn }) });
    const walls = createWalls({ three, scene: new three.Scene(), queue, loader, makeCanvas,
        measureText: (s, px) => String(s).length * px * 0.6, t: (k) => k });
    walls.open('similar', { items: similar(1), anchor: ANCHOR, kind: 'vr' });
    for (let i = 0; i < 8 && walls.state().cards[0].status !== 'ready'; i++) {
        await tick();
        while (queue.size()) queue.drain(0, false);
    }
    assert.equal(closed, 1);
    assert.deepEqual(walls.cardInfo('sim:0').map.image, { w: 512, h: 320 });
    walls.dispose();
});
