// TASK-224b-T5：半球網格 UV／頂點縮放（r187 真 SphereGeometry）。
import test from 'node:test';
import assert from 'node:assert/strict';
import * as three from '../../../vendor/three/three.module.js';
import { createEyeGeometry, applyZoom } from '../vr/vr-sphere.js';

const POLE_EPS = (0.5 / 64) * 0.5; // ≈0.0039
const BOUND_EPS = 0.005;
const RADIUS = 50;

function eyeHalf(eye, swap) {
    const offset = (eye === 1) !== swap ? 0.5 : 0;
    return { lo: offset - BOUND_EPS, hi: offset + 0.5 + BOUND_EPS, c: offset + 0.25, offset };
}

function uvArrays(geometry) {
    const uv = geometry.attributes.uv;
    const u = [], v = [];
    for (let i = 0; i < uv.count; i++) { u.push(uv.getX(i)); v.push(uv.getY(i)); }
    return { u, v, version: uv.version };
}

function posArrays(geometry) {
    const p = geometry.attributes.position;
    const out = [];
    for (let i = 0; i < p.count; i++) out.push(p.getX(i), p.getY(i), p.getZ(i));
    return out;
}

test('T5-B：Z=1.5 UV 在半張內且倍率＝Z；Z=0.7 角度範圍＝π·Z', () => {
    for (const swap of [false, true]) {
        for (const eye of [0, 1]) {
            const { lo, hi, c, offset } = eyeHalf(eye, swap);
            const g1 = createEyeGeometry(three, { eye, swap, Z: 1 });
            const base = uvArrays(g1);
            const g = createEyeGeometry(three, { eye, swap, Z: 1.5 });
            const zoomed = uvArrays(g);
            assert.equal(zoomed.u.length, base.u.length);
            for (let i = 0; i < zoomed.u.length; i++) {
                const u = zoomed.u[i], v = zoomed.v[i];
                assert.ok(u >= lo - POLE_EPS && u <= hi + POLE_EPS, `u=${u} eye=${eye} swap=${swap}`);
                assert.ok(v >= -POLE_EPS && v <= 1 + POLE_EPS, `v=${v}`);
                const expectU = c + (base.u[i] - c) / 1.5;
                const expectV = 0.5 + (base.v[i] - 0.5) / 1.5;
                assert.ok(Math.abs(u - expectU) < 1e-6, `u mag eye=${eye}`);
                assert.ok(Math.abs(v - expectV) < 1e-6, `v mag eye=${eye}`);
                // 不滲入另一眼超過 BOUND_EPS（半張中心 ±0.25，放大後仍夾在半張）
                if (offset === 0) assert.ok(u <= 0.5 + BOUND_EPS + POLE_EPS);
                else assert.ok(u >= 0.5 - BOUND_EPS - POLE_EPS);
            }
            g1.dispose();
            g.dispose();
        }
    }

    const g = createEyeGeometry(three, { eye: 0, swap: false, Z: 0.7 });
    const pos = g.attributes.position;
    let thMin = Infinity, thMax = -Infinity, phMin = Infinity, phMax = -Infinity;
    for (let i = 0; i < pos.count; i++) {
        const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
        const theta = Math.acos(Math.max(-1, Math.min(1, y / RADIUS)));
        const phi = Math.atan2(z, x); // after scale(-1): x = ringRadius·cos(phi)
        thMin = Math.min(thMin, theta); thMax = Math.max(thMax, theta);
        // unwrap phi into the expected band around π
        let p = phi;
        if (p < 0) p += 2 * Math.PI;
        phMin = Math.min(phMin, p); phMax = Math.max(phMax, p);
    }
    const spanTh = thMax - thMin, spanPh = phMax - phMin;
    assert.ok(Math.abs(spanTh - Math.PI * 0.7) < 0.02, `theta span ${spanTh}`);
    assert.ok(Math.abs(spanPh - Math.PI * 0.7) < 0.02, `phi span ${spanPh}`);
    const uv = uvArrays(g);
    const { lo, hi } = eyeHalf(0, false);
    for (let i = 0; i < uv.u.length; i++) {
        assert.ok(uv.u[i] >= lo - POLE_EPS && uv.u[i] <= hi + POLE_EPS);
    }
    g.dispose();
});

test('T5-G：原地 applyZoom ＝ 同 Z 重建；跨 1 回 rebuild；Z 不變不寫', () => {
    const eye = 0, swap = false;
    // Z≥1 原地
    const a = createEyeGeometry(three, { eye, swap, Z: 1 });
    const r1 = applyZoom(a, { eye, swap, Z: 1.5 });
    assert.equal(r1, undefined);
    const b = createEyeGeometry(three, { eye, swap, Z: 1.5 });
    const pa = posArrays(a), pb = posArrays(b);
    const ua = uvArrays(a), ub = uvArrays(b);
    assert.equal(pa.length, pb.length);
    for (let i = 0; i < pa.length; i++) assert.ok(Math.abs(pa[i] - pb[i]) < 1e-6);
    for (let i = 0; i < ua.u.length; i++) {
        assert.ok(Math.abs(ua.u[i] - ub.u[i]) < 1e-6);
        assert.ok(Math.abs(ua.v[i] - ub.v[i]) < 1e-6);
    }
    // Z 不變不增 version
    const ver = a.attributes.uv.version;
    const r0 = applyZoom(a, { eye, swap, Z: 1.5 });
    assert.equal(r0, undefined);
    assert.equal(a.attributes.uv.version, ver);

    // 跨 1 → rebuild
    const rCross = applyZoom(a, { eye, swap, Z: 0.7 });
    assert.equal(rCross, 'rebuild');

    // Z<1 原地
    const c = createEyeGeometry(three, { eye, swap, Z: 0.7 });
    const r2 = applyZoom(c, { eye, swap, Z: 0.85 });
    assert.equal(r2, undefined);
    const d = createEyeGeometry(three, { eye, swap, Z: 0.85 });
    const pc = posArrays(c), pd = posArrays(d);
    const uc = uvArrays(c), ud = uvArrays(d);
    assert.equal(pc.length, pd.length);
    for (let i = 0; i < pc.length; i++) assert.ok(Math.abs(pc[i] - pd[i]) < 1e-6, `pos ${i}`);
    for (let i = 0; i < uc.u.length; i++) {
        assert.ok(Math.abs(uc.u[i] - ud.u[i]) < 1e-6);
        assert.ok(Math.abs(uc.v[i] - ud.v[i]) < 1e-6);
    }
    // 跨 1 另一向
    assert.equal(applyZoom(c, { eye, swap, Z: 1.2 }), 'rebuild');

    a.dispose(); b.dispose(); c.dispose(); d.dispose();
});
