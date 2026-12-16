import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatFetchNotice, formatFetchNoticeReasons } from '../actress-fetch-notice.js';

test('test_format_fetch_notice_lines', () => {
    const t = (key, params = {}) => {
        const values = {
            'common.actress_fetch_notice.headline': `找不到 ${params.name}`,
            'common.actress_fetch_notice.sources_line': `${params.wiki}|${params.xcity}|${params.graphis}|${params.avbase}`,
            'common.actress_fetch_notice.hint': '編輯資料',
            'common.actress_fetch_notice.state.unreachable': '連不到',
            'common.actress_fetch_notice.state.timeout': '逾時',
            'common.actress_fetch_notice.state.not_found': '查無',
        };
        return values[key];
    };
    const notice = { sources: { wiki: 'timeout', xcity: 'not_found', graphis: 'other', avbase: 'unreachable' }, card_created: true };
    const reasons = '逾時|查無|連不到|連不到';
    assert.equal(formatFetchNotice(t, notice, '名字'), `找不到 名字\n${reasons}\n編輯資料`);
    assert.equal(formatFetchNoticeReasons(t, notice), reasons);
    assert.equal(formatFetchNotice(t, { ...notice, card_created: false }, '名字'), `找不到 名字\n${reasons}`);
    assert.equal(formatFetchNotice(t, null, '名字'), null);
});
