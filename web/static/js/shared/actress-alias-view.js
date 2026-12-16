export function aliasView(group, name) {
    if (!group) return [];
    const members = [...new Set([group.primary_name, ...group.aliases])];
    return members.filter(n => n !== name);
}
