import {createHash} from 'node:crypto';

const axes = ['x', 'y', 'z'];
const grid = 40;
const rate = 100;
const h = 1/rate;
const round = x => Math.round(x*1e9)/1e9;

function uuid(...parts) {
    const hex = createHash('sha256').update(JSON.stringify(parts)).digest('hex');
    return [hex.slice(0,8), hex.slice(8,12), '8'+hex.slice(13,16), 'a'+hex.slice(17,20), hex.slice(20,32)].join('-');
}

function channels(clip, closed = true) {
    const map = new Map();
    for (const [bone, track] of Object.entries(clip.animators)) {
        for (const k of track.keyframes) {
            if (k.channel === 'scale') throw new Error('Blend supports rotation and position only');
            const id = bone + ':' + k.channel;
            if (!map.has(id)) map.set(id, {bone, name: track.name, channel: k.channel, keys: []});
            map.get(id).keys.push({t: k.time, v: axes.map(a => Number(k.data_points[0][a]))});
        }
    }
    for (const {keys, name, channel} of map.values()) {
        if (keys[0].t !== 0 || keys.at(-1).t !== clip.length ||
            keys.some((k,i) => (closed && !Number.isInteger(k.t*grid)) ||
                k.v.some((v,j) => i && channel === 'rotation' && Math.abs(v-keys[i-1].v[j]) >= 180)) ||
            (closed && keys[0].v.some((v,i) => v !== keys.at(-1).v[i]))) {
            throw new Error('Expected closed, unwrapped 25 ms grid keys: '+name);
        }
    }
    return map;
}

function value(track, t) {
    const i = track.keys.findIndex(k => k.t >= t);
    if (!i) return track.keys[0].v;
    const a = track.keys[i-1], b = track.keys[i];
    return a.v.map((v,j) => v+(b.v[j]-v)*(t-a.t)/(b.t-a.t));
}

function joins(source, exit, target, enter) {
    const maxima = {};
    for (const [id, a] of source.tracks) {
        const b = target.tracks.get(id);
        const before = value(a, round(exit-h)), left = value(a,exit);
        const after = value(b, round(enter+h)), right = value(b,enter);
        const row = maxima[a.channel] ??= {gap: 0, slope: 0};
        for (const [j,axis] of axes.entries()) {
            const gap = Math.abs(right[j]-left[j]);
            const slope = Math.abs((after[j]-right[j])-(left[j]-before[j]))*rate;
            if (gap > row.gap) Object.assign(row,{gap, gap_at: [a.name,axis]});
            if (slope > row.slope) Object.assign(row,{slope, slope_at: [a.name,axis]});
        }
    }
    return {from: source.uuid, exit, to: target.uuid, enter, local: maxima,
        local_ok: Object.values(maxima).every(row => row.gap <= 1e-6 && row.slope <= 1e-5)};
}

function slopeOffset(track, t, length) {
    const left = value(track,round((t || length)-h));
    const right = value(track,round(t+h));
    return value(track,t).map((n,j) => 2*n-left[j]-right[j]);
}

function bridge(a, b, start, target, length, name) {
    const animators = {};
    const id = uuid(a.uuid,b.uuid,start,target,length);
    const steps = Math.round(length*rate);
    for (const [key, left] of a.tracks) {
        const right = b.tracks.get(key);
        if (!right) throw new Error('Expected matching bone channels');
        const {bone, channel} = left;
        const incoming = slopeOffset(left,start,a.length);
        const outgoing = slopeOffset(right,round(target+length),b.length);
        const track = animators[bone] ??= {type: 'bone', name: left.name, keyframes: []};
        for (let i=0; i<=steps; i++) {
            const distance = Math.min(i,steps-i);
            const time = i/rate;
            const fade = Math.max(0,(5-distance)/4);
            const correction = distance ? fade*fade*(3-2*fade) : 0;
            const x = Math.max(0, Math.min(1, (i-1)/(steps-2)));
            const w = x*x*x*(10+x*(-15+6*x));
            const u = value(left,round(start+time)), v = value(right,round(target+time));
            const point = {};
            for (const [j,axis] of axes.entries()) {
                if (channel === 'rotation' && Math.abs(v[j]-u[j]) >= 180) throw new Error('Unwrap rotations before blending');
                const offset = correction*(i < steps/2 ? incoming[j] : outgoing[j]);
                const n = u[j]+w*(v[j]-u[j])+offset;
                point[axis] = Math.abs(n) < 1e-6 ? '0' : n.toFixed(9);
            }
            track.keyframes.push({uuid: uuid(id,key,i), channel, time, interpolation: 'linear', data_points: [point]});
        }
    }
    return {uuid: id, name, length, loop: 'hold', snapping: rate, animators};
}

