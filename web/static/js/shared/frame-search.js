/** Capture a frame from the same-origin video stream. */
export async function captureMidFrame(path, deps = {}) {
    const fetcher = deps.fetch || fetch;
    const schedule = deps.setTimeout || setTimeout;
    const cancel = deps.clearTimeout || clearTimeout;
    const url = '/api/gallery/video?path=' + encodeURIComponent(path);
    let timer;
    let res;
    try {
        res = await Promise.race([
            fetcher(url, { headers: { Range: 'bytes=0-0' } }),
            new Promise((_, reject) => { timer = schedule(() => reject(new Error('timeout')), 8000); }),
        ]);
    } catch {
        return { kind: 'unreadable' };
    } finally {
        cancel(timer);
    }
    if (res.status === 404) return { kind: 'unreadable' };
    if (res.status === 403) return { kind: 'unsupported' };
    if (!res.ok) return { kind: 'unreadable' };
    let video;
    let active = true;
    try {
        video = (deps.createVideo || (() => document.createElement('video')))();
        video.preload = 'metadata';
        video.muted = true;
        video.playsInline = true;
        video.hidden = true;
        const capture = new Promise((resolve, reject) => {
            video.onerror = () => reject(new Error('decode'));
            video.onloadedmetadata = () => {
                if (!Number.isFinite(video.duration) || video.duration <= 0 || !video.videoWidth || !video.videoHeight) {
                    reject(new Error('metadata'));
                    return;
                }
                video.currentTime = video.duration / 2;
            };
            const drawFrame = () => {
                if (!active) return;
                active = false;
                video.onloadeddata = null;
                video.oncanplay = null;
                try {
                    const canvas = (deps.createCanvas || (() => document.createElement('canvas')))();
                    const scale = Math.min(1, 1280 / Math.max(video.videoWidth, video.videoHeight));
                    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
                    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
                    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
                    canvas.toBlob((blob) => resolve(blob ? { kind: 'ok', blob } : { kind: 'unsupported' }), 'image/jpeg', 0.85);
                } catch (error) { reject(error); }
            };
            video.onseeked = () => {
                if (video.readyState >= 2) {
                    drawFrame();
                } else {
                    video.onloadeddata = drawFrame;
                    video.oncanplay = drawFrame;
                }
            };
            video.src = url;
        });
        return await Promise.race([capture, new Promise((_, reject) => { timer = schedule(() => reject(new Error('timeout')), 15000); })]);
    } catch {
        return { kind: 'unsupported' };
    } finally {
        cancel(timer);
        active = false;
        if (video) {
            video.onloadedmetadata = null;
            video.onseeked = null;
            video.onloadeddata = null;
            video.oncanplay = null;
            video.onerror = null;
            video.removeAttribute('src');
            video.load();
            video.remove();
        }
    }
}

export function interpretImageSearch(status, body) {
    if (status === 429) return { kind: 'rate_limited', retry_after: body?.retry_after };
    if (status === 413 || status === 415) return { kind: 'bad_image' };
    if (status < 200 || status >= 300 || !body?.candidates?.length) return { kind: 'avscan_unreachable' };
    const first = body.candidates[0];
    if (first.searchable !== true) return { kind: 'found_unsearchable', code: first.code };
    return { kind: 'found', number: first.number, clearHit: body.clear_hit, lead: body.lead };
}
