// Generated from evidence.ts by npm run contracts.
export function checkReport(value, expected, section, risk) {
    const r = value;
    const brief = readBrief(r, expected);
    const required = section === 'complete' ? ['architecture', 'graph', 'quality', 'risk', 'dependencies', 'languages', 'security', 'tests', 'performance', 'intelligence', 'evaluation'] : [section];
    if (r.schema_version !== 1 || r.section !== section || r.analysis?.revision?.commit_sha !== expected ||
        !Array.isArray(r.analysis.warnings) || !required.every(name => Object.hasOwn(r.sections, name) && r.sections[name] != null))
        throw Error('Incomplete report for this section. Open the current Arclyn server and regenerate the preview.');
    if (risk !== undefined && r.analysis.experimental != null && risk !== r.analysis.experimental)
        throw Error('ML settings differ from this revision. Reopen the matching snapshot.');
    return brief;
}
export function readBrief(value, expected) {
    const r = value, b = r?.brief;
    const rows = (x) => Array.isArray(x) && x.every(row => Array.isArray(row) && row.length === 2 && row.every(cell => typeof cell === 'string'));
    if (r?.snapshot !== expected || !b || !r.sections || typeof r.sections !== 'object' || Array.isArray(r.sections) ||
        ![b.title, b.repository, b.generated, b.summary, r.limitations].every(s => typeof s === 'string') ||
        !rows(b.metrics) || !Array.isArray(b.groups) || !b.groups.every(g => typeof g?.name === 'string' && rows(g.rows)))
        throw Error('Incomplete report. Check the active server and retry.');
    return b;
}
export function connectivity(nodes, edges) {
    const degree = new Map();
    for (const e of edges)
        for (const key of [e.source, e.target])
            degree.set(key, (degree.get(key) ?? 0) + 1);
    return nodes.map(node => ({ node, count: degree.get(node.id) ?? 0 })).filter(({ count }) => count > 0).sort((a, b) => b.count - a.count);
}
export function visibleLinks(ids, edges) {
    const pairs = new Map();
    for (const e of new Set(edges)) {
        if (!ids.has(e.source) || !ids.has(e.target))
            continue;
        const key = JSON.stringify([e.source, e.target]);
        const group = pairs.get(key) ?? { source: e.source, target: e.target, types: [] };
        group.types.push(e.type);
        pairs.set(key, group);
    }
    return Array.from(pairs.values());
}
export function optionalStatus(row) {
    return row?.state === 'unavailable' ? 'Optional · Unavailable' : row?.state === 'available' ? 'Available' : 'Optional · ' + (row?.state ?? 'not checked');
}
export function responseFacts(selection, m) {
    const route = m.method ?? 'No completed answer';
    return [['Selected model', selection.model], ['Selected routing', selection.routing], ['Retrieval', selection.retrieval],
        ['Effective route', route], ['Effective model', m.generation_model ?? 'No generator'], ['Turn retrieval', m.retrieval ?? '—']];
}
