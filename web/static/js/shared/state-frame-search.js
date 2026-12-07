import { captureMidFrame, interpretImageSearch } from './frame-search.js';

export function frameSearchState(deps = {}) {
    const capture = deps.capture || captureMidFrame;
    const fetcher = deps.fetch || ((...args) => fetch(...args));
    const urls = deps.url || URL;
    return {
        frameSearchBusy: false,
        _frameSearchGen: 0,
        frameSearchOnClose() {
            this._frameSearchGen++;
            if (this.rescrapeFrame?.imageUrl) urls.revokeObjectURL(this.rescrapeFrame.imageUrl);
            this.rescrapeFrame = null;
        },
        async frameSearchRun(video, { origin }) {
            if (this.frameSearchBusy) return null;
            this.frameSearchBusy = true;
            const snapshot = { ...video };
            const gen = ++this._frameSearchGen;
            if (this.rescrapeFrame?.imageUrl) urls.revokeObjectURL(this.rescrapeFrame.imageUrl);
            this.rescrapeFrame = null;
            try {
                const frame = await capture(snapshot.path);
                if (gen !== this._frameSearchGen) return null;
                let result = frame;
                let imageStatus = 0;
                if (frame.kind === 'ok') {
                    const form = new FormData();
                    form.append('file', frame.blob, 'frame.jpg');
                    if (gen !== this._frameSearchGen) return null;
                    try {
                        const response = await fetcher('/api/image-search', { method: 'POST', body: form });
                        if (gen !== this._frameSearchGen) return null;
                        imageStatus = response.status;
                        const body = await response.json();
                        if (gen !== this._frameSearchGen) return null;
                        result = interpretImageSearch(response.status, body);
                    } catch {
                        if (gen !== this._frameSearchGen) return null;
                        result = { kind: 'avscan_unreachable' };
                    }
                }
                if (result.kind === 'found' || result.kind === 'found_unsearchable') {
                    if (origin === 'modal' && (this.rescrapeStep === 'preview' || this.rescrapeLoadingSource != null)) return result;
                    if (origin === 'magnifier' && this.rescrapeOpen) return result;
                    if (origin === 'magnifier') this.openRescrape(snapshot, 'lightbox');
                    const number = result.kind === 'found' ? result.number : result.code;
                    if (result.kind === 'found') {
                        this.rescrapeFrame = { origin, imageUrl: urls.createObjectURL(frame.blob), number, clearHit: result.clearHit };
                        this.rescrapePreserveTitle = false;
                    }
                    this.rescrapeNumber = number;
                    if (result.kind === 'found_unsearchable' || (origin === 'magnifier' && number?.toLowerCase() === snapshot.number?.toLowerCase())) {
                        this.rescrapeNotFound = true;
                    } else {
                        await this.rescrapeWithSource('auto');
                    }
                    return result;
                }
                const keys = { unreadable: 'showcase.frame_search.unreadable', unsupported: 'showcase.frame_search.unsupported', rate_limited: 'search.image.rate_limited', avscan_unreachable: 'search.image.unreachable', bad_image: imageStatus === 413 ? 'search.image.too_large' : 'search.image.unsupported' };
                const seconds = Math.max(1, Math.ceil(Number(result.retry_after) || 5));
                this.showToast(window.t(keys[result.kind], { seconds }), result.kind === 'rate_limited' ? 'warning' : 'error');
                return result;
            } finally {
                this.frameSearchBusy = false;
            }
        },
    };
}
