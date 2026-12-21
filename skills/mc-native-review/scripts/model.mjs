import {isDeepStrictEqual} from 'node:util';

function check(ok, message) {
    if (!ok) throw new Error(message);
}

function number(n) {
    check(Number.isFinite(n) && Math.abs(n) <= 100000, 'Invalid number');
    return n || 0;
}

function vector(v, length = 3) {
    check(Array.isArray(v) && v.length === length, 'Invalid vector');
    return v.map(number);
}

function label(s) {
    check(typeof s === 'string' && /^[\p{L}\p{N}._ -]{1,128}$/u.test(s) &&
        !Object.hasOwn(Object.prototype, s) && s !== 'prototype', 'Invalid name or path');
    return s;
}

function distinct(list, field) {
    check(new Set(list.map(it => it[field])).size === list.length, 'Duplicate ' + field);
}

function tracks(animations, bones, id) {
    check(Array.isArray(animations) && animations.length <= 32, 'Invalid clip list');
    distinct(animations, 'name');
    return animations.map(a => {
        const {loop, length} = a;
        check(['loop', 'once', 'hold'].includes(loop) && number(length) > 0 && length <= 60,
            'Expected a 0-60s clip with loop, once or hold');
        check(!a.path && !a.anim_time_update && !a.blend_weight && !a.start_delay &&
            !a.loop_delay && !a.override, 'External or expression-driven clip');
        const animators = {};
        let count = 0;
        for (const [uuid, track] of Object.entries(a.animators)) {
            const name = bones.get(uuid);
            check(name && track.type === 'bone' && (!track.name || track.name === name) &&
                !track.rotation_global && !track.quaternion_interpolation, 'Unsupported or missing bone');
            const seen = new Set();
            const keyframes = track.keyframes.map(k => {
                const {channel, time, interpolation} = k;
                check(['rotation', 'position', 'scale'].includes(channel) && interpolation === 'linear' &&
                    !k.transform && k.data_points.length === 1 && number(time) >= 0 && time <= length,
                    'Expected one linear numeric bone key within clip');
                const key = channel + ':' + time;
                check(!seen.has(key), 'Duplicate keyframe');
                seen.add(key);
                const point = {};
                for (const axis of ['x', 'y', 'z']) {
                    const raw = k.data_points[0][axis];
                    check(typeof raw === 'number' || (typeof raw === 'string' &&
                        /^[-+]?(?:\d+\.?\d*|\.\d+)$/.test(raw)), 'Unsupported expression');
                    const value = number(Number(raw));
                    check(channel !== 'scale' || value > 0, 'Invalid scale');
                    point[axis] = String(value);
                }
                count++;
                return {uuid: id(k.uuid), channel, time, interpolation, data_points: [point]};
            });
            if (keyframes.length) {
                keyframes.sort((a, b) => a.time - b.time || a.channel.localeCompare(b.channel));
                animators[uuid] = {name, type: 'bone', keyframes};
            }
        }
        check(count > 0 && count <= 4096, 'Missing or excessive keyframes');
        const snapping = a.snapping ?? 24;
        check(Number.isInteger(snapping) && snapping >= 1 && snapping <= 500, 'Invalid timeline snapping');
        return {name: label(a.name), uuid: id(a.uuid), length, loop, snapping, animators};
    });
}

const sides = ['north', 'east', 'south', 'west', 'up', 'down'];
const zero = [0, 0, 0];
const prefix = 'data:' + 'image/png;base64,';

