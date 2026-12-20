import test from 'node:test';
import assert from 'node:assert/strict';
import {
    SUB, RIG_BOTTOM_DEG, flatBottomDeg, pickPlacement, poseFor, createFollow, wrapSentences,
} from '../vr/vr-subtitle-layout.js';
import { W_MIN, W_MAX } from '../vr/vr-view.js';

const deg = r => r * 180 / Math.PI;
const rad = d => d * Math.PI / 180;
function angularDeg(a, b) {
    const dot = Math.sin(a.pitch) * Math.sin(b.pitch)
        + Math.cos(a.pitch) * Math.cos(b.pitch) * Math.cos(a.yaw - b.yaw);
    return deg(Math.acos(Math.max(-1, Math.min(1, dot))));
}

test('225b-T2-S1 placement relations', () => {
    const f = createFollow();
    const head0 = { yaw: 0.2, pitch: -0.1 };
    const rig0 = f.step({ trayVisible: false, isVr: true, head: head0, now: 0 });
    assert.ok(rig0);
    const deadRad = rad(SUB.followDeadDeg * 0.9);
    const offsets = [[deadRad, 0], [-deadRad, 0], [0, deadRad * 0.8], [0, -deadRad * 0.8], [deadRad * 0.6, deadRad * 0.6]];
    for (let i = 0; i < offsets.length; i++) {
        const rig = f.step({ trayVisible: false, isVr: true, head: { yaw: head0.yaw + offsets[i][0], pitch: head0.pitch + offsets[i][1] }, now: (i + 1) * 100 });
        assert.equal(rig.yaw, rig0.yaw);
        assert.equal(rig.pitch, rig0.pitch);
    }
    const target = { yaw: head0.yaw + rad(SUB.followDeadDeg + 15), pitch: head0.pitch + rad(5) };
    let prev = angularDeg(rig0, target);
    let now = 1000, last = rig0;
    for (let i = 0; i < 40; i++) {
        now += 50;
        last = f.step({ trayVisible: false, isVr: true, head: target, now });
        const cur = angularDeg(last, target);
        assert.ok(cur <= prev + 1e-9, `angle should not increase: ${cur} > ${prev}`);
        prev = cur;
    }
    assert.ok(angularDeg(last, target) < SUB.followSettleDeg);
    const settled = f.step({ trayVisible: false, isVr: true, head: target, now: now + 50 });
    assert.equal(settled.yaw, last.yaw);
    assert.equal(settled.pitch, last.pitch);

    // Yaw wrap across ±180°: small shortest-path angle stays frozen
    const fw = createFollow();
    const w0 = fw.step({ trayVisible: false, isVr: true, head: { yaw: 3.1, pitch: 0 }, now: 0 });
    const w1 = fw.step({ trayVisible: false, isVr: true, head: { yaw: -3.1, pitch: 0 }, now: 100 });
    assert.equal(w1.yaw, w0.yaw);
    assert.equal(w1.pitch, w0.pitch);
    // Yaw wrap across ±180°: > dead angle converges monotonically along shortest path
    const fw2 = createFollow();
    const wStart = fw2.step({ trayVisible: false, isVr: true, head: { yaw: 2.5, pitch: 0 }, now: 0 });
    const wGoal = { yaw: -2.5, pitch: 0 };
    let wPrev = angularDeg(wStart, wGoal), wLast = wStart;
    for (let i = 1; i <= 40; i++) {
        wLast = fw2.step({ trayVisible: false, isVr: true, head: wGoal, now: i * 50 });
        const cur = angularDeg(wLast, wGoal);
        assert.ok(cur <= wPrev + 1e-9, `wrap angle should not increase: ${cur} > ${wPrev}`);
        wPrev = cur;
    }
    assert.ok(angularDeg(wLast, wGoal) < SUB.followSettleDeg);

    for (let i = 0; i <= 10; i++) {
        const W = W_MIN + (W_MAX - W_MIN) * (i / 10);
        assert.ok(flatBottomDeg(W, 9 / 16) <= SUB.flatMaxBottomDeg);
        assert.ok(flatBottomDeg(W, 2.39) <= SUB.flatMaxBottomDeg);
    }
    const pRig1 = poseFor('rig', { isVr: true, W: 4, aspect: 9 / 16, scale: 0.5 });
    const pRig2 = poseFor('rig', { isVr: true, W: 4, aspect: 9 / 16, scale: 2.0 });
    assert.equal(pRig1.bottomDeg, RIG_BOTTOM_DEG);
    assert.equal(pRig1.bottomDeg, pRig2.bottomDeg);
    const pScr1 = poseFor('screen', { isVr: false, W: 4, aspect: 9 / 16, scale: 0.5 });
    const pScr2 = poseFor('screen', { isVr: false, W: 4, aspect: 9 / 16, scale: 2.0 });
    assert.equal(pScr1.bottomDeg, pScr2.bottomDeg);
    const pTray1 = poseFor('tray', { isVr: true, W: 4, aspect: 9 / 16, scale: 0.5 });
    const pTray2 = poseFor('tray', { isVr: true, W: 4, aspect: 9 / 16, scale: 2.0 });
    assert.equal(pTray1.localY, pTray2.localY);

    // wrapSentences: closing punctuation push-out + width invariant + English word wrap
    const strokeW = SUB.strokeDeg * SUB.pxPerDeg;
    const texW = Math.round(SUB.maxWidthDeg * SUB.pxPerDeg);
    const maxW = texW - 2 * strokeW;
    const charW = maxW / 5;
    const measure = s => s.length * charW;
    const noStart = '，。、！？；：」』）,.!?;:)';
    const checkLines = (lines, m) => {
        for (const line of lines) {
            assert.ok(m(line) + 2 * strokeW <= texW + 1e-6);
            assert.ok(!noStart.includes(line[0]), `bad line start: ${line}`);
        }
    };
    const a = wrapSentences(['甲乙丙丁戊。'], measure, maxW);
    checkLines(a, measure);
    assert.deepEqual(a, ['甲乙丙丁', '戊。']);
    const b = wrapSentences(['甲乙丙丁！？」'], measure, maxW);
    checkLines(b, measure);
    assert.deepEqual(b, ['甲乙丙', '丁！？」']);
    const enCharW = maxW / 24;
    const enMeasure = s => s.length * enCharW;
    const enText = 'The quick brown fox jumps over the lazy dog again and again!';
    const c = wrapSentences([enText], enMeasure, maxW);
    checkLines(c, enMeasure);
    assert.ok(c.length >= 2 && c.every(l => !l.startsWith(' ') && !l.endsWith(' ')));
    assert.equal(c.join(' '), enText);

    // F3(a): emoji followed by closing punctuation at line end must stay well-formed and intact
    const cpMeasure = s => Array.from(s).length * charW;
    const emojiText = '甲乙丙丁😀！';
    const emojiLine = wrapSentences([emojiText], cpMeasure, maxW);
    for (const line of emojiLine) {
        assert.equal(line, line.toWellFormed());
        assert.ok(!noStart.includes(line[0]), `bad line start: ${line}`);
    }
    assert.ok(emojiLine.some(line => line.includes('😀')));
    assert.equal(emojiLine.join(''), emojiText);

    // F3(b): contractions with ASCII ' and curly ’ stay whole on one line (break before ' and after ')
    for (const word of ["don't", 'don’t']) {
        const sentence = `hi ${word} stop`;
        for (const chars of [6, 7]) {
            const wrapped = wrapSentences([sentence], cpMeasure, chars * charW);
            for (const line of wrapped) {
                assert.equal(line, line.toWellFormed());
                assert.ok(!noStart.includes(line[0]), `bad line start: ${line}`);
            }
            assert.ok(wrapped.some(line => line.includes(word)), `split contraction (${chars}): ${JSON.stringify(wrapped)}`);
            assert.equal(wrapped.join(' '), sentence);
        }
    }
});

