import {contactSheet} from './locator.mjs';
import {sample} from './native.mjs';

export const clearance = 0.003;

export function validateTrim(model, edges, args) {
    if (!args.trim || !model.elements.some(c => c.uuid === args.trim)) throw new Error('Unknown trim UUID');
    if (args.subject.length) throw new Error('Trim requires the full model');
    if (!Number.isFinite(args.limit) || args.limit <= 0) throw new Error('Set a positive --limit');
    if (edges?.seams.some(s => s.a === args.trim || s.b === args.trim)) throw new Error('Protected seam cube');
}

export function propose(cube, issues, limit) {
    if (!issues.length || issues.some(p => p.a !== cube.uuid || !p.new)) {
        throw new Error('Need new penetrations sharing the selected cube');
    }
    const cuts = Array(6).fill(0);
    const choices = [];
    const options = issues.map(row => {
        const candidates = row.cuts.map((value, side) => ({value, side}))
            .filter(c => c.value !== null && c.value > 0 && c.value <= limit &&
                c.value <= 0.1 * (cube.to[c.side%3] - cube.from[c.side%3]))
            .sort((a,b) => a.value - b.value);
        if (!candidates.length) throw new Error('No single-face solution within limit: ' + row.name_b);
        return {row, candidates};
    });
    options.sort((a,b) => b.candidates[0].value - a.candidates[0].value);
    for (const {row, candidates} of options) {
        const extra = c => Math.max(0, c.value - cuts[c.side]);
        const {value, side} = candidates.sort((a,b) => extra(a) - extra(b))[0];
        cuts[side] = Math.max(cuts[side], value);
        choices.push({other: row.b, side, value, time: row.time});
    }
    const from = cube.from.map((v,i) => v + cuts[i]);
    const to = cube.to.map((v,i) => v - cuts[i+3]);
    if (to.some((v,i) => v - from[i] < 0.9 * (cube.to[i] - cube.from[i]))) {
        throw new Error('Trim exceeds 10% of an axis');
    }
    return {uuid: cube.uuid, name: cube.name, limit, clearance, choices, cuts,
        original: {from: cube.from, to: cube.to}, edited: {from, to}};
}

export function candidate(bytes, plan) {
    if (!JSON.rawJSON) throw new Error('Trim needs Node with JSON.rawJSON');
    const model = JSON.parse(bytes, (key, value, ctx) =>
        typeof value === 'number' ? JSON.rawJSON(ctx.source) : value);
    const cube = model.elements.find(c => c.uuid === plan.uuid);
    plan.cuts.forEach((amount, i) => {
        const field = i < 3 ? 'from' : 'to';
        if (amount) cube[field][i%3] = plan.edited[field][i%3];
    });
    return Buffer.from(JSON.stringify(model, null, 2) + '\n');
}

export async function locate(run, save, clip, prefix, issues, model, trim, prior) {
    const index = new Map(model.elements.map(c => [c.uuid, c]));
    const selected = prior ?? issues.slice(0, 24);
    const watch = selected.map(row => {
        const [a,b] = row.b === trim ? [row.b,row.a] : [row.a,row.b];
        const cube = index.get(a);
        return {a, b, time: row.time, size: cube.to.map((x,i) => x-cube.from[i])};
    });
    const rows = [];
    if (watch.length) {
        const traces = await run(sample, clip.uuid, clip.times, null, {watch, margin: clearance + 0.00001});
        for (const [i, trace] of traces.entries()) {
            const {a,b} = watch[i];
            const p = selected[i];
            if (!trace.snapshot || !Number.isFinite(trace.gap)) throw new Error('Missing contact trace');
            if (!prior && Math.abs(trace.snapshot.gap + p.peak) > 1e-6) throw new Error('Contact peak mismatch');
            const item = prior ? {...p, after: trace.snapshot} : {
                a, b, name_a: index.get(a).name, name_b: index.get(b).name, number: i+1,
                new: p.new, first: p.first, time: p.time, samples: p.samples, total: clip.times.length,
                before: trace.snapshot, cuts: trace.cuts, clearance
            };
            rows.push({...item, gap: trace.gap, closest: trace.closest});
        }
    }
    const sheets = [];
    for (let i = 0; i < rows.length; i += 5) {
        const name = prefix + '-locations-' + (1 + i/5) + '.png';
        const png = await run(contactSheet, rows.slice(i, i+5));
        await save(name, Buffer.from(png, 'base64'));
        sheets.push(name);
    }
    return {rows, sheets, omitted: selected.length < issues.length ? issues.length - selected.length : 0};
}
