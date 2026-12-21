import {createHash} from 'node:crypto';
import {execFile} from 'node:child_process';
import {mkdir, readFile, realpath, stat, writeFile} from 'node:fs/promises';
import {basename, join, resolve} from 'node:path';
import {parseArgs, promisify} from 'node:util';
import {withEditor} from './editor.mjs';
import {boundary, collisions, subtree} from './dynamics.mjs';
import {plan, persistent, envelope, tour} from './transitions.mjs';
import {candidate, clearance, locate, propose, validateTrim} from './repair.mjs';
import {project, compare, contacts, schedule} from './model.mjs';
import {openProject, saveProject, closeProject, exportBedrock, sample, capture} from './native.mjs';

const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const views = {front: [0, 0, -1], side: [1, 0, 0], back: [0, 0, 1], angle: [-0.65, 0.35, -1]};
const tolerance = 0.0001;

async function input(path) {
    const info = await stat(path);
    if (!info.isFile() || info.size > 32 * 1024 * 1024) throw new Error('Expected a file up to 32 MiB');
    const data = await readFile(path);
    return {value: JSON.parse(data), hash: sha(data), data};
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
        expect: {...string, multiple: true, default: []}, dynamics: {type: 'boolean'},
        subject: {...string, multiple: true, default: []}, 'max-growth': string,
        preview: {type: 'boolean'}, python: string, ffmpeg: string, follow: string,
        locate: {type: 'boolean'}, trim: string, limit: string,
        blend: string, phase: string, 'peak-budget': string, chain: {...string, multiple: true, default: []},
        'relative-to': string, probe: {...string, multiple: true, default: []}
    }});
    if (positionals.length !== 1 || !args.blockbench || !args.out) {
        throw new Error('review.mjs MODEL --blockbench EXE --out NEW_DIR [--seams JSON] [--animations] [--expect NAME] [--fps 20] [--dynamics [--locate [--trim UUID --limit N]]] [--subject BONE] [--max-growth N] [--relative-to BONE --probe UUID] [--preview --python EXE [--follow BONE] [--ffmpeg EXE]]');
    }
    if (args.locate && !args.dynamics) throw new Error('Use --dynamics with --locate');
    if (args.trim === undefined && args.limit !== undefined) throw new Error('Use --trim with --limit');
    if (args.trim !== undefined && !args.locate) throw new Error('Use --locate with --trim');
    args.limit = Number(args.limit);
    const path = positionals[0];
    if (args.blend !== undefined) return blend(path,args);
    if (args.phase !== undefined || args['peak-budget'] !== undefined || args.chain.length) {
        throw new Error('Use --blend for transition options');
    }
    if (args.trim === undefined) return review(path, args);
    const out = resolve(args.out);
    const result = await review(path, {...args, out: join(out, 'before')}, null, out);
    const {report, source, model, manifest} = result;
    const record = {ok: false, model_sha256: source.hash, before: 'before/report.json'};
    try {
        if (!report.animations?.length || report.animations.length !== model.animations.length ||
            report.errors.some(e => !/: new penetrations: \d+$/.test(e)) ||
            report.animations.some(a => !a.locations || a.locations.omitted)) {
            throw new Error('Incomplete baseline or additional errors; inspect before/report.json');
        }
        const cube = model.elements.find(c => c.uuid === args.trim);
        record.plan = propose(cube, report.animations.flatMap(a => a.locations.rows), args.limit);
        const bytes = candidate(source.data, record.plan);
        const file = join(out, 'candidate.bbmodel');
        record.candidate_sha256 = sha(bytes);
        await writeFile(file, bytes, {flag: 'wx'});
        const seams = manifest ? join(out, 'seams.json') : undefined;
        if (manifest) await writeFile(seams, JSON.stringify({...manifest.value,
            model_sha256: record.candidate_sha256}, null, 2) + '\n', {flag: 'wx'});
        const after = await review(file, {...args, out: join(out, 'after'), seams}, report);
        record.after = 'after/report.json';
        if (!after.report.ok || after.report.model_sha256 !== record.candidate_sha256) {
            throw new Error('Candidate rejected; inspect after/report.json');
        }
        if ((await input(path)).hash !== source.hash || (manifest && (await input(args.seams)).hash !== manifest.hash)) {
            throw new Error('Original input changed');
        }
        record.ok = true;
    } catch (error) {
        record.error = error.message;
    }
    await writeFile(join(out, 'repair.json'), JSON.stringify(record, null, 2) + '\n', {flag: 'wx'});
    return {report: record, out};
}

