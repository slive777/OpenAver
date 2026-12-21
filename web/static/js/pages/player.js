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

    const container = document.getElementById('oa-player-parts');
    if (!container) return;
    const buttons = Array.from(container.querySelectorAll('.oa-part'));
    const hints = ['video-error-hint-network', 'video-error-hint-format']
        .map(id => document.getElementById(id));
    const labelTemplate = video.dataset.partLabelTemplate ?? '';

    let currentIndex = 0;  // FE-JS-01：0 是合法索引，全用 === / ??，不用 || / !i
    let selection = null;
    let settled = video.readyState >= 1;
    let applyPending = false;
    let pendingSelected = null;
    let activeUntil = 0;
    let fadeTimer = null;
    let hoverBtn = null;
    let suppressNextClick = false;

    function isVisible() {
        return video.paused || video.ended || !!video.error
            || performance.now() < activeUntil || hoverBtn !== null
            || container.querySelector('.oa-part:focus-visible') !== null;
    }

    function refresh() {
        container.classList.toggle('is-faded', !isVisible());
    }

    function bump() {
        activeUntil = performance.now() + 3000;
        clearTimeout(fadeTimer);
        fadeTimer = setTimeout(refresh, 3050);
        refresh();
    }

    function readSelection() {
        const tracks = Array.from(video.textTracks);
        if (tracks.length === 0) return;
        const showing = tracks.find(t => t.mode === 'showing');
        selection = showing ? showing.label : false;
    }

    function swapTracks(i) {
        video.querySelectorAll('track').forEach(track => track.remove());
        const entries = subs[i] ?? [];
        pendingSelected = (selection === false) ? null :
            (entries.find(e => e.l === selection) ?? entries.find(e => e.d) ?? null);
        applyPending = true;
        entries.forEach(entry => {
            const track = document.createElement('track');
            track.kind = 'subtitles';
            track.label = entry.l;
            track.src = entry.u;
            if (entry === pendingSelected) track.default = true;
            video.appendChild(track);
        });
    }

    function setActive(i) {
        buttons.forEach((btn, idx) => {
            const active = idx === i;
            btn.classList.toggle('is-active', active);
            if (active) btn.setAttribute('aria-current', 'true');
            else btn.removeAttribute('aria-current');
        });
        if (labelTemplate) {
            container.setAttribute(
                'aria-label',
                labelTemplate
                    .replace('{current}', String(i + 1))
                    .replace('{total}', String(parts.length)),
            );
        }
    }

    function go(i) {
        if (!Number.isInteger(i) || i < 0 || i >= parts.length) return;
        if (i === currentIndex && !video.ended && !video.error) return;
        if (subs && settled) readSelection();
        currentIndex = i;
        settled = false;
        video.style.display = '';
        hints.forEach(el => { if (el) el.style.display = 'none'; });
        if (subs) swapTracks(i);
        video.src = parts[i];
        video.load();
        const p = video.play();
        if (p && typeof p.catch === 'function') p.catch(() => {});
        setActive(i);
        bump();
    }

    ['play', 'playing', 'pause', 'ended', 'error'].forEach(type => {
        video.addEventListener(type, refresh);
    });

    video.addEventListener('ended', () => {
        const next = currentIndex + 1;
        if (next < parts.length) go(next);
    });

    video.addEventListener('loadedmetadata', () => {
        settled = true;
        if (!applyPending) return;
        applyPending = false;
        Array.from(video.textTracks).forEach(track => {
            track.mode = (pendingSelected && track.label === pendingSelected.l) ? 'showing' : 'disabled';
        });
    });

    document.addEventListener('pointerdown', () => {
        suppressNextClick = container.classList.contains('is-faded');
        bump();
    }, true);
    document.addEventListener('pointermove', bump, { capture: true, passive: true });
    document.addEventListener('keydown', () => {
        suppressNextClick = false;
    }, true);
    document.addEventListener('keyup', refresh, true);
    document.addEventListener('click', e => {
        const eat = suppressNextClick;
        suppressNextClick = false;
        if (eat && e.target instanceof Element && e.target.closest('.oa-part')) {
            e.stopPropagation();
            e.preventDefault();
        }
    }, true);

    buttons.forEach(btn => {
        btn.addEventListener('pointerenter', e => {
            if (e.pointerType !== 'mouse') return;
            hoverBtn = btn;
            refresh();
        });
        btn.addEventListener('pointerleave', () => {
            if (hoverBtn === btn) hoverBtn = null;
            bump();
        });
    });

    container.addEventListener('focusin', refresh);
    container.addEventListener('focusout', bump);
    container.addEventListener('click', e => {
        const b = e.target.closest('.oa-part');
        if (!b) return;
        go(Number(b.dataset.i));
        if (e.detail > 0) video.focus({ preventScroll: true });
    });

    bump();
});
