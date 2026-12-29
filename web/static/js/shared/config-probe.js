export async function probeConfigReadable(timeoutMs = 8000) {
    try {
        const resp = await fetch('/api/config', { signal: AbortSignal.timeout(timeoutMs) });
        const result = await resp.json();
        return result.success === true;
    } catch {
        return false;
    }
}
