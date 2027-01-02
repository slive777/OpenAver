import { versionsOf, sortSource, workMtime } from './work-versions.js';
import { seededRank } from '@/shared/place-memory.js';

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

function sortKey(work, sort, seed) {
    if (sort === 'random') return seededRank(seed, sortSource(work).path);
    if (sort === 'mdate') return workMtime(work);
    const s = sortSource(work);
    switch (sort) {
        case 'title': return s.title || '';
        case 'actor': return s.actresses || '';
        case 'num': return s.number || '';
        case 'maker': return s.maker || '';
        case 'date': return s.release_date || '';
        case 'size': return s.size || 0;
        default: return s.path || '';
    }
}

export function wallSorter(sort, order, seed) {
    const dir = order === 'asc' ? 1 : -1;
    const isRandom = sort === 'random';
    const isHero = (work) => !!(work.path && work.path.indexOf('actress:') === 0);
    const compareValues = (aHero, va, bHero, vb) => {
        if (aHero && !bHero) return -1;
        if (!aHero && bHero) return 1;
        if (isRandom) return va - vb;
        if (va < vb) return -dir;
        if (va > vb) return dir;
        return 0; // 同值維持原先後
    };
    let keys = null;
    const keyOf = (work) => {
        if (!keys) keys = new Map();
        if (keys.has(work)) return keys.get(work);
        const v = sortKey(work, sort, seed);
        keys.set(work, v);
        return v;
    };
    const compare = (a, b) => compareValues(isHero(a), keyOf(a), isHero(b), keyOf(b));
    return {
        compare,
        sort(list) {
            const len = list.length;
            const packed = new Array(len);
            for (let i = 0; i < len; i++) {
                const work = list[i];
                packed[i] = { work, hero: isHero(work), key: sortKey(work, sort, seed) };
            }
            packed.sort((a, b) => compareValues(a.hero, a.key, b.hero, b.key));
            for (let i = 0; i < len; i++) list[i] = packed[i].work;
            return list;
        },
    };
}
