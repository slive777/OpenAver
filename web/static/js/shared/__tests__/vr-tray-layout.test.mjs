// TASK-224a-T4：托盤版面 id／角度／命中（純邏輯）。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
    TRAY_CANVAS, TRAY_WIDTH_M, TRAY_DIST_M, HIT_MIN_DEG,
    layoutTray, hitTray, uvToPx,
} = await import('../vr/vr-tray-layout.js');
const { ICONS } = await import('../vr/vr-icons.js');

const measureText = (text, fontPx) => text.length * fontPx * 0.6;
const LABELS = {
    center: 'Center', swap: 'Swap', curve: 'Curve',
    proj180: '180°', exit: 'Exit', help: 'help text here', number: 'ABC-001',
};

function layout(opts = {}) {
    return layoutTray({
        vr: true, partCount: 3, markFrac: null, input: 'pad', rightGroup: ['exit'],
        labels: LABELS, measureText, ...opts,
    });
}

function deg(px) {
    return 2 * Math.atan(((px / 1920) * TRAY_WIDTH_M / 2) / TRAY_DIST_M) * 180 / Math.PI;
}

function rectsOf(L) {
    const out = [...L.buttons, L.bar];
    if (L.mark) out.push(L.mark);
    return out;
}

function overlaps(a, b) {
    return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

test('T4-buttons：VR 3 段／一般片單檔 id、mark、icon 鍵齊', () => {
    const vr3 = layout({ vr: true, partCount: 3, markFrac: null });
    assert.deepEqual(vr3.buttons.map((b) => b.id), [
        'back10', 'play', 'fwd10', 'part:0', 'part:1', 'part:2',
        'center', 'swap', 'proj180', 'exit',
    ]);
    assert.equal(vr3.mark, null);

    const flat1 = layout({ vr: false, partCount: 1, markFrac: 0.5 });
    assert.deepEqual(flat1.buttons.map((b) => b.id), [
        'back10', 'play', 'fwd10', 'center', 'curve', 'proj180', 'exit',
    ]);
    assert.ok(flat1.mark);
    assert.equal(flat1.mark.x + flat1.mark.w / 2, flat1.bar.x + 0.5 * flat1.bar.w);
    assert.equal(hitTray(flat1, flat1.mark.x + flat1.mark.w / 2, flat1.mark.y + flat1.mark.h / 2), 'mark');

    for (const b of [...vr3.buttons, ...flat1.buttons]) {
        if (b.icon != null) assert.ok(b.icon in ICONS, `icon ${b.icon}`);
        if (b.alt != null) assert.ok(b.alt in ICONS, `alt ${b.alt}`);
    }
    assert.equal(Object.keys(ICONS).length, 11);
});

test('T4-angle：六組矩形 ≥4°、在貼圖內、不重疊', () => {
    const cases = [
        { vr: true, partCount: 1 }, { vr: true, partCount: 3 }, { vr: true, partCount: 4 },
        { vr: false, partCount: 1 }, { vr: false, partCount: 3 }, { vr: false, partCount: 4 },
    ];
    for (const c of cases) {
        const L = layout({ ...c, markFrac: 0.5 });
        const rs = rectsOf(L);
        for (const r of rs) {
            const minH = r.id === 'mark' ? 2.5 : HIT_MIN_DEG;
            assert.ok(deg(r.w) >= HIT_MIN_DEG - 1e-6, `${c.vr}/${c.partCount} ${r.id} w°=${deg(r.w)}`);
            assert.ok(deg(r.h) >= minH - 1e-6, `${c.vr}/${c.partCount} ${r.id} h°=${deg(r.h)}`);
            assert.ok(r.x >= 0 && r.y >= 0 && r.x + r.w <= L.size.w && r.y + r.h <= L.size.h, r.id);
        }
        const check = [...L.buttons, L.bar];
        for (let i = 0; i < check.length; i++) {
            for (let j = i + 1; j < check.length; j++) {
                assert.equal(overlaps(check[i], check[j]), false, `${check[i].id}/${check[j].id}`);
            }
        }
        if (L.mark) {
            for (const b of L.buttons) {
                assert.equal(overlaps(L.mark, b), false, `mark/${b.id}`);
            }
        }
    }
    assert.equal(TRAY_CANVAS.w, 1920);
    assert.equal(TRAY_CANVAS.h, 528);
});

test('T4-hit：中心命中、縫／角 null、長標籤不溢', () => {
    const L = layout({ vr: true, partCount: 3, markFrac: 0.5 });
    assert.ok(L.buttons.length >= 10, `buttons ${L.buttons.length}`);
    for (const b of L.buttons) {
        const cx = b.x + b.w / 2;
        const cy = b.y + b.h / 2;
        const px = uvToPx(L, { x: cx / L.size.w, y: 1 - cy / L.size.h });
        assert.equal(hitTray(L, px.x, px.y), b.id, b.id);
    }
    assert.equal(hitTray(L, 0, 0), null);
    assert.equal(hitTray(L, L.size.w - 1, L.size.h - 1), null);
    const play = L.buttons.find((b) => b.id === 'fwd10');
    const p0 = L.buttons.find((b) => b.id === 'part:0');
    const gapX = (play.x + play.w + p0.x) / 2;
    assert.equal(hitTray(L, gapX, play.y + play.h / 2), null);

    assert.ok(L.mark);
    const mcx = L.mark.x + L.mark.w / 2;
    const mcy = L.mark.y + L.mark.h / 2;
    const mpx = uvToPx(L, { x: mcx / L.size.w, y: 1 - mcy / L.size.h });
    assert.equal(hitTray(L, mpx.x, mpx.y), 'mark');

    for (const frac of [0, 1]) {
        const edge = layout({ vr: true, partCount: 1, markFrac: frac });
        assert.ok(edge.mark && edge.markRing);
        const ringCx = edge.markRing.x + edge.markRing.w / 2;
        const textCx = edge.mark.x + edge.mark.w / 2;
        const barCy = edge.bar.y + edge.bar.h / 2;
        const textCy = edge.mark.y + edge.mark.h / 2;
        if (frac === 0) {
            assert.equal(ringCx, edge.bar.x + 12);
            assert.equal(textCx, edge.bar.x + 70);
        } else {
            assert.equal(ringCx, edge.bar.x + edge.bar.w - 12);
            assert.equal(textCx, edge.bar.x + edge.bar.w - 70);
        }
        assert.equal(hitTray(edge, ringCx, barCy), 'mark');
        assert.equal(hitTray(edge, textCx, textCy), 'mark');
    }

    // 2 小時片：記號在 10 分；軌道高度上 ±24px 內才算 mark，文字區 ±56px
    const longMark = layout({ vr: true, partCount: 1, markFrac: 10 / 120 });
    assert.ok(longMark.mark && longMark.markRing);
    const barCy = longMark.bar.y + longMark.bar.h / 2;
    const markCx = longMark.mark.x + longMark.mark.w / 2;
    assert.equal(hitTray(longMark, markCx + 10, barCy), 'mark');
    assert.equal(hitTray(longMark, markCx + 35, barCy), 'bar');
    const textY = longMark.bar.y + longMark.bar.h / 2 + 11 + 20;
    assert.equal(hitTray(longMark, markCx + 50, textY), 'mark');
    assert.equal(hitTray(longMark, markCx + 60, textY), 'bar');

    const long = layout({
        vr: false, partCount: 1,
        labels: { ...LABELS, center: 'ABCDEFGH', swap: 'ABCDEFGH', curve: 'ABCDEFGH', proj180: 'ABCDEFGH', exit: 'ABCDEFGH' },
    });
    const capped = long.buttons.filter((x) => x.cap != null);
    assert.ok(capped.length > 0);
    for (const b of capped) {
        assert.equal(b.overflow, false, b.id);
        assert.ok(b.capFontPx >= 18 && b.capFontPx <= 30, `${b.id} font=${b.capFontPx}`);
    }
});
