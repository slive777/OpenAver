// TASK-224a-T4／224b-T3：托盤版面 id／角度／命中（純邏輯）。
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
    star: 'Star', stills: 'Stills', similar: 'Similar',
};

function layout(opts = {}) {
    return layoutTray({
        vr: true, partCount: 3, markFrac: null, input: 'pad', rightGroup: ['exit'],
        labels: LABELS, measureText, ...opts,
    });
}

function deg(px) {
    return 2 * Math.atan(((px / 1088) * TRAY_WIDTH_M / 2) / TRAY_DIST_M) * 180 / Math.PI;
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
        'part:0', 'part:1', 'part:2',
        'center', 'swap', 'proj180', 'exit',
    ]);
    assert.equal(vr3.mark, null);

    const flat1 = layout({ vr: false, partCount: 1, markFrac: 0.5 });
    assert.deepEqual(flat1.buttons.map((b) => b.id), [
        'center', 'curve', 'proj180', 'exit',
    ]);
    assert.ok(flat1.mark);
    assert.equal(flat1.mark.x + flat1.mark.w / 2, flat1.bar.x + 0.5 * flat1.bar.w);
    assert.equal(hitTray(flat1, flat1.mark.x + flat1.mark.w / 2, flat1.mark.y + flat1.mark.h / 2), 'mark');

    for (const b of [...vr3.buttons, ...flat1.buttons]) {
        if (b.icon != null) assert.ok(b.icon in ICONS, `icon ${b.icon}`);
        if (b.alt != null) assert.ok(b.alt in ICONS, `alt ${b.alt}`);
    }
    assert.equal(Object.keys(ICONS).length, 15);
});

test('T4-angle：六組矩形 ≥3.5°、在貼圖內、不重疊', () => {
    const cases = [
        { vr: true, partCount: 1 }, { vr: true, partCount: 3 }, { vr: true, partCount: 4 },
        { vr: false, partCount: 1 }, { vr: false, partCount: 3 }, { vr: false, partCount: 4 },
    ];
    for (const c of cases) {
        const L = layout({ ...c, markFrac: 0.5 });
        const rs = rectsOf(L);
        for (const r of rs) {
            // 記號文字區高度門檻改 ≥2.0°；記號圈本身由 markRing 守 56px。
            const minH = r.id === 'mark' ? 2.0 : HIT_MIN_DEG;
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
    assert.equal(TRAY_CANVAS.w, 1088);
    assert.equal(TRAY_CANVAS.h, 320);
});

test('T4-hit：中心命中、縫／角 null、長標籤字級下限', () => {
    const L = layout({ vr: true, partCount: 3, markFrac: 0.5 });
    assert.ok(L.buttons.length >= 7, `buttons ${L.buttons.length}`);
    for (const b of L.buttons) {
        const cx = b.x + b.w / 2;
        const cy = b.y + b.h / 2;
        const px = uvToPx(L, { x: cx / L.size.w, y: 1 - cy / L.size.h });
        assert.equal(hitTray(L, px.x, px.y), b.id, b.id);
    }
    assert.equal(hitTray(L, 0, 0), null);
    assert.equal(hitTray(L, L.size.w - 1, L.size.h - 1), null);
    const p2 = L.buttons.find((b) => b.id === 'part:2');
    const center = L.buttons.find((b) => b.id === 'center');
    const gapX = (p2.x + p2.w + center.x) / 2;
    assert.equal(hitTray(L, gapX, p2.y + p2.h / 2), null);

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
            assert.equal(ringCx, edge.bar.x + 28);
            assert.equal(textCx, edge.bar.x + 34);
        } else {
            assert.equal(ringCx, edge.bar.x + edge.bar.w - 28);
            assert.equal(textCx, edge.bar.x + edge.bar.w - 34);
        }
        assert.equal(hitTray(edge, ringCx, barCy), 'mark');
        assert.equal(hitTray(edge, textCx, textCy), 'mark');
    }

    // 記號圈半寬 28、文字半寬 32：邊界兩側各一點
    const longMark = layout({ vr: true, partCount: 1, markFrac: 10 / 120 });
    assert.ok(longMark.mark && longMark.markRing);
    const barCy = longMark.bar.y + longMark.bar.h / 2;
    const markCx = longMark.mark.x + longMark.mark.w / 2;
    assert.equal(hitTray(longMark, markCx + 10, barCy), 'mark');
    assert.equal(hitTray(longMark, markCx + 35, barCy), 'bar');
    const textY = longMark.bar.y + longMark.bar.h / 2 + 6 + 20;
    assert.equal(hitTray(longMark, markCx + 20, textY), 'mark');
    assert.equal(hitTray(longMark, markCx + 40, textY), 'bar');

    const long = layout({
        vr: false, partCount: 1,
        labels: { ...LABELS, center: 'ABCDEFGH', swap: 'ABCDEFGH', curve: 'ABCDEFGH', proj180: 'ABCDEFGH', exit: 'ABCDEFGH' },
    });
    const capped = long.buttons.filter((x) => x.cap != null);
    assert.ok(capped.length > 0);
    for (const b of capped) {
        // 內寬 64、字 20：長標籤在下限溢出，字級不降到 20 以下
        assert.ok(b.capFontPx >= 20, `${b.id} font=${b.capFontPx}`);
        assert.equal(b.overflow, true, b.id);
    }
});

