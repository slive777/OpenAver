import test from 'node:test';
import assert from 'node:assert/strict';
import { boot, settle, THREE } from './vr-wiring-harness.mjs';
import { FRAMEBUFFER_SCALE, FOVEATION, VR_FRAME_RATE } from '../vr/vr-quality.js';

const PARTS = { '/v1': ['/v1', '/v2'], '/z': ['/z', '/z2', '/z3'] };
const SCREEN = { x: 0, y: 0.9, z: -1 };
function T(name, options, fn) {
    test(name, async () => {
        const f = await boot({ parts: PARTS, ...options });
        try { await fn(f, f.h); } finally { f.h.exit(); }
    });
}
const item = { video_id: 8, path: '/z', number: 'Z', actresses: [], cover_url: '/c.jpg' };

T('托盤：左右互換、180、彎度、倍率歸位、星、退出', {}, async (f, h) => {
    f.press('swap'); assert.equal(h.state().swap, true);
    const uploads = f.trayUploads();
    f.gp.axes[3] = -1; f.frame(20); f.gp.axes[3] = 0; f.frame(2);
    assert.ok(h.state().view.Z > 1.01, '搖桿上下縮放');
    assert.ok(f.trayUploads() > uploads, '托盤貼圖要上傳');
    assert.ok(JSON.parse(f.store.get('oa-vr-view')).Z > 1.01, '縮放要記住');
    f.press('zoom'); assert.equal(h.state().view.Z, 1);
    f.press('proj180'); assert.equal(h.state().vr, false);
    const curve = h.state().view.curve, W = h.state().view.W;
    f.press('curve'); assert.notEqual(h.state().view.curve, curve);
    f.gp.axes[3] = -1; f.frame(20); f.gp.axes[3] = 0; f.frame(2);
    assert.ok(h.state().view.W > W, '一般片搖桿改大小');
    f.press('proj180'); assert.equal(h.state().vr, true);
    f.press('star'); await settle(2); assert.ok(f.fetches.some((u) => u.includes('/api/user-rating')));
    f.press('exit'); assert.equal(f.exits.length, 1);
});

T('進場自動置中：面向哪邊，畫面就在哪邊', { headYaw: 40, recenterFrames: 12 }, async (f, h) => {
    assert.equal(h.state().tray.visible, true, '自動置中前托盤已開');
    const before = h.probe.trayPose().center;
    const shift = [0.4, 0.2, -0.3];
    f.head(0, 40, shift);
    f.frame(5);
    assert.ok(Math.abs(h.state().view.yaw - 40 * Math.PI / 180) < 0.01);
    const after = h.probe.trayPose().center;
    assert.ok(Math.hypot((after.x - before.x) - shift[0], (after.y - before.y) - shift[1], (after.z - before.z) - shift[2]) < 1e-6, '自動置中後托盤跟著頭重擺');
});

T('扳機：點畫面暫停與播放、拖畫面轉視角', {}, async (f, h) => {
    f.aim(SCREEN); f.frame(2);
    f.click(); assert.equal(f.video.paused, true);
    f.click(); assert.equal(f.video.paused, false);
    const yaw = h.state().view.yaw;
    f.ctrls[1].dispatchEvent({ type: 'selectstart' }); f.aim({ x: 0.5, y: 0.9, z: -1 }); f.frame(3);
    f.ctrls[1].dispatchEvent({ type: 'select' }); f.ctrls[1].dispatchEvent({ type: 'selectend' });
    assert.notEqual(h.state().view.yaw, yaw);
    f.press('center');
    assert.equal(h.state().view.yaw, yaw, '置中鈕');
});

T('A／X 開關托盤、B／Y 按住退出', {}, async (f, h) => {
    f.button(4); assert.equal(h.state().tray.visible, false);
    const left = f.connect(0, 'left'); f.frame(2);
    f.button(4, left); assert.equal(h.state().tray.visible, true);
    f.gp.buttons[5].pressed = true; f.frame(100); assert.equal(f.exits.length, 1);
});

