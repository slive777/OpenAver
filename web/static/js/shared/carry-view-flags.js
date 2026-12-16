export function carryViewFlags(oldList, newList, keyOf, urlOf, [reqKey, loadedKey, errKey]) {
    const oldByKey = new Map(oldList.map(item => [keyOf(item), item]));
    for (const item of newList) {
        const old = oldByKey.get(keyOf(item));
        if (!old) continue;
        item[reqKey] = old[reqKey];
        if (urlOf(old) === urlOf(item)) {
            item[loadedKey] = old[loadedKey];
            if (errKey) item[errKey] = old[errKey];
        }
    }
}
