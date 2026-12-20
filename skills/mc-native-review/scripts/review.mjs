import {createHash} from 'node:crypto';
import {mkdir, readFile, stat, writeFile} from 'node:fs/promises';
import {join, resolve} from 'node:path';
import {parseArgs} from 'node:util';
import {withEditor} from './editor.mjs';
import {project, compare, contacts, schedule} from './model.mjs';
import {openProject, saveProject, closeProject, exportBedrock, sample, capture} from './native.mjs';

const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const views = {front: [0, 0, -1], side: [1, 0, 0], back: [0, 0, 1], angle: [-0.65, 0.35, -1]};
const tolerance = 0.0001;

async function input(path) {
    const info = await stat(path);
    if (!info.isFile() || info.size > 32 * 1024 * 1024) throw new Error('Expected a file up to 32 MiB');
    const data = await readFile(path);
    return {value: JSON.parse(data), hash: sha(data)};
}

function verifyChannel(keys, exported, name) {
    const channel = keys[0].channel;
    const fail = () => { throw new Error('Animation key mismatch: ' + name + '/' + channel); };
    const constant = Array.isArray(exported) || typeof exported === 'number';
    const frames = constant ? [[keys[0].time, exported]] : Object.entries(exported ?? {})
        .map(([time, value]) => [Number(time), value]).sort(([a], [b]) => a - b);
    if (frames.length !== keys.length) fail();
    const signs = {rotation: [-1, -1, 1], position: [-1, 1, 1], scale: [1, 1, 1]}[channel];
    for (const [i, key] of keys.entries()) {
        const [time, raw] = frames[i];
        const xyz = channel === 'scale' && typeof raw === 'number' ? [raw, raw, raw] : raw;
        if (!Number.isFinite(time) || Math.abs(time - key.time) > 0.00005001 ||
            !Array.isArray(xyz) || xyz.length !== 3) fail();
        for (const [j, axis] of ['x', 'y', 'z'].entries()) {
            const expected = Number(key.data_points[0][axis]) * signs[j];
            if (!Number.isFinite(xyz[j]) || Math.abs(xyz[j] - expected) > 1e-6) fail();
        }
    }
}

function verifyExports(model, geo, anim) {
    const [entry] = geo['minecraft:geometry'];
    const byId = new Map(model.groups.map(g => [g.uuid, g.name]));
    const bones = new Map(entry.bones.map(b => [b.name, b]));
    if (bones.size !== model.groups.length || entry.bones.length !== bones.size ||
        entry.description.texture_width !== model.resolution.width ||
        entry.description.texture_height !== model.resolution.height) throw new Error('Geometry export mismatch');
    function walk(nodes, parent) {
        for (const n of nodes) {
            if (typeof n === 'string') continue;
            const name = byId.get(n.uuid), b = bones.get(name);
            if (!b || (b.parent ?? null) !== parent ||
                n.children.filter(x => typeof x === 'string').length !== (b.cubes ?? []).length) {
                throw new Error('Geometry export changed bone: ' + name);
            }
            walk(n.children, name);
        }
    }
    walk(model.outliner, null);
    if (Object.keys(anim?.animations ?? {}).length !== model.animations.length) {
        throw new Error('Animation export count mismatch');
    }
    for (const clip of model.animations) {
        const exported = anim.animations[clip.name];
        const loop = {once: false, hold: 'hold_on_last_frame', loop: true}[clip.loop];
        if (exported?.animation_length !== clip.length || (exported.loop ?? false) !== loop) {
            throw new Error('Animation export metadata mismatch: ' + clip.name);
        }
        for (const track of Object.values(clip.animators)) {
            const bone = exported.bones?.[track.name];
            for (const channel of new Set(track.keyframes.map(k => k.channel))) {
                verifyChannel(track.keyframes.filter(k => k.channel === channel), bone?.[channel], track.name);
            }
        }
    }
}