test('T3-F1 buttons fit and subtend 3.5 degrees', () => {
    for (const vr of [true, false]) for (const partCount of [1, 3, 4]) {
        const L = layout({ vr, partCount, features: { star: true, stills: true, similar: true } });
        for (const b of L.buttons) {
            // 獨立字面 1088／1.0，不拿被測常數當 oracle
            assert.ok(2 * Math.atan((b.w / 1088 * 1.0) / 2) * 180 / Math.PI >= 3.5);
            assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.w <= 1088 && b.y + b.h <= 320);
            for (const other of L.buttons) if (other !== b) assert.equal(overlaps(b, other), false);
        }
    }
});

test('T3-F2 input and feature buttons', () => {
    const ids = (opts) => layout(opts).buttons.map((b) => b.id);
    assert.ok(!ids({}).includes('play'));
    assert.ok(ids({ input: 'hand' }).includes('play'));
    assert.ok(!ids({}).includes('star'));
    const all = ids({ features: { star: true, stills: true, similar: true } });
    assert.deepEqual(all.slice(-4), ['star', 'stills', 'similar', 'exit']);
});

test('T3-F3 four parts and separators fit', () => {
    const L = layout({ partCount: 4, features: { star: true, stills: true, similar: true } });
    assert.ok(L.buttons.filter((b) => b.id.startsWith('part:')).every((b) => b.w === 80));
    assert.equal(L.dividers.length, 3);
    assert.ok(L.buttons.at(-1).x + L.buttons.at(-1).w <= 1088 - 36);
    const byId = Object.fromEntries(L.buttons.map((b) => [b.id, b]));
    const gap = (a, b) => byId[b].x - (byId[a].x + byId[a].w);
    // 獨立字面 24：SEP_W 被改大後若自動縮分隔，這三條會紅
    assert.equal(gap('part:3', 'center'), 24);
    assert.equal(gap('proj180', 'star'), 24);
    // exit 右對齊，鈕距含剩餘 8px（940→972）；分隔本體仍是 exit 左側 sep（divider 置中）
    assert.equal(2 * (byId.exit.x - L.dividers[2].x), 24);
});

// T3b：6～12 段數字鈕等寬縮窄，功能鈕／退出不重疊、不超出畫布
test('T3b: 1-12 parts no overlap, edge<=1088; <=5 w===80; >=6 equal and <80', () => {
    for (const vr of [true, false]) {
        for (let partCount = 1; partCount <= 12; partCount++) {
            const L = layout({
                vr, partCount, input: 'pad', rightGroup: ['exit'],
                features: { star: true, stills: true, similar: true },
            });
            for (let i = 0; i < L.buttons.length; i++) {
                for (let j = i + 1; j < L.buttons.length; j++) {
                    assert.equal(
                        overlaps(L.buttons[i], L.buttons[j]), false,
                        `vr=${vr} n=${partCount} ${L.buttons[i].id}/${L.buttons[j].id}`,
                    );
                }
            }
            for (const b of L.buttons) {
                assert.ok(
                    b.x + b.w <= 1088,
                    `vr=${vr} n=${partCount} ${b.id} right=${b.x + b.w}`,
                );
            }
            const parts = L.buttons.filter((b) => b.id.startsWith('part:'));
            if (partCount <= 1) {
                assert.equal(parts.length, 0, `vr=${vr} n=${partCount}`);
            } else if (partCount <= 5) {
                assert.ok(parts.every((b) => b.w === 80), `vr=${vr} n=${partCount} w`);
            } else {
                assert.equal(parts.length, partCount, `vr=${vr} n=${partCount}`);
                const w0 = parts[0].w;
                assert.ok(w0 < 80, `vr=${vr} n=${partCount} w0=${w0}`);
                assert.ok(parts.every((b) => b.w === w0), `vr=${vr} n=${partCount} equal`);
            }
        }
    }
    // hand／功能全關也不炸、不重疊
    for (const opts of [
        { input: 'hand', partCount: 8, features: { star: true, stills: true, similar: true } },
        { input: 'pad', partCount: 12, features: { star: false, stills: false, similar: false } },
    ]) {
        const L = layout(opts);
        for (let i = 0; i < L.buttons.length; i++) {
            for (let j = i + 1; j < L.buttons.length; j++) {
                assert.equal(overlaps(L.buttons[i], L.buttons[j]), false);
            }
            assert.ok(L.buttons[i].x + L.buttons[i].w <= 1088);
        }
    }
});
