/** 最後有效資料夾層必須含番號，與後端的前三層規則一致。 */
function lastLayerHasNum(folderLayers) {
    if (!Array.isArray(folderLayers)) return false;
    const firstThree = folderLayers.slice(0, 3);
    if (firstThree.some((layer) => typeof layer !== 'string')) return false;
    const effective = firstThree.map((layer) => layer.trim()).filter(Boolean);
    if (!effective.length) return false;
    return effective[effective.length - 1].includes('{num}');
}

export function actorAvatarsRowState(externalManager, createFolder, folderLayers) {
    if (!createFolder) return 'hidden';
    if (externalManager === 'jellyfin') return 'disabled';
    if (externalManager === 'kodi') return 'enabled';
    if (externalManager === 'emby') return lastLayerHasNum(folderLayers) ? 'enabled' : 'layer_hint';
    return 'hidden';
}
