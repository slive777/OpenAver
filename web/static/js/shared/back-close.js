// TASK-233e-T5: Android 返回手勢收燈箱最上層（CloseWatcher，無 Alpine 狀態）

export function installBackClose(host, env = window) {
    if (typeof env.CloseWatcher !== 'function' || !env.matchMedia?.('(pointer: coarse)')?.matches) {
        return () => {};
    }

    let watcher = null;

    function drop() {
        if (!watcher) return;
        const w = watcher;
        watcher = null;
        w.destroy();
    }

    function sync() {
        if (!host.lightboxOpen) { drop(); return; }
        if (watcher) return;
        const w = new env.CloseWatcher();
        watcher = w;
        w.onclose = () => {
            if (watcher !== w) return;
            watcher = null;
            host.handleKeydown({ key: 'Escape', target: env.document.body, preventDefault() {}, stopPropagation() {} });
            sync();   // 收完一層，燈箱還開著就再登記
        };
    }

    env.addEventListener('keydown', (e) => {
        if (e.key !== 'Escape' || !watcher) return;
        drop();
        env.setTimeout(sync, 0);
    }, true);   // capture：輸入框的 .stop 擋不住

    return sync;
}
