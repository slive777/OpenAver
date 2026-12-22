import { versionsOf } from './work-versions.js';

function pathsOf(work) {
    const paths = new Set();
    for (const version of versionsOf(work)) {
        if (version.path && !version.path.startsWith('actress:')) paths.add(version.path);
        if ((version.part_tokens || []).length >= 2) {
            for (const path of version.member_paths || []) if (path) paths.add(path);
        }
    }
    return paths;
}

export function recordWall(list, prevCells) {
    const entries = list.map(pathsOf).filter(paths => paths.size);
    const owners = new Map();
    entries.forEach((paths, i) => { for (const path of paths) owners.set(path, i); });
    for (const cell of prevCells || []) {
        let owner;
        for (const path of cell) {
            if (owners.has(path) && (owner === undefined || owners.get(path) < owner)) owner = owners.get(path);
        }
        if (owner === undefined) continue;
        for (const path of cell) if (!owners.has(path)) entries[owner].add(path);
    }
    return entries.map(paths => [...paths]);
}

export function linkRepath(cells, fromPath, toPath) {
    if (!cells || !toPath) return;
    for (const cell of cells) {
        if (cell.includes(fromPath)) {
            if (!cell.includes(toPath)) cell.push(toPath);
            return;
        }
    }
}

export function arrangeWall(works, cells, { changedPath, compare }) {
    const cellByPath = new Map();
    cells.forEach((cell, i) => { for (const path of cell) if (!cellByPath.has(path)) cellByPath.set(path, i); });
    const heroes = [], entries = [];
    for (const work of works) {
        if (work.path && work.path.startsWith('actress:')) { heroes.push(work); continue; }
        const paths = pathsOf(work), hits = new Set();
        for (const path of paths) if (cellByPath.has(path)) hits.add(cellByPath.get(path));
        entries.push({ work, paths, hits });
    }
    const owners = new Map(), splits = new Map(), fresh = [];
    const changedCell = cellByPath.get(changedPath);
    if (changedCell !== undefined) {
        for (const entry of entries) {
            if (entry.paths.has(changedPath)) { owners.set(changedCell, entry); entry.assigned = true; break; }
        }
    }
    for (const entry of entries) {
        if (entry.assigned) continue;
        let available, first;
        for (const hit of entry.hits) {
            if (first === undefined || hit < first) first = hit;
            if (!owners.has(hit) && (available === undefined || hit < available)) available = hit;
        }
        if (available !== undefined) owners.set(available, entry);
        else if (first !== undefined) {
            const hit = first;
            if (!splits.has(hit)) splits.set(hit, []);
            splits.get(hit).push(entry.work);
        } else fresh.push(entry.work);
    }
    const existing = [];
    cells.forEach((_cell, i) => {
        if (owners.has(i)) existing.push(owners.get(i).work, ...(splits.get(i) || []));
    });
    if (!compare) return [...heroes, ...existing, ...fresh];
    const sorted = existing.slice().sort(compare);
    const buckets = new Map();
    for (const work of fresh) {
        let lo = 0, hi = sorted.length;
        while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (compare(sorted[mid], work) < 0) lo = mid + 1; else hi = mid;
        }
        if (!buckets.has(lo)) buckets.set(lo, []);
        buckets.get(lo).push(work);
    }
    const result = [...heroes];
    for (let i = 0; i <= existing.length; i++) {
        if (buckets.has(i)) result.push(...buckets.get(i).sort(compare));
        if (i < existing.length) result.push(existing[i]);
    }
    return result;
}