T('搖桿左右快轉、拖進度條、回剛才位置', {}, async (f, h) => {
    f.gp.axes[2] = 1; f.frame(3); f.gp.axes[2] = 0; f.frame(30);
    assert.ok(f.log.some((x) => x[0] === 'seek' && x[1] > 5));
    assert.equal(h.state().feed.kind, 'seek');
    const from = h.state().time.current;
    const bar = h.probe.trayPoint('bar', 0.8);
    f.aim(bar); f.frame(2); f.click(); f.frame(2);
    assert.ok(h.state().time.current > 60, '拖進度條');
    f.press('mark'); assert.equal(h.state().time.current, from);
});

T('分段鈕與自動接下一段有接上', {}, async (f, h) => {
    f.press('part:1');
    assert.equal(h.state().partIndex, 1);
    assert.ok(f.video.src.includes('v2'));
    assert.equal(h.state().feed.kind, 'source');
    assert.equal(f.video.paused, false, '換段後接著播');
    const builds = h.state().builds;
    await f.load();
    assert.equal(h.state().builds, builds + 1);
    assert.equal(h.state().feed.kind, null);
    f.press('part:0'); await f.load();
    f.video.finish(); f.frame(2);
    assert.equal(h.state().partIndex, 1);
    assert.ok(f.video.src.includes('v2'));
});

T('換片：路徑、分段、左右設定都換成新片的', {}, async (f, h) => {
    f.press('swap');
    h.switchTo({ path: '/z' }); await settle(2); f.frame(2); await f.load();
    const s = h.state();
    assert.equal(s.path, '/z');
    assert.equal(s.swap, false);
    assert.equal(s.partCount, 3);
    assert.equal(s.switch.phase, 'idle');
    assert.equal(f.video.muted, false);
    if (!s.tray.visible) f.button(4);
    f.press('part:2'); assert.ok(f.video.src.includes('z3'), '分段清單是新片的');
});

T('字幕：有字幕就畫得出來、CC 鈕能關', { subtitles: [{ label: '.srt', url: '/api/gallery/subtitle?path=%2Fv1&name=.srt' }] }, async (f, h) => {
    await settle(5); f.frame(5);
    assert.equal(h.state().sub.visible, true);
    f.press('cc'); f.frame(3);
    assert.equal(h.state().sub.visible, false);
});

T('字幕清單：多個字幕開清單、點「關閉」', { subtitles: [{ label: '.a', url: '/api/gallery/subtitle?name=a' }, { label: '.b', url: '/api/gallery/subtitle?name=b' }] }, async (f, h) => {
    await settle(5); f.frame(5);
    f.press('cc'); assert.equal(h.state().cc.open, true);
    f.aim(h.probe.ccPoint('cc:off')); f.frame(2); f.click(); f.frame(3);
    assert.equal(h.state().sub.on, false);
});

test('相似片牆與劇照牆：開得起來、封面上傳、點封面換片、退出時釋放', async () => {
    const saved = { fetch: globalThis.fetch, createImageBitmap: globalThis.createImageBitmap };
    const bitmaps = [];
    globalThis.fetch = async () => ({ ok: true, blob: async () => ({}) });
    globalThis.createImageBitmap = async () => { const b = { width: 100, height: 60, closed: false, close() { this.closed = true; } }; bitmaps.push(b); return b; };
    const f = await boot({ parts: PARTS, similar: [item], stills: ['/s1.jpg', '/s2.jpg'] });
    try {
        f.press('stills'); assert.equal(f.h.state().wall.open, 'stills');
        f.press('similar'); await settle(5); f.frame(10); await settle(5); f.frame(10);
        assert.equal(f.h.state().wall.open, 'similar');
        assert.deepEqual(f.h.state().wall.cards.map((c) => c.status), ['ready']);
        f.aim(f.h.probe.wallCardPoint('sim:0')); f.frame(2); f.click(); await settle(5); f.frame(2);
        await f.load();
        assert.equal(f.h.state().path, '/z');
        if (!f.h.state().tray.visible) f.button(4);
        f.press('stills'); await settle(5); f.frame(10); await settle(5);
        f.h.exit();
        assert.ok(bitmaps.length > 0);
        assert.ok(bitmaps.every((b) => b.closed), '退出後沒有沒關掉的圖');
    } finally { f.h.exit(); Object.assign(globalThis, saved); }
});