async function main() {
    const string = {type: 'string'};
    const {values: args, positionals} = parseArgs({allowPositionals: true, options: {
        blockbench: string, out: string, seams: string, fps: string, animations: {type: 'boolean'},
        expect: {...string, multiple: true, default: []}
    }});
    if (positionals.length !== 1 || !args.blockbench || !args.out) {
        throw new Error('review.mjs MODEL --blockbench EXE --out NEW_DIR [--seams JSON] [--animations] [--expect NAME] [--fps 20]');
    }
    const fps = Number(args.fps ?? 20);
    if (!Number.isInteger(fps) || fps < 1 || fps > 60) throw new Error('Use 1 to 60 FPS');
    const source = await input(positionals[0]);
    const model = project(source.value);
    const manifest = args.seams ? await input(args.seams) : null;
    const edges = manifest ? contacts(manifest.value, model, source.hash) : null;
    const clips = model.animations.map(a => ({...a, times: schedule(a, fps)}));
    const workload = clips.reduce((n, a) => n + a.times.length, 0);
    if (workload > 8000 || workload * model.elements.length > 4000000) {
        throw new Error('Review budget exceeded; split clips or lower FPS');
    }
    const out = resolve(args.out);
    await mkdir(out);
    const errors = [];
    const report = {ok: false, model_sha256: source.hash, seams_sha256: manifest?.hash ?? null,
        cubes: model.elements.length, bones: model.groups.length, seams: edges?.seams.length ?? null,
        seam_tolerance: edges?.tolerance ?? null, roundtrip: false, bedrock_readback: false, views,
        animations: clips.length ? [] : null, fps, tolerance, files: {}, errors};
    async function save(name, data) {
        const file = join(out, name);
        const bytes = Buffer.isBuffer(data) ? data : Buffer.from(JSON.stringify(data, null, 2) + '\n');
        await writeFile(file, bytes, {flag: 'wx'});
        const stored = await readFile(file);
        if (!stored.equals(bytes)) throw new Error('Disk readback mismatch: ' + name);
        report.files[name] = {sha256: sha(stored)};
        if (!Buffer.isBuffer(data)) return JSON.parse(stored);
    }
    function verifyGap(label, result) {
        if (edges && result.worst.gap > edges.tolerance) {
            errors.push(label + ': seam ' + result.worst.id + ' open at ' + result.worst.time);
        }
    }
    try {
        if (args.animations && !clips.length) errors.push('No animations');
        for (const name of args.expect) {
            if (!clips.some(a => a.name === name)) errors.push('Missing clip: ' + name);
        }
        await withEditor(args.blockbench, async run => {
            async function png(name, direction, pose, time = null) {
                const shot = await run(capture, direction, pose.center, pose.span, time);
                await save(name, Buffer.from(shot.png, 'base64'));
                report.files[name].pixels = shot.pixels;
            }
            report.blockbench = await run(openProject, model);
            const stored = await save('review.bbmodel', await run(saveProject));
            compare(model, project(stored));
            await run(closeProject);
            await run(openProject, stored);
            compare(model, project(await run(saveProject)));
            report.roundtrip = true;
            const {geometry, animation} = await run(exportBedrock);
            const geo = await save('model.geo.json', geometry);
            const anim = animation ? await save('model.animation.json', animation) : null;
            verifyExports(model, geo, anim);
            report.bedrock_readback = true;
            report.rest = await run(sample, null, [0], edges);
            verifyGap('rest', report.rest);
            for (const [key, view] of Object.entries(views)) await png(key + '.png', view, report.rest);
            for (const [index, clip] of clips.entries()) {
                const pose = await run(sample, clip.uuid, clip.times, edges);
                const peak = pose.frames.reduce((p, f) => f.motion > p.motion ? f : p);
                const end = pose.frames.at(-1).motion;
                const loopError = clip.loop === 'loop' ? end : null;
                const pictures = {};
                report.animations.push({name: clip.name, loop: clip.loop, length: clip.length, snapping: clip.snapping,
                    peak, loop_error: loopError, pictures, ...pose});
                if (peak.motion <= tolerance) errors.push(clip.name + ': no sampled movement');
                if (loopError !== null && loopError > tolerance) errors.push(clip.name + ': loop does not close');
                verifyGap(clip.name, pose);
                for (const [label, time] of [['start', 0], ['peak', peak.time], ['end', clip.length]]) {
                    const file = 'clip-' + (index + 1) + '-' + label + '.png';
                    pictures[file] = time;
                    await png(file, views.angle, pose, time);
                }
            }
            await run(closeProject);
        });
        if ((await input(positionals[0])).hash !== source.hash) errors.push('Input changed during review');
        if (manifest && (await input(args.seams)).hash !== manifest.hash) errors.push('Seams changed during review');
    } catch (error) {
        errors.push(error.message);
    }
    report.ok = errors.length === 0;
    await writeFile(join(out, 'report.json'), JSON.stringify(report, null, 2) + '\n', {flag: 'wx'});
    console.log(JSON.stringify({ok: report.ok, out, errors}));
    if (!report.ok) process.exitCode = 1;
}

main().catch(error => {
    console.error(error.message);
    process.exitCode = 2;
});