async function blend(path,args) {
    if (!args.seams || args.subject.length || args.trim !== undefined || (args.fps && args.fps !== '120')) {
        throw new Error('Blend requires --seams and full review at 120 FPS without trim');
    }
    const source = await input(path), manifest = await input(args.seams);
    const model = project(source.value);
    contacts(manifest.value,model,source.hash);
    const job = plan(model,Number(args.blend),Number(args.phase ?? 0),args.chain,Number(args['peak-budget'] ?? .01));
    const candidate = {...source.value, animations: [...source.value.animations, ...job.additions]};
    project(candidate);
    const bytes = Buffer.from(JSON.stringify(candidate));
    if (bytes.length > 32*1024*1024) throw new Error('Candidate exceeds 32 MiB');
    const out = resolve(args.out), file = join(out,'transitions.bbmodel'), seams = join(out,'seams.json');
    const summary = {ok:false, model_sha256:source.hash, seams_sha256:manifest.hash, candidate_sha256:sha(bytes),
        phase:job.phase, routes:job.routes, chains:args.chain, peak_budget:job.budget, full_report:'full/report.json'};
    await mkdir(out);
    try {
        await writeFile(file,bytes,{flag:'wx'});
        const constraints = JSON.stringify({...manifest.value, model_sha256:summary.candidate_sha256});
        await writeFile(seams,constraints,{flag:'wx'});
        const {report} = await review(file,{...args, seams, out:join(out,'full'), fps:'120', dynamics:true},null,null,job);
        summary.full_report_sha256 = sha(await readFile(join(out,summary.full_report)));
        if ((await input(path)).hash !== source.hash || (await input(args.seams)).hash !== manifest.hash ||
            report.model_sha256 !== summary.candidate_sha256 || report.seams_sha256 !== sha(constraints)) {
            throw new Error('Transition input or candidate changed');
        }
        summary.ok = report.ok;
        summary.errors = report.errors;
    } catch (error) {
        summary.errors = [error.message];
    }
    await writeFile(join(out,'transitions.json'),JSON.stringify(summary,null,2)+'\n',{flag:'wx'});
    return {report:summary,out};
}

