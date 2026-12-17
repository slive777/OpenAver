// TASK-223-T5b：面板字級縮放與命中測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { buildRows, layoutRow, hitTest } = await import('../vr/vr-panel-layout.js');

test('T5b-panel-fit：長標籤縮字級不溢出、hitTest 中心命中 gap 不命中', () => {
    const labels = {
        seekM60: '-1 min', seekM10: '-10 s', play: 'Play', pause: 'Pause', replay: 'Replay',
        seekP10: '+10 s', seekP60: '+1 min',
        ab: 'A-B', abSetB: 'Set B', abCancel: 'Cancel A-B',
        more: 'Settings', leave: 'Leave',
        partPrev: 'Prev', partNext: 'Next',
        curveFlat: 'Flat', curveMild: 'Mild', curveCurve: 'Curved',
        sizeDown: 'Smaller', sizeUp: 'Larger', distIn: 'Closer', distOut: 'Farther',
        recenter: 'Center', swap: 'Swap eyes', tiltUp: 'Up', tiltDown: 'Down',
        projToggle: 'Flat/180',
    };
    const rows = buildRows({
        vr: true, paused: true, ended: false, abState: 'ab', more: true, multiPart: true, labels,
    });
    assert.ok(rows.main && rows.main.length >= 8, 'main row');
    assert.ok(rows.settings && rows.settings.length >= 4, 'settings row');
    const leave = rows.main.find((b) => b.id === 'leave');
    assert.ok(leave && leave.gapBefore > 0, 'leave gap');
    assert.ok(rows.main.some((b) => b.id === 'ab' && b.label === 'Cancel A-B'));
    assert.ok(rows.settings.some((b) => b.id === 'swap' && b.label === 'Swap eyes'));

    // 假 measureText：字元數×字級；窄寬＋最長 en/ja 必觸發縮字
    const measureText = (label, fontPx) => String(label).length * fontPx;
    const longBtns = [
        { id: 'swap', label: 'Swap eyes', on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'swap_ja', label: '左右の目を入れ替え', on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'ab', label: 'Cancel A-B', on: true, widthRatio: 1.2, gapBefore: 0 },
        { id: 'leave', label: 'Leave', on: false, widthRatio: 0.9, gapBefore: 30 },
    ];
    // width 夠 minFont 放下最長標籤，但 fontPx=32 必超寬→觸發縮字（守假綠）
    const pad = 8, fontPx = 32, minFontPx = 10, gap = 8;
    const rects = layoutRow(longBtns, {
        x: 40, y: 100, width: 520, height: 80, gap, fontPx, minFontPx, padding: pad, measureText,
    });
    assert.equal(rects.length, 4);
    let shrunk = false;
    for (const r of rects) {
        assert.equal(r.overflow, false, r.id);
        assert.ok(measureText(longBtns.find((b) => b.id === r.id).label, r.fontPx) <= r.w - 2 * pad, r.id);
        if (r.fontPx < fontPx) shrunk = true;
        const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
        assert.equal(hitTest(rects, cx, cy), r.id, `hit ${r.id}`);
    }
    assert.ok(shrunk, 'must shrink font for long labels');
    // gap 區間不命中（leave 前 gapBefore）
    const leaveR = rects.find((r) => r.id === 'leave');
    const prev = rects[rects.indexOf(leaveR) - 1];
    const gapX = prev.x + prev.w + 2;
    assert.equal(hitTest(rects, gapX, leaveR.y + 10), null);
});