// 換段等待中：托盤、倍率、180°、相似片都還是 VR 片；一般片記住的大小不動
async function stillVrWhileWaiting(f, h) {
    const savedW = () => JSON.parse(f.store.get('oa-vr-view')).W;
    f.aim({ x: 0, y: 1, z: 0 }); f.frame(3); // 手把移開，才不會把「指著」當成「亮著」
    assert.ok(f.trayTexts().includes('showcase.vr_player.swap'), '托盤仍是「對調」');
    assert.ok(f.lit('proj180'), '「180°」亮著');
    assert.ok(!f.lit('center'), '沒亮的鈕看得出沒亮');
    const percent = () => `${Math.round(h.state().view.Z * 100)}%`;
    assert.ok(f.trayTexts().includes('showcase.vr_player.zoom_cap_vr'), '倍率是 VR 的');
    assert.ok(f.trayTexts().includes(percent()), `倍率數字 ${percent()}`);
    const { Z } = h.state().view;
    f.gp.axes[3] = -1; f.frame(20); f.gp.axes[3] = 0; f.frame(10);
    assert.ok(h.state().view.Z > Z, '搖桿改的是 VR 的遠近');
    assert.equal(savedW(), VIEW.view.W, '一般片記住的大小沒變');
    f.press('zoom');
    assert.equal(h.state().view.Z, 1, '倍率鈕歸位的是 VR 的');
    assert.equal(savedW(), VIEW.view.W);
    f.press('similar'); await settle(2);
    assert.ok(f.fetches.some((u) => u.includes('kind=vr')), '相似片要 VR 的');
}
const zoomIn = (f) => { f.gp.axes[3] = -1; f.frame(10); f.gp.axes[3] = 0; f.frame(10); };
const VIEW = { view: { W: 5 } }; // 一般片記住的大小不是預設值

T('換段：點第 2 段，新段還沒讀到資訊前仍是同一部 VR 片', VIEW, async (f, h) => {
    f.drag();
    const dragged = h.state().view;
    assert.notEqual(dragged.yaw, 0);
    zoomIn(f);
    f.press('part:1');
    assert.equal(h.state().partIndex, 1);
    assert.ok(f.video.src.includes('v2'));
    assert.equal(h.state().feed.kind, 'source');
    await stillVrWhileWaiting(f, h);
    if (h.state().wall.open) f.press('similar');
    const builds = h.state().builds;
    await f.load();
    assert.equal(h.state().builds, builds + 1);
    assert.equal(h.state().feed.kind, null);
    assert.equal(h.state().view.yaw, dragged.yaw, '換段保留拖過的視角');
    assert.equal(h.state().view.tilt, dragged.tilt);
});

T('換段：自動接下一段，新段還沒讀到資訊前仍是同一部 VR 片', VIEW, async (f, h) => {
    zoomIn(f);
    f.video.finish(); f.frame(10);
    assert.equal(h.state().partIndex, 1);
    await stillVrWhileWaiting(f, h);
});

T('換段壞掉：點同一段重試，改點好的段「播不了」立刻消失', {}, async (f, h) => {
    const sources = () => f.log.filter((x) => x[0] === 'src').length;
    h.switchTo({ path: '/z' }); await settle(2); f.frame(2); await f.load();
    assert.equal(h.state().path, '/z');
    if (!h.state().tray.visible) f.button(4);
    f.press('part:1'); f.video.fail(); f.frame(2);
    assert.equal(h.state().notice, 'showcase.vr_player.unplayable');
    let n = sources();
    f.press('part:1'); assert.equal(sources(), n + 1, '出錯的段可以重試');
    f.video.metaNoPicture(); f.frame(2);
    n = sources();
    f.press('part:1'); assert.equal(sources(), n + 1, '沒有畫面的段也可以重試');
    f.video.fail(); f.frame(2);
    f.press('part:2'); assert.notEqual(h.state().notice, 'showcase.vr_player.unplayable');
    await f.load();
    n = sources();
    f.press('part:2'); assert.equal(sources(), n, '播放中點目前段沒反應');
});

