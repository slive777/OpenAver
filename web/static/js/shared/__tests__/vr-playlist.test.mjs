// TASK-223-T5b：分集接續／邊界與 A-B 三段式。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { onEnded, step, createAbLoop } = await import('../vr/vr-playlist.js');

test('T5b-playlist-ab：onEnded 接續／停、邊界不動、A-B 三段與取消', () => {
    assert.deepEqual(onEnded({ index: 0, count: 2 }), { action: 'next', index: 1 });
    assert.deepEqual(onEnded({ index: 1, count: 2 }), { action: 'stop', summon: true });
    assert.deepEqual(onEnded({ index: 0, count: 1 }), { action: 'stop', summon: true });

    assert.equal(step(0, 3, -1), 0);
    assert.equal(step(2, 3, 1), 2);
    assert.equal(step(1, 3, 1), 2);
    assert.equal(step(1, 3, -1), 0);

    const ab = createAbLoop();
    assert.equal(ab.state(), 'none');
    assert.equal(ab.press(10), null);
    assert.equal(ab.state(), 'a');
    const setB = ab.press(15);
    assert.equal(ab.state(), 'ab');
    assert.deepEqual(setB, { seekTo: 10 });
    assert.deepEqual(ab.onTime(15), { seekTo: 10 });
    assert.equal(ab.onTime(12), null);
    assert.equal(ab.press(16), null); // 第三次取消
    assert.equal(ab.state(), 'none');
    assert.equal(ab.onTime(20), null);

    const ab2 = createAbLoop();
    ab2.press(5);
    ab2.press(10); // set B
    ab2.onManualSeek(11); // 超過 B → 取消
    assert.equal(ab2.state(), 'none');
    assert.equal(ab2.onTime(12), null);

    let seg = 'p1'; const ab3 = createAbLoop(() => seg);
    ab3.press(100); seg = 'p2';
    assert.equal(ab3.state(), 'none');
    assert.equal(ab3.press(300), null);
    assert.deepEqual(ab3.press(320), { seekTo: 300 });
    seg = 'p3'; assert.equal(ab3.onTime(999), null);

    const ab4 = createAbLoop();
    ab4.press(1);
    // currentTime 不夠遠 → 改設 A
    assert.equal(ab4.press(1.5), null);
    const late = ab4.press(5);
    assert.deepEqual(late, { seekTo: 1.5 });
});