export function project(raw) {
    const m = raw.meta;
    check(m.model_format === 'bedrock' && m.format_version === '5.0' && m.box_uv === false,
        'Requires Bedrock BBModel 5.0 with per-face UV');
    check(!raw.animation_controllers?.length && !raw.variable_placeholders &&
        !raw.reference_images?.length && !raw.backgrounds && !raw.history, 'Unsupported project features');
    const ids = new Set();
    function id(value) {
        check(typeof value === 'string' && /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(value) &&
            !ids.has(value), 'Invalid or duplicate UUID');
        ids.add(value);
        return value;
    }
    const {width, height} = raw.resolution;
    check([width, height].every(n => Number.isInteger(n) && n > 0 && n <= 4096), 'Invalid resolution');
    const resolution = {width, height};
    const [tex] = raw.textures;
    check(raw.textures.length === 1 && !tex.path && !tex.relative_path && !tex.layers_enabled &&
        tex.visible !== false && !tex.frame_interpolate && (!tex.render_mode || tex.render_mode === 'default') &&
        (!tex.render_sides || tex.render_sides === 'auto') && tex.source.startsWith(prefix) &&
        /^[A-Za-z0-9+/]+={0,2}$/.test(tex.source.slice(prefix.length)), 'Expected one embedded PNG');
    const png = Buffer.from(tex.source.slice(prefix.length), 'base64');
    check(png.subarray(0, 8).toString('hex') === '89504e470d0a1a0a' &&
        png.readUInt32BE(16) === width && png.readUInt32BE(20) === height &&
        (tex.uv_width ?? width) === width && (tex.uv_height ?? height) === height, 'PNG resolution mismatch');
    const textures = [{name: label(tex.name), uuid: id(tex.uuid), id: '0', ...resolution,
        uv_width: width, uv_height: height, internal: true, mode: 'bitmap', source: tex.source}];
    function node(n) {
        check(n.export !== false && n.visibility !== false && !n.inflate && !n.mirror_uv &&
            !n.bedrock_binding && !n.reset && !n.rescale && !n.pivot && !n.position && !n.scale && !n.stretch,
            'Unsupported node: ' + n.uuid);
        return {uuid: id(n.uuid), name: label(n.name), origin: vector(n.origin), rotation: vector(n.rotation ?? zero)};
    }
    const groups = raw.groups.map(node);
    distinct(groups, 'name');
    const bones = new Map(groups.map(g => [g.uuid, g.name]));
    const elements = raw.elements.map(c => {
        check(c.type === 'cube' && !c.box_uv, 'Expected a per-face cube');
        const from = vector(c.from), to = vector(c.to);
        check(from.every((n, i) => n < to[i]), 'Degenerate cube');
        const faces = {};
        for (const side of sides) {
            const f = c.faces[side];
            const rotation = f.rotation ?? 0;
            check(f.texture === 0 && [0, 90, 180, 270].includes(rotation), 'Missing face binding');
            faces[side] = {uv: vector(f.uv, 4), texture: 0, rotation};
        }
        return {...node(c), type: 'cube', from, to, faces, autouv: 0, box_uv: false};
    });
    check(elements.length && elements.length <= 8192 && groups.length && groups.length <= 2048,
        'Invalid cube or bone count');
    const pending = new Set([...groups, ...elements].map(n => n.uuid));
    function tree(entries, depth) {
        check(depth <= 64, 'Excessive nesting');
        return entries.map(item => {
            if (typeof item === 'string') {
                check(depth && !bones.has(item) && pending.delete(item), 'Invalid cube in tree');
                return item;
            }
            check(bones.has(item.uuid) && pending.delete(item.uuid), 'Invalid group in tree');
            return {uuid: item.uuid, children: tree(item.children, depth + 1)};
        });
    }
    const outliner = tree(raw.outliner, 0);
    check(!pending.size, 'Incomplete outliner');
    const animations = tracks(raw.animations ?? [], bones, id);
    return {meta: {format_version: '5.0', model_format: 'bedrock', box_uv: false},
        name: label(raw.name || 'Review'), model_identifier: label(raw.model_identifier || 'review'),
        visible_box: vector(raw.visible_box ?? [1, 1, 0]), resolution, textures, groups, elements, outliner, animations};
}

export function compare(a, b) {
    for (const key of Object.keys(a)) {
        if (!isDeepStrictEqual(a[key], b[key])) throw new Error('Round trip changed ' + key);
    }
}

export function schedule(clip, fps) {
    const times = new Set([0, clip.length]);
    for (let i = 1; i / fps < clip.length; i++) times.add(i / fps);
    for (const bone of Object.values(clip.animators)) {
        for (const key of bone.keyframes) times.add(key.time);
    }
    return [...times].sort((a, b) => a - b);
}

export function contacts(seams, model, hash) {
    check(Object.keys(seams).every(k => ['rotation_order', 'tolerance', 'seams', 'model_sha256'].includes(k)) &&
        seams.rotation_order === 'ZYX' && number(seams.tolerance) > 0 && seams.tolerance <= 0.0001 &&
        (!Object.hasOwn(seams, 'model_sha256') || seams.model_sha256 === hash), 'Invalid seam manifest');
    const cubes = new Set(model.elements.map(c => c.uuid));
    const edge = e => e.length === 2 && e.every(n => Number.isInteger(n) && n >= 0 && n < 8) &&
        [1, 2, 4].includes(e[0] ^ e[1]);
    check(Array.isArray(seams.seams) && seams.seams.length > 0 && seams.seams.length <= cubes.size * 12,
        'Invalid seam count');
    distinct(seams.seams, 'id');
    const pairs = new Set();
    return {tolerance: seams.tolerance, seams: seams.seams.map(item => {
        const {id, a, b, edge_a, edge_b} = item;
        check(Object.keys(item).every(k => ['id', 'a', 'b', 'edge_a', 'edge_b', 'expected_edge'].includes(k)),
            'Unexpected seam field');
        check(a !== b && cubes.has(a) && cubes.has(b) && edge(edge_a) && edge(edge_b), 'Invalid seam');
        const pair = [a + edge_a.toSorted().join(''), b + edge_b.toSorted().join('')].sort().join(':');
        check(!pairs.has(pair), 'Duplicate seam pair');
        pairs.add(pair);
        check(typeof id === 'string' && id.length <= 256, 'Invalid seam label');
        const result = {id: id.split('/').map(label).join('/'), a, b, edge_a, edge_b};
        if (Object.hasOwn(item, 'expected_edge')) {
            check(item.expected_edge.length === 2, 'Invalid target edge');
            result.expected = item.expected_edge.map(v => vector(v));
        }
        return result;
    })};
}