const tiltDeg = (h) => h.state().view.tilt * 180 / Math.PI;
const forward = (h) => new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(h.state().view.tilt, h.state().view.yaw, 0, 'YXZ'));
// 角度比對留浮點誤差，不綁套用的寫法
const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-6, `${msg}: ${a} vs ${b}`);
const at = (h, [x, y, z], msg) => {
    const p = h.state().view.pos;
    assert.ok(Math.hypot(p.x - x, p.y - y, p.z - z) < 1e-6, `${msg}: ${JSON.stringify(p)}`);
};
// 坐著、躺下、又挪了一下（頭的位置，公尺）
const SIT = [0.1, -0.1, 0.05], LIE = [0.15, -0.5, 0.25], MOVED = [0.3, -0.3, 0.1];

// 字幕相對頭的方向（度）
const subDir = (f) => {
    const p = f.h.probe.subPose(), c = f.cam.position;
    const x = p.position.x - c.x, y = p.position.y - c.y, z = p.position.z - c.z;
    return { yaw: Math.atan2(-x, -z) * 180 / Math.PI, elevation: Math.atan2(y, Math.hypot(x, z)) * 180 / Math.PI };
};
// 按 A 收托盤，回傳字幕收起後第一次出現的方向
const closeAndSeeSubtitle = (f) => {
    f.gp.buttons[4].pressed = true;
    let seen = null;
    for (let i = 0; i < 10 && !seen; i++) {
        f.frame(1);
        const p = f.h.probe.subPose();
        if (p?.visible && p.parent === 'scene') seen = subDir(f);
    }
    f.gp.buttons[4].pressed = false; f.frame(2);
    assert.ok(seen, '收托盤後看得到字幕');
    return seen;
};
const SUBS = { subtitles: [{ label: '.srt', url: '/api/gallery/subtitle?path=%2Fv1&name=.srt' }] };

T('置中：用叫出托盤時的方向與位置，低頭按也不掉，托盤不動', SUBS, async (f, h) => {
    await settle(5); f.frame(5);
    const reopen = () => { if (h.state().tray.visible) f.button(4); f.head(0, 40, SIT); f.button(4); };
    reopen();
    const want0 = closeAndSeeSubtitle(f);
    reopen(); f.head(-25, 40, SIT); f.press('center');
    const got = closeAndSeeSubtitle(f);
    near(got.elevation, want0.elevation, '低頭按置中再收托盤，字幕高度');
    near(got.yaw, want0.yaw, '字幕左右');
    f.button(4);
    for (const pitch of [0, 30, 45, 60]) {
        f.button(4); f.head(pitch, 40, LIE); f.button(4);
        const tray = h.probe.trayPose().center;
        f.head(pitch - 35, 55, MOVED);
        f.press('center');
        const want = new THREE.Vector3(0, 0, -1).applyEuler(new THREE.Euler(pitch > 20 ? pitch * Math.PI / 180 : 0, 40 * Math.PI / 180, 0, 'YXZ'));
        assert.ok(forward(h).angleTo(want) < Math.PI / 180, `pitch ${pitch}`);
        at(h, LIE, '位置是叫出托盤時的');
        assert.deepEqual(h.probe.trayPose().center, tray);
    }
    f.button(4); f.head(-35); f.button(4); f.press('center');
    near(tiltDeg(h), 0, '低頭叫出＝水平');
});

// 相似片牆 12 張
const WALL = Array.from({ length: 12 }, (_, i) => ({ video_id: 100 + i, path: `/s${i}`, number: `S-${i}`, actresses: [], cover_url: '/c.jpg' }));

