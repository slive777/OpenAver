document.addEventListener('DOMContentLoaded', () => {
    const video = document.getElementById('oa-player');
    if (!video) return;
    const partsRaw = video.dataset.parts;
    if (!partsRaw) return;

    let parts;
    try {
        parts = JSON.parse(partsRaw);
    } catch {
        return;
    }
    if (!Array.isArray(parts) || parts.length < 2) return;

    let subs;
    if (video.dataset.subtitles) {
        try {
            subs = JSON.parse(video.dataset.subtitles);
        } catch {
            return;
        }
    }
    let selection = null;

    const labelTemplate = video.dataset.partLabelTemplate ?? '';
    const labelEl = document.getElementById('oa-player-progress');
    let currentIndex = 0;  // FE-JS-01：0 是合法索引，下面全用 ?? / === undefined，不用 ||

    function renderLabel() {
        if (!labelEl) return;
        labelEl.textContent = labelTemplate
            .replace('{current}', String(currentIndex + 1))
            .replace('{total}', String(parts.length));
    }

    function replaceTracks() {
        const tracks = Array.from(video.textTracks);
        const userClosed = tracks.length > 0 && tracks.every(track => track.mode !== 'showing');
        if (userClosed) selection = false;
        else if (tracks.length > 0) selection = tracks.find(track => track.mode === 'showing').label;
        video.querySelectorAll('track').forEach(track => track.remove());
        const entries = subs[currentIndex] ?? [];
        const selected = selection === false ? null :
            (entries.find(entry => entry.l === selection) ?? entries.find(entry => entry.d));
        entries.forEach(entry => {
            const track = document.createElement('track');
            track.kind = 'subtitles';
            track.label = entry.l;
            track.src = entry.u;
            if (entry === selected) track.default = true;
            video.appendChild(track);
        });
        video.addEventListener('loadedmetadata', () => {
            Array.from(video.textTracks).forEach(track => {
                track.mode = selected && track.label === selected.l ? 'showing' : 'disabled';
            });
        }, { once: true });
    }

    video.addEventListener('ended', () => {
        const nextIndex = currentIndex + 1;
        if (nextIndex >= parts.length) return;  // 最後一段播完，停止
        currentIndex = nextIndex;
        if (subs) replaceTracks();
        video.src = parts[currentIndex];
        video.load();
        const p = video.play();
        if (p && typeof p.catch === 'function') p.catch(() => {});
        renderLabel();
    });

    renderLabel();  // 初始「第 1／N 段」
});
