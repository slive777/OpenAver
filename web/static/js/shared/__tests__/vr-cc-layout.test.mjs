// TASK-225b-T4：含 cc 鈕時的托盤版面守衛。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { layoutTray } from '../vr/vr-tray-layout.js';

const measureText = (text, fontPx) => text.length * fontPx * 0.6;
const LABELS = {
    center: 'Center', swap: 'Swap', curve: 'Curve', proj180: '180°', exit: 'Exit',
    help: 'help text here', number: 'ABC-001',
    star: 'Star', stills: 'Stills', similar: 'Similar', cc: '字幕',
};

function overlaps(a, b) {
    return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

test('225b-T4-C2 layout guard with cc', () => {
    for (const vr of [true, false]) {
        for (const partCount of [1, 2, 3, 4]) {
            const L = layoutTray({
                vr, partCount, markFrac: null, rightGroup: ['exit'],
                labels: LABELS, measureText,
                features: { star: true, stills: true, similar: true, cc: true },
            });
            const cc = L.buttons.find((b) => b.id === 'cc');
            assert.ok(cc, `vr=${vr} n=${partCount} missing cc`);
            assert.ok(2 * Math.atan((cc.w / 1088 * 1.0) / 2) * 180 / Math.PI >= 3.5);
            for (const b of L.buttons) {
                assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.w <= 1088 && b.y + b.h <= 320);
                for (const other of L.buttons) {
                    if (other !== b) assert.equal(overlaps(b, other), false, `${b.id}/${other.id}`);
                }
            }
            const parts = L.buttons.filter((b) => b.id.startsWith('part:'));
            if (partCount >= 2 && partCount <= 3) {
                assert.ok(parts.every((b) => b.w === 80), `vr=${vr} n=${partCount}`);
            } else if (partCount === 4) {
                assert.ok(parts.every((b) => b.w === 63), `vr=${vr} n=4`);
            }
        }
    }
});