T('置中點：片尾出牆點最左、最右換片，沿用上次置中；拖過的角度不帶過去、托盤不動', { headYaw: 40, headPos: SIT, similar: WALL, parts: {} }, async (f, h) => {
    // 低頭看旁邊時播完 → 牆自動跳出 → 轉到別處點最左（side=1）或最右（-1）的封面
    const finishAndPick = async (side) => {
        if (h.state().tray.visible) f.button(4);
        f.head(-30, 110, MOVED);
        f.video.finish(); await settle(5); f.frame(5);
        assert.equal(h.state().wall.open, 'similar');
        const azimuth = (i) => { const p = h.probe.wallCardPoint(`sim:${i}`); return Math.atan2(-(p.x - MOVED[0]), -(p.z - MOVED[2])) - 110 * Math.PI / 180; };
        const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));
        const pick = WALL.map((_, i) => i).sort((a, b) => side * (wrap(azimuth(b)) - wrap(azimuth(a))))[0];
        f.head(-10, -20, LIE);
        const tray = h.probe.trayPose().center;
        f.aim(new THREE.Vector3().copy(h.probe.wallCardPoint(`sim:${pick}`)).sub(f.ctrls[1].position)); f.frame(2); f.click();
        await settle(5); f.frame(2); await f.load(); f.frame(20);
        assert.equal(h.state().path, `/s${pick}`);
        assert.deepEqual(h.probe.trayPose().center, tray, '換片不動托盤');
        return pick;
    };
    // 沒按過置中：回到進場那次
    const entry = h.state().view;
    f.drag();
    assert.notEqual(h.state().view.yaw, entry.yaw);
    const left = await finishAndPick(1);
    near(h.state().view.yaw, entry.yaw, '進場的左右角');
    near(h.state().view.tilt, entry.tilt, '進場的仰角');
    at(h, SIT, '進場的位置');
    // 按過置中：回到那一次
    if (h.state().tray.visible) f.button(4);
    f.head(45, 30, LIE); f.button(4);
    f.press('center');
    const centered = h.state().view;
    f.drag();
    const right = await finishAndPick(-1);
    assert.notEqual(left, right);
    near(h.state().view.yaw, centered.yaw, '置中的左右角');
    near(h.state().view.tilt, centered.tilt, '置中的仰角');
    at(h, LIE, '按置中那次的位置');
});

test('畫質在進頭盔前設好', async () => {
    const f = await boot();
    try {
        const names = f.log.map((x) => x[0]);
        for (const [name, value] of [['scale', FRAMEBUFFER_SCALE], ['foveation', FOVEATION]]) {
            assert.deepEqual(f.log.find((x) => x[0] === name), [name, value]);
            assert.ok(names.indexOf(name) < names.indexOf('setSession'));
        }
    } finally { f.h.exit(); }
});

const rateSession = (calls) => ({
    frameRate: 0, supportedFrameRates: new Float32Array([60, 72, 80, 90, 120]),
    updateTargetFrameRate(r) { calls.push(r); this.frameRate = r; return Promise.resolve(); },
});

// 驗收不過把 VR_FRAME_RATE 改成 null 時，這支跟著跳過
test('更新率：讀到原本的值之後，VR 片切 60、換成一般片恢復', { skip: VR_FRAME_RATE === null }, async () => {
    const calls = [];
    const f = await boot({ parts: PARTS, session: rateSession(calls), dims: { default: [5760, 2880], '/z': [1280, 720], '/z2': [1280, 720] } });
    try {
        assert.deepEqual(calls, [], '讀到 0 時不動');
        f.sess.frameRate = 72; f.frame(3);
        assert.deepEqual(calls, [VR_FRAME_RATE]);
        f.press('part:1'); f.frame(3); await f.load();
        assert.deepEqual(calls, [VR_FRAME_RATE], '換段不切');
        f.h.switchTo({ path: '/z' }); await settle(2); f.frame(2);
        f.video.meta(); f.frame(2);
        assert.deepEqual(calls, [VR_FRAME_RATE], '新片還沒換過去：不切');
        await f.load();
        assert.deepEqual(calls, [VR_FRAME_RATE, 72]);
        const n = calls.length;
        f.h.exit(); f.frame(5);
        assert.equal(calls.length, n, '退出時與退出後不再呼叫');
    } finally { f.h.exit(); }
});
