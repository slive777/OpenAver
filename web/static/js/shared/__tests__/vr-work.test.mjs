// TASK-224b-T8：星階級、女優標籤、fitLabel、正規化。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
    STILLS_MAX, SIMILAR_MAX,
    starTier, actressLabel, cardLabelLines, fitLabel,
    normalizeParts, normalizeSimilar,
} = await import('../vr/vr-work.js');

/** 形狀守衛用固定字寬表：CJK＝字級、拉丁＝0.6×字級（非真字型）。 */
function measure(text, fontPx) {
    let w = 0;
    for (const ch of text) w += /[\u0000-\u00ff]/.test(ch) ? fontPx * 0.6 : fontPx;
    return w;
}

test('star_and_actress_label：星色、女優名、標籤、正規化', () => {
    assert.equal(starTier(1), 'bronze');
    assert.equal(starTier(2), 'silver');
    assert.equal(starTier(3), 'gold');
    assert.equal(starTier(0), null);
    assert.equal(starTier(null), null);
    assert.equal(starTier(99), 'gold');

    assert.equal(actressLabel([]), '');
    assert.equal(actressLabel(['  三上悠亜  ']), '三上悠亜');
    assert.equal(actressLabel(['三上悠亜', '橋本ありな']), '三上悠亜+1');
    assert.equal(actressLabel(['A', 'B', 'C'], (n) => `＋${n}`), 'A＋2');
    assert.equal(actressLabel(['', null, '唯']), '唯');

    assert.deepEqual(cardLabelLines({ actresses: ['唯', '葵'], number: 'ABC-001' }), ['唯+1', 'ABC-001']);
    assert.deepEqual(cardLabelLines({ actresses: [], number: 'ABC-001' }), ['ABC-001']);
    assert.deepEqual(cardLabelLines({ actresses: ['唯'], number: '' }), ['唯']);

    const lines = cardLabelLines({ actresses: ['三上悠亜', '橋本', '葵'], number: 'SSIS-001' });
    for (const w of [287, 215]) {
        const fit = fitLabel(lines, w, measure);
        assert.ok(fit.fontPx >= 22, `fontPx ${fit.fontPx}`);
        for (const line of fit.lines) assert.ok(measure(line, fit.fontPx) <= w);
    }
    const long = fitLabel(['一二三四五六七八九十壹貳參肆伍陸柒捌玖拾超長名字'], 80, measure);
    assert.equal(long.fontPx, 22);
    assert.ok(long.lines[0].endsWith('…') && measure(long.lines[0], 22) <= 80);

    assert.equal(STILLS_MAX, 18);
    assert.equal(SIMILAR_MAX, 12);
    assert.deepEqual(normalizeParts(null), { parts: [], index: 0, videoId: null, userRating: 0, stills: [] });
    const parts = normalizeParts({
        parts: [{ url: '/a' }, { url: 1 }, { url: '/b' }],
        index: 9, video_id: 42, user_rating: 2,
        stills: ['s1', '', 's2', ...Array.from({ length: 20 }, (_, i) => `x${i}`)],
    });
    assert.deepEqual(parts.parts.map((p) => p.url), ['/a', '/b']);
    assert.equal(parts.index, 0);
    assert.equal(parts.videoId, 42);
    assert.equal(parts.userRating, 2);
    assert.equal(parts.stills.length, STILLS_MAX);
    assert.equal(normalizeParts({ parts: [{ url: '/a' }, { url: '/b' }], index: 1, video_id: 0 }).index, 1);

    assert.deepEqual(normalizeSimilar(null), { items: [] });
    const sim = normalizeSimilar({
        results: [
            {
                video_id: 1, path: '/p1', number: 'N1', title: 'T', cover_url: 'c',
                cover_full_url: 'cf', actresses: ['A', 2, 'B'], user_rating: 3,
                is_vr: true, auto_focal: '0.1,0.2', crop_mode: 'auto',
            },
            { video_id: 2, path: '', number: 'drop-no-path' },
            { video_id: 0, path: '/p3' },
            ...Array.from({ length: 15 }, (_, i) => ({ video_id: 10 + i, path: `/e${i}`, number: `E${i}` })),
        ],
    });
    assert.equal(sim.items.length, SIMILAR_MAX);
    assert.equal(sim.items[0].videoId, 1);
    assert.equal(sim.items[0].coverUrl, 'c');
    assert.equal(sim.items[0].coverFullUrl, 'cf');
    assert.deepEqual(sim.items[0].actresses, ['A', 'B']);
    assert.equal(sim.items[0].userRating, 3);
    assert.equal(sim.items[0].isVr, true);
    assert.deepEqual(sim.items[0].focal, { auto_focal: '0.1,0.2', crop_mode: 'auto' });
    assert.equal(sim.items[0].autoFocal, undefined);
    assert.ok(!('cropMode' in sim.items[0]));
    assert.deepEqual(
        normalizeSimilar({ results: [{ video_id: 9, path: '/p' }] }).items[0].focal,
        { auto_focal: '', crop_mode: '' },
    );
    assert.ok(sim.items.every((it) => it.path && it.videoId > 0));
});
