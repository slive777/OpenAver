const MEDIA_SERVERS = ['jellyfin', 'emby', 'kodi'];

export function strmMappingVisible(externalManager, directories) {
    if (!MEDIA_SERVERS.includes(externalManager)) return false;
    if (!Array.isArray(directories)) return false;
    return directories.some((d) => d && d.readonly === true);
}
