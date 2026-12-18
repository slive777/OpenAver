// TASK-223-T5a：VR 能力偵測純函式（參數注入，零全域）。
// CD-223-7：僅 https ∧ isSecure===true ∧ immersive-vr 嚴格 true → true；其餘 false。
// 條件由便宜到貴短路：非 https／非安全時不得呼叫 isSessionSupported。
// 不認 UA；呼叫端不必 try/catch（reject／throw 一律吞成 false）。
// 本檔不含動態載入；預載 three／player 由後續 T6 的 vrDetect 在拿到 true 後做。

export async function detectVrSupport({ location, xr, isSecure } = {}) {
    // 1) 協定：缺 location 或非 https → 直接否
    if (!location || location.protocol !== 'https:') return false;
    // 2) 安全環境旗標必須嚴格 true（https 但非安全仍否）
    if (isSecure !== true) return false;
    // 3) xr 缺／無 isSessionSupported → 否（桌面殼、一般瀏覽器常見）
    if (!xr || typeof xr.isSessionSupported !== 'function') return false;
    // 4) 問瀏覽器；非嚴格 true（含 'yes'）與 reject／throw 皆否
    try {
        const supported = await xr.isSessionSupported('immersive-vr');
        return supported === true;
    } catch {
        return false;
    }
}
