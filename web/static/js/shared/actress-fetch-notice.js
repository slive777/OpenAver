export function formatFetchNoticeReasons(t, notice) {
    if (!notice || typeof notice !== 'object' || !notice.sources || typeof notice.sources !== 'object' || Array.isArray(notice.sources) || typeof notice.card_created !== 'boolean') return null;
    const states = {
        unreachable: t('common.actress_fetch_notice.state.unreachable'),
        timeout: t('common.actress_fetch_notice.state.timeout'),
        not_found: t('common.actress_fetch_notice.state.not_found'),
    };
    const state = (name) => Object.hasOwn(states, notice.sources[name]) ? states[notice.sources[name]] : states.unreachable;
    return t('common.actress_fetch_notice.sources_line', {
        wiki: state('wiki'), xcity: state('xcity'), graphis: state('graphis'), avbase: state('avbase'),
    });
}

export function formatFetchNotice(t, notice, name) {
    const reasons = formatFetchNoticeReasons(t, notice);
    if (reasons === null) return null;
    const lines = [t('common.actress_fetch_notice.headline', { name }), reasons];
    if (notice.card_created) lines.push(t('common.actress_fetch_notice.hint'));
    return lines.join('\n');
}