async function review(path, args, prior = null, parent = null, job = null) {
    const fps = Number(args.fps ?? 20);
    if (!Number.isInteger(fps) || fps < 1 || fps > 120) throw new Error('Use 1 to 120 FPS');
    const source = await input(path);
    const model = project(source.value);
    const maxGrowth = args['max-growth'] === undefined ? null : Number(args['max-growth']);
    if (maxGrowth !== null && (!args['max-growth'].trim() || !Number.isFinite(maxGrowth) || maxGrowth < 0)) {
        throw new Error('Expected nonnegative --max-growth');
    }
    if (!args.dynamics && (args.subject.length || maxGrowth !== null)) throw new Error('Use --dynamics');
    if (new Set(args.subject).size !== args.subject.length) throw new Error('Duplicate subject');
    const subjects = [...new Set(args.subject.flatMap(name => subtree(model, name)))];
    const dynamics = args.dynamics ? {subjects} : null;
    if (!args.preview && [args.follow, args.python, args.ffmpeg].some(v => v !== undefined)) {
        throw new Error('Use --preview');
    }
    const follow = args.follow === undefined ? null : {name: args.follow, cubes: subtree(model, args.follow)};
    async function trusted(path, name) {
        if (!path || basename(path).toLowerCase() !== name) throw new Error('Specify a trusted ' + name);
        return realpath(path);
    }
    const python = args.preview ? await trusted(args.python, 'python.exe') : null;
    const ffmpeg = args.ffmpeg !== undefined ? await trusted(args.ffmpeg, 'ffmpeg.exe') : null;
    const manifest = args.seams ? await input(args.seams) : null;
    const edges = manifest ? contacts(manifest.value, model, source.hash) : null;
    if (args.trim !== undefined) validateTrim(model, edges, args);
    const clips = model.animations.map(a => ({...a, times: schedule(a, fps), boundary: dynamics ? boundary(a) : null}));
    const workload = clips.reduce((n, a) => n + a.times.length, 0);
    const probes = args.probe.length ? {anchor: args['relative-to'], ids: args.probe} : null;
    if (probes || args['relative-to'] !== undefined) {
        if (!probes || !clips.length || probes.ids.length > 96 || workload * probes.ids.length > 250000 ||
            new Set(probes.ids).size !== probes.ids.length ||
            !probes.ids.every(id => model.elements.some(c => c.uuid === id))) throw new Error('Invalid motion probes');
        subtree(model, probes.anchor);
    }
    const sequence = args.preview && job ? tour(clips,job.routes) : null;
    if (args.preview && !job) {
        let total = 0;
        for (const clip of clips) {
            if (clip.length < 0.08) throw new Error('Preview needs at least 80 ms');
            const loop = clip.loop === 'loop';
            const intervals = Math.round(clip.length * 25);
            const count = intervals + (loop ? 0 : 1);
            total += count;
            if (total > 300) throw new Error('Preview exceeds 300 frames; split clips');
            clip.preview = {count, duration: count * clip.length / intervals,
                times: Array.from({length: count}, (_, i) => i * clip.length / intervals)};
        }
    }
    if (workload > 8000 || workload * model.elements.length > 4000000) {
        throw new Error('Review budget exceeded; split clips or lower FPS');
    }
    const out = resolve(args.out);
    if (parent) await mkdir(parent);
    await mkdir(out);
    const errors = [];
    const report = {ok: false, model_sha256: source.hash, seams_sha256: manifest?.hash ?? null,
        cubes: model.elements.length, bones: model.groups.length, seams: edges?.seams.length ?? null,
        seam_tolerance: edges?.tolerance ?? null, roundtrip: false, bedrock_readback: false, views,
        dynamics: dynamics ? {subjects: args.subject, subject_cubes: subjects.length || model.elements.length} : null,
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
        if ((args.animations || dynamics || args.preview) && !clips.length) errors.push('No animations');
        for (const name of args.expect) {
            if (!clips.some(a => a.name === name)) errors.push('Missing clip: ' + name);
        }
        await withEditor(args.blockbench, async run => {
            async function png(name, direction, pose, time = null, anchor = null, animation = null) {
                const shot = await run(capture, direction, pose.center, pose.span, time, anchor, animation);
                await save(name, Buffer.from(shot.png, 'base64'));
                report.files[name].pixels = shot.pixels;
            }
            async function preview(prefix, clip, pose, anchor) {
                const {times, count, duration} = clip.preview;
                const directions = [[0, 0.08, -1], [-0.95, 0.04, 0.62]];
                if (anchor) directions.push([-0.78, 0.06, 0.83]);
                await mkdir(join(out, prefix));
                for (const [i, time] of times.entries()) {
                    const frame = clip.preview.frames?.[i];
                    for (const [j, direction] of directions.entries()) {
                        const locked = j === 2 ? anchor : null;
                        await png(prefix + '/frame-' + i + '-' + j + '.png', direction, locked ?? pose,
                            frame?.time ?? time, locked, frame?.uuid);
                    }
                }
                const command = ['-IB', join(import.meta.dirname, 'preview.py'), join(out, prefix, 'frame'),
                    String(count), String(directions.length), String(duration)];
                if (clip.loop === 'loop') command.push('--loop');
                if (ffmpeg) command.push('--ffmpeg', ffmpeg);
                const {stdout} = await promisify(execFile)(python, command, {windowsHide: true, timeout: 120000});
                const files = [prefix + '/frame.gif'];
                if (ffmpeg) files.push(prefix + '/frame.mp4');
                for (const file of files) report.files[file] = {sha256: sha(await readFile(join(out, file)))};
                const gifFrames = Number(stdout.trim());
                if (!Number.isInteger(gifFrames) || gifFrames < 1 || gifFrames > count) throw new Error('GIF readback failed');
                return {...clip.preview, directions, follow: anchor?.name ?? null, gif_frames: gifFrames, files};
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
            const {scan: baseline, ...rest} = await run(sample, null, [0], edges, dynamics, follow);
            const measurements = new Map();
            let common;
            report.rest = rest;
            verifyGap('rest', report.rest);
            for (const [key, view] of Object.entries(views)) await png(key + '.png', view, report.rest);
            for (const [index, clip] of clips.entries()) {
                const {scan, tracks, motionStats, ...pose} = await run(sample, clip.uuid, clip.times, edges,
                    dynamics ? {subjects, step: clip.boundary?.step, measure: !!job} : null, null, probes);
                const prefix = 'clip-' + (index + 1);
                if (tracks) {
                    const file = prefix + '-tracks.json';
                    await save(file, tracks);
                    pose.probes = {...probes, file};
                }
                if (scan) {
                    const {pairs, summary} = collisions(model, baseline, scan, maxGrowth);
                    const file = prefix + '-contacts.json';
                    await save(file, pairs);
                    pose.collisions = {file, ...summary};
                    if (job) {
                        pose.motion_file = prefix+'-motion.json';
                        await save(pose.motion_file,motionStats);
                        measurements.set(clip.name,{motion:motionStats,
                            peaks:new Map(pairs.map(p => [p.a+':'+p.b,p.peak]))});
                        common = persistent(job.links,pairs,clip.times.length,common);
                    }
                    if (prior) {
                        const bytes = await readFile(join(out, '..', 'before', file));
                        if (sha(bytes) !== prior.files[file].sha256) throw new Error('Baseline contacts changed');
                        const original = new Map(JSON.parse(bytes).map(p => [p.a + ':' + p.b, p]));
                        const worsened = pairs.filter(p => {
                            const old = original.get(p.a + ':' + p.b);
                            return !old || p.rest > old.rest + scan.epsilon || p.peak > old.peak + scan.epsilon;
                        });
                        pose.collisions.comparison = {before: original.size, after: pairs.length,
                            worsened: worsened.length, first: worsened[0] ?? null};
                        if (worsened.length) errors.push(clip.name + ': new or deeper overlap vs original');
                    }
                    if (args.locate) {
                        const issues = pairs.filter(p => p.new ||
                            (maxGrowth !== null && p.growth > maxGrowth + summary.epsilon));
                        pose.locations = await locate(run, save, clip, prefix, issues, model, args.trim,
                            prior?.animations[index].locations.rows);
                        if (prior && pose.locations.rows.some(p => p.gap < clearance)) {
                            errors.push(clip.name + ': clearance below target');
                        }
                    }
                    if (summary.new_pairs) errors.push(clip.name + ': new penetrations: ' + summary.new_pairs);
                    if (maxGrowth !== null && summary.max_existing_growth > maxGrowth + summary.epsilon) {
                        errors.push(clip.name + ': overlap growth exceeds limit');
                    }
                    if (clip.boundary) {
                        pose.boundary = clip.boundary;
                        if (!clip.boundary.ok || !pose.velocity.ok) errors.push(clip.name + ': loop velocity discontinuity');
                    }
                }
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
                    const file = prefix + '-' + label + '.png';
                    pictures[file] = time;
                    await png(file, views.angle, pose, time);
                }
                if (clip.preview && !parent) report.animations.at(-1).preview = await preview(prefix, clip, pose, rest.anchor);
            }
            if (job) {
                const links = new Map([...common].map(([pair,parent]) => [parent,pair]));
                report.chain_links = [...job.links.links].map(([parent,child]) => ({parent,child,pair:links.get(parent)}));
                if (links.size !== job.links.links.size) errors.push('Missing persistent chain contact');
                for (const route of job.routes) {
                    for (const key of ['hard','entry','release']) {
                        const joint = route[key];
                        joint.world = await run(sample,joint.from,[],null,{join:joint,step:.002});
                        joint.ok = joint.local_ok && joint.world.ok;
                        if (key !== 'hard' && !joint.ok) errors.push(route.name+': discontinuous '+key);
                    }
                    route.envelope = envelope(measurements.get(route.source),measurements.get(route.target),
                        measurements.get(route.name),job.budget);
                    if (!route.envelope.ok) errors.push(route.name+': transition envelope exceeded');
                }
                report.transitions = job.routes;
                if (sequence) {
                    const span = Math.max(...report.animations.map(a =>
                        a.span + 2*Math.hypot(...a.center.map((x,i) => x-rest.center[i]))));
                    report.tour = await preview('tour',{preview:sequence, loop:'loop'},
                        {center:rest.center,span},rest.anchor);
                }
            }
            await run(closeProject);
        });
        if ((await input(path)).hash !== source.hash) errors.push('Input changed during review');
        if (manifest && (await input(args.seams)).hash !== manifest.hash) errors.push('Seams changed during review');
    } catch (error) {
        errors.push(error.message);
    }
    report.ok = errors.length === 0;
    await writeFile(join(out, 'report.json'), JSON.stringify(report, null, 2) + '\n', {flag: 'wx'});
    return {report, source, model, manifest, out};
}

main().then(({report, out}) => {
    console.log(JSON.stringify({ok: report.ok, out, errors: report.errors ?? (report.error ? [report.error] : [])}));
    if (!report.ok) process.exitCode = 1;
}).catch(error => {
    console.error(error.message);
    process.exitCode = 2;
});
