export function subtree(model, name) {
    const bone = model.groups.find(g => g.name === name);
    const cubes = [];
    function collect(nodes, include) {
        for (const item of nodes) {
            if (typeof item !== 'string') collect(item.children, include || item.uuid === bone.uuid);
            else if (include) cubes.push(item);
        }
    }
    if (bone) collect(model.outliner, false);
    if (!cubes.length) throw new Error('Unknown or empty bone: ' + name);
    return cubes;
}

export function boundary(clip) {
    if (clip.loop !== 'loop') return null;
    const tolerance = 0.00001;
    const slopes = {};
    let interval = clip.length;
    for (const track of Object.values(clip.animators)) {
        for (const channel of new Set(track.keyframes.map(k => k.channel))) {
            const keys = track.keyframes.filter(k => k.channel === channel);
            const start = keys[0].time === 0 ? keys[1] : keys[0];
            const end = keys.at(-1).time === clip.length ? keys.at(-2) : keys.at(-1);
            if (start) interval = Math.min(interval, start.time);
            if (end) interval = Math.min(interval, clip.length - end.time);
            for (const axis of ['x', 'y', 'z']) {
                function slope(a, b) {
                    return (b.data_points[0][axis] - a.data_points[0][axis]) / (b.time - a.time);
                }
                const after = keys.length > 1 && keys[0].time === 0 ? slope(keys[0], keys[1]) : 0;
                const before = keys.length > 1 && keys.at(-1).time === clip.length ? slope(keys.at(-2), keys.at(-1)) : 0;
                const jump = Math.abs(after - before);
                if (!slopes[channel] || slopes[channel].jump < jump) {
                    slopes[channel] = {bone: track.name, axis, before, after, jump};
                }
            }
        }
    }
    const step = Math.min(0.002, interval / 3);
    if (step <= 0.001) throw new Error('Loop keys too close to probe: ' + clip.name);
    return {step, tolerance, slopes, ok: Object.values(slopes).every(s => s.jump <= tolerance)};
}

export function collisions(model, baseline, scan, maxGrowth) {
    const names = new Map(model.elements.map(c => [c.uuid, c.name]));
    const rows = new Map();
    for (const {a, b, peak} of baseline.pairs) {
        rows.set(a + ':' + b, {a, b, rest: peak, first: null, time: null, peak: 0, samples: 0});
    }
    for (const item of scan.pairs) {
        const key = item.a + ':' + item.b;
        rows.set(key, {...(rows.get(key) ?? {rest: 0}), ...item});
    }
    const pairs = Array.from(rows.values(), row => ({
        ...row, name_a: names.get(row.a), name_b: names.get(row.b),
        growth: Math.max(0, row.peak - row.rest), new: row.rest === 0
    })).sort((a, b) => b.growth - a.growth);
    const added = pairs.filter(p => p.new);
    const growth = pairs.find(p => !p.new)?.growth ?? 0;
    return {pairs, summary: {epsilon: scan.epsilon, candidates: scan.candidates, rest_pairs: baseline.pairs.length,
        new_pairs: added.length, deepest_new: added[0] ?? null, max_existing_growth: growth,
        growth_limit: maxGrowth, ok: !added.length && (maxGrowth === null || growth <= maxGrowth + scan.epsilon)}};
}
