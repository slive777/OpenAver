import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
    SUB_MEMORY_KEY,
    parseVtt,
    indexCues,
    cuesAt,
    normalizeSubMemory,
    chooseSubtitle,
    memoryAfterClick,
    sanitizeScale,
} from '../vr/vr-subtitle-cues.js';

describe('vr-subtitle-cues', () => {
    it('225b-T3-C1 parseVtt and cue lookup', () => {
        assert.equal(SUB_MEMORY_KEY, 'oa-vr-sub');

        assert.deepEqual(parseVtt(''), []);
        assert.deepEqual(parseVtt('WEBVTT\n\nnot-a-timestamp\nbad block\n\n00:00:02.000 --> 00:00:02.000\nzero'), []);

        const vtt = [
            'WEBVTT',
            '',
            '00:00:05.000 --> 00:00:07.000',
            'later',
            '',
            '00:00:01.000 --> 00:00:04.000',
            'first &amp;lt;tag&amp;gt; &lt;raw&gt;',
            'line 2',
            '',
            '00:00:02.000 --> 00:00:06.000',
            'overlap',
            '',
            '00:00:03.000 --> 00:00:03.500',
            '',
            '00:00:08.000 --> 00:00:07.000',
            'reversed',
        ].join('\r\n');

        const cues = parseVtt(vtt);
        assert.equal(cues.length, 3);
        assert.deepEqual(cues.map((c) => c.i), [0, 1, 2]);
        assert.equal(cues[0].text, 'first &lt;tag&gt; <raw&gt;\nline 2');
        assert.equal(cues[1].text, 'overlap');
        assert.equal(cues[2].text, 'later');

        const idx = indexCues(cues);
        assert.deepEqual(cuesAt(idx, 0.5).map((c) => c.i), []);
        assert.deepEqual(cuesAt(idx, 2.5).map((c) => c.i), [0, 1]);
        assert.deepEqual(cuesAt(idx, 5.5).map((c) => c.i), [1, 2]);
        assert.deepEqual(cuesAt(idx, 1.5).map((c) => c.i), [0]);
        assert.deepEqual(cuesAt(idx, 7.0).map((c) => c.i), []);

        assert.deepEqual(normalizeSubMemory(null), { on: true, kind: null });
        assert.deepEqual(normalizeSubMemory({ on: 'no', kind: 123 }), { on: true, kind: null });
        assert.deepEqual(normalizeSubMemory({ on: false, kind: '.zh' }), { on: false, kind: '.zh' });

        const items = [
            { label: '.en', url: '/en', default: false },
            { label: '.zh', url: '/zh', default: true },
            { label: '.ja', url: '/ja', default: false },
        ];
        assert.equal(chooseSubtitle([], '.en'), null);
        assert.equal(chooseSubtitle(items, '.ja')?.label, '.ja');
        assert.equal(chooseSubtitle(items, '.missing')?.label, '.zh');
        assert.equal(chooseSubtitle([{ label: '.a', url: '/a' }], '.missing')?.label, '.a');

        assert.deepEqual(memoryAfterClick({ on: true, kind: '.zh' }, { type: 'toggle' }), { on: false, kind: '.zh' });
        assert.deepEqual(memoryAfterClick({ on: true, kind: '.zh' }, { type: 'off' }), { on: false, kind: '.zh' });
        assert.deepEqual(memoryAfterClick({ on: false, kind: '.zh' }, { type: 'select', label: '.en' }), { on: true, kind: '.en' });

        assert.equal(sanitizeScale(1.5), 1.5);
        assert.equal(sanitizeScale(0.4), 1);
        assert.equal(sanitizeScale(2.5), 1);
        assert.equal(sanitizeScale(NaN), 1);
        assert.equal(sanitizeScale('1.2'), 1);
    });
});