export function plan(model, length, phase, chains, budget) {
    const clips = model.animations.map(c => ({...c, tracks: channels(c)}));
    if (clips.length < 2 || clips.length > 5 || clips.some(c => c.loop !== 'loop') ||
        !(length >= .2 && length <= 2 && Number.isInteger(length*20)) ||
        !(phase >= 0 && phase < 1) || !(budget >= 0 && budget <= 1)) {
        throw new Error('Expected 2-5 loops, 0.2-2 s blend on 50 ms grid, phase [0,1), peak budget [0,1]');
    }
    const starts = clips.map(c => {
        const start = round(phase*c.length);
        if (!Number.isInteger(start*grid) || round(start+length+1/grid) > c.length) {
            throw new Error('Phase must align to 25 ms and leave blend + one tick before loop end');
        }
        return start;
    });
    if (clips.some(c => c.tracks.size !== clips[0].tracks.size || c.tracks.size*(Math.round(length*rate)+1) > 4096)) {
        throw new Error('Mismatched channel count or key budget exceeded');
    }
    const routes = [], additions = [];
    for (const [i,a] of clips.entries()) for (const [j,b] of clips.entries()) {
        if (i === j) continue;
        const name = 'animation.blend.'+(i+1)+'_to_'+(j+1);
        const exit = starts[i] || a.length;
        const enter = round(starts[j]+length);
        const clip = bridge(a,b,starts[i],starts[j],length,name);
        additions.push(clip);
        const mid = {...clip, tracks: channels(clip,false)};
        routes.push({source: a.name, target: b.name, name, exit, enter, duration: length,
            hard: joins(a,exit,b,starts[j]), entry: joins(a,exit,mid,0), release: joins(mid,length,b,enter)});
    }
    return {additions, routes, phase, budget, links: chainLinks(model,chains)};
}

function chainLinks(model, roots) {
    const groups = new Map(model.groups.map(g => [g.uuid,g.name]));
    const children = new Map(), owner = new Map(), links = new Map();
    function visit(nodes,parent) {
        for (const n of nodes) {
            if (typeof n === 'string') owner.set(n,parent);
            else {
                const name = groups.get(n.uuid);
                if (parent) children.get(parent).push(name);
                children.set(name,[]);
                visit(n.children,name);
            }
        }
    }
    visit(model.outliner,null);
    for (let name of roots) {
        if (!children.get(name)?.length) throw new Error('Unknown or empty chain: '+name);
        while (children.get(name).length) {
            const next = children.get(name);
            if (next.length !== 1 || links.has(name)) throw new Error('Branched or repeated chain');
            links.set(name,next[0]);
            name = next[0];
        }
    }
    return {links, owner};
}

export function persistent(chain, pairs, count, previous) {
    const result = new Map();
    for (const p of pairs) {
        if (!p.rest || p.samples !== count) continue;
        const a = chain.owner.get(p.a), b = chain.owner.get(p.b);
        const parent = chain.links.get(a) === b ? a : chain.links.get(b) === a ? b : null;
        const key = p.a+':'+p.b;
        if (parent && (!previous || previous.has(key))) result.set(key,parent);
    }
    return result;
}

export function envelope(left, right, current, budget) {
    const limits = {speed_factor: 1.5, delta_fraction: .2, tolerance: .001, overlap: budget};
    const metrics = {limits, speed: null, delta: null, overlap: null, ok: true};
    for (const [i,row] of current.motion.entries()) {
        const a = left.motion[i], b = right.motion[i];
        if (a.cube !== row.cube || b.cube !== row.cube) throw new Error('Motion order mismatch');
        const speed = Math.max(a.speed,b.speed);
        for (const key of ['speed','delta']) {
            const limit = limits.tolerance + (key === 'speed' ? speed*limits.speed_factor :
                Math.max(a.delta,b.delta)+speed*limits.delta_fraction);
            const ratio = row[key]/limit;
            if (!metrics[key] || ratio > metrics[key].ratio) {
                metrics[key] = {cube: row.cube, time: row[key+'_time'], value: row[key], limit, ratio};
            }
            if (!(ratio <= 1)) metrics.ok = false;
        }
    }
    for (const [pair,peak] of current.peaks) {
        const baseline = Math.max(left.peaks.get(pair) ?? 0,right.peaks.get(pair) ?? 0);
        const growth = peak-baseline;
        if (!metrics.overlap || growth > metrics.overlap.growth) metrics.overlap = {pair,baseline,peak,growth};
        if (growth > budget+1e-5) metrics.ok = false;
    }
    return metrics;
}

export function tour(clips, routes) {
    const byName = new Map(clips.map(c => [c.name,c]));
    const pending = routes.slice(), order = [];
    function walk(source) {
        for (;;) {
            const i = pending.findIndex(r => r.source === source);
            if (i === -1) return;
            const [route] = pending.splice(i,1);
            walk(route.target);
            order.unshift(route);
        }
    }
    walk(routes[0].source);
    const segments = [];
    let duration = 0;
    for (const route of order) {
        const target = byName.get(route.target);
        segments.push({start:duration, name:route.name, offset:0});
        duration = round(duration+route.duration);
        segments.push({start:duration, name:target.name, offset:route.enter});
        duration = round(duration+target.length-route.duration);
    }
    const count = Math.round(duration*25);
    if (count > 300) throw new Error('Transition preview exceeds 300 frames');
    const times = Array.from({length:count}, (_,i) => i*duration/count);
    const frames = times.map(t => {
        const segment = segments.findLast(s => s.start <= t+1e-9);
        const clip = byName.get(segment.name);
        const time = round(segment.offset+t-segment.start);
        return {uuid:clip.uuid, time:time >= clip.length ? round(time-clip.length) : time};
    });
    return {count, duration, times, frames, segments};
}