test('225b-T2-S2 pickPlacement priority and snap', () => {
    const base = { enabled: true, hasCue: true, switchIdle: true, phase: 'playing', wallsOpen: false, ccOpen: false, hudMode: null, trayVisible: false, isVr: false };
    const cases = [
        [{ ...base, enabled: false, trayVisible: true, isVr: true }, 'hidden'],
        [{ ...base, hasCue: false, trayVisible: true, isVr: true }, 'hidden'],
        [{ ...base, switchIdle: false, trayVisible: true }, 'hidden'],
        [{ ...base, phase: 'loading', trayVisible: true }, 'hidden'],
        [{ ...base, wallsOpen: true, trayVisible: true }, 'hidden'],
        [{ ...base, ccOpen: true, trayVisible: true }, 'hidden'],
        [{ ...base, hudMode: 'seek', trayVisible: true }, 'hidden'],
        [{ ...base, trayVisible: true, isVr: true }, 'tray'],
        [{ ...base, trayVisible: false, isVr: true }, 'rig'],
        [{ ...base, trayVisible: false, isVr: false }, 'screen'],
    ];
    for (const [s, expected] of cases) assert.equal(pickPlacement(s), expected);

    const f = createFollow();
    const h1 = { yaw: 0, pitch: 0 };
    const r1 = f.step({ trayVisible: false, isVr: true, head: h1, now: 0 });
    assert.deepEqual(r1, h1);
    const hSmall = { yaw: rad(SUB.followDeadDeg * 0.5), pitch: 0 };
    const rTemp = f.step({ trayVisible: false, isVr: true, head: hSmall, now: 100 });
    assert.equal(rTemp.yaw, h1.yaw);
    const hFar = { yaw: 1.1, pitch: 0.2 };
    f.step({ trayVisible: true, isVr: true, head: hFar, now: 200 });
    const rSnap = f.step({ trayVisible: false, isVr: true, head: hFar, now: 300 });
    assert.equal(rSnap.yaw, hFar.yaw);
    assert.equal(rSnap.pitch, hFar.pitch);

    // F1: closing tray with trayAnchor within dead zone restores anchor (not lowered head)
    const anchor = { yaw: 0.1, pitch: 0 };
    const headDown = { yaw: 0.1, pitch: rad(-20) };
    const fAnchor = createFollow();
    fAnchor.step({ trayVisible: true, isVr: true, head: headDown, trayAnchor: anchor, now: 0 });
    const rAnchor = fAnchor.step({ trayVisible: false, isVr: true, head: headDown, trayAnchor: anchor, now: 100 });
    assert.equal(rAnchor.yaw, anchor.yaw);
    assert.equal(rAnchor.pitch, anchor.pitch);
    const rLevel = fAnchor.step({ trayVisible: false, isVr: true, head: anchor, trayAnchor: anchor, now: 200 });
    assert.equal(rLevel.yaw, anchor.yaw);
    assert.equal(rLevel.pitch, anchor.pitch);

    // F1: closing tray with head deviated > followDeadDeg snaps to current head
    const headTurned = { yaw: anchor.yaw + rad(SUB.followDeadDeg + 10), pitch: 0 };
    fAnchor.step({ trayVisible: true, isVr: true, head: headTurned, trayAnchor: anchor, now: 300 });
    const rTurned = fAnchor.step({ trayVisible: false, isVr: true, head: headTurned, trayAnchor: anchor, now: 400 });
    assert.equal(rTurned.yaw, headTurned.yaw);
    assert.equal(rTurned.pitch, headTurned.pitch);

    // F1: closing tray with trayAnchor=null snaps to current head
    fAnchor.step({ trayVisible: true, isVr: true, head: headDown, trayAnchor: null, now: 500 });
    const rNull = fAnchor.step({ trayVisible: false, isVr: true, head: headDown, trayAnchor: null, now: 600 });
    assert.equal(rNull.yaw, headDown.yaw);
    assert.equal(rNull.pitch, headDown.pitch);
});
