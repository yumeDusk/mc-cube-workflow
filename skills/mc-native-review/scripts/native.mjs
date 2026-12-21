export async function openProject(data) {
    if (ModelProject.all.length !== 0) throw new Error('Expected an empty isolated editor');
    newProject(Formats.bedrock);
    await Codecs.project.parse(data);
    const texture = Texture.all[0];
    await texture.img.decode();
    if (Texture.all.length !== 1 || texture.error || texture.img.naturalWidth !== data.resolution.width ||
        texture.img.naturalHeight !== data.resolution.height) throw new Error('Texture decode failed');
    if (Cube.all.length !== data.elements.length || Group.all.length !== data.groups.length ||
        Animation.all.length !== (data.animations ?? []).length || Format.id !== 'bedrock') {
        throw new Error('Unexpected native project structure');
    }
    Canvas.updateAll();
    return Blockbench.version;
}

export function saveProject() {
    return Codecs.project.compile({raw: true, bitmaps: true});
}

export async function closeProject() {
    Project.saved = true;
    await Project.close(true);
    if (ModelProject.all.length !== 0) throw new Error('Editor did not close the review copy');
}

export function exportBedrock() {
    const geometry = Codecs.bedrock.compile({raw: true});
    return {geometry: typeof geometry === 'string' ? JSON.parse(geometry) : geometry,
        animation: Animation.all.length ? Animator.buildFile(Animation.all) : null};
}

export function sample(clip, times, contacts, dynamics = null, follow = null, probes = null) {
    function select(id) {
        if (!Modes.animate) Modes.options.animate.select();
        const active = Animation.all.find(a => a.uuid === id);
        active.select();
        for (const a of Animation.all) a.playing = a === active;
        if (Animation.selected !== active) throw new Error('Animation selection failed');
    }
    if (clip) select(clip);
    const parts = Cube.all.map(c => {
        const mesh = c.mesh;
        mesh.geometry.computeBoundingBox();
        const {min, max} = mesh.geometry.boundingBox;
        const local = Array.from({length: 8}, (_, i) =>
            new THREE.Vector3(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z));
        return {id: c.uuid, mesh, local, posed: local.map(p => p.clone()), box: new THREE.Box3()};
    });
    const points = new Map(parts.map(p => [p.id, p.posed]));
    const bounds = new THREE.Box3();
    function endpointError(a, b, c, d) {
        return Math.min(Math.max(a.distanceTo(c), b.distanceTo(d)), Math.max(a.distanceTo(d), b.distanceTo(c)));
    }
    function pose(t) {
        if (clip) {
            Timeline.setTime(t);
            Animator.preview();
            if (Math.abs(Timeline.time - t) > 1e-7 || Math.abs(Animation.selected.time - t) > 1e-7) {
                throw new Error('Timeline did not reach ' + t);
            }
        }
        Project.model_3d.updateWorldMatrix(true, true);
        for (const p of parts) {
            for (let i = 0; i < 8; i++) {
                const v = p.posed[i].copy(p.local[i]).applyMatrix4(p.mesh.matrixWorld);
                if (!Number.isFinite(v.x + v.y + v.z)) throw new Error('Invalid vertex: ' + p.id);
            }
        }
    }
    function velocity(h, join = null) {
        const end = join?.exit ?? times.at(-1);
        const start = join?.enter ?? 0;
        function snapshot(t) {
            pose(t);
            return parts.map(p => p.posed.map(v => v.clone()));
        }
        const [last, c, d] = [end, end-h, end-2*h].map(snapshot);
        if (join) select(join.to);
        const [first, a, b] = [start, start+h, start+2*h].map(snapshot);
        let gap = 0, location = null;
        let worst = null, max_speed = 0, max_jump = 0, first_order_jump = 0;
        for (const [i, part] of parts.entries()) {
            for (let j = 0; j < 8; j++) {
                const error = first[i][j].distanceTo(last[i][j]);
                if (error > gap) {
                    gap = error;
                    location = {cube: part.id, corner: j};
                }
                const after = a[i][j].sub(first[i][j]).divideScalar(h);
                const before = c[i][j].sub(last[i][j]).divideScalar(-h);
                first_order_jump = Math.max(first_order_jump, after.distanceTo(before));
                after.multiplyScalar(2).addScaledVector(b[i][j].sub(first[i][j]), -0.5/h);
                before.multiplyScalar(2).addScaledVector(d[i][j].sub(last[i][j]), 0.5/h);
                const speed = Math.max(after.length(), before.length());
                const jump = after.distanceTo(before);
                const tolerance = 0.001 + speed * 0.001;
                if (!Number.isFinite(jump + speed)) throw new Error('Invalid velocity');
                max_speed = Math.max(max_speed, speed);
                max_jump = Math.max(max_jump, jump);
                if (!worst || jump / tolerance > worst.ratio) {
                    worst = {cube: part.id, corner: j, before: before.toArray(), after: after.toArray(),
                        jump, tolerance, ratio: jump / tolerance};
                }
            }
        }
        return {step: h, gap, location, max_speed, first_order_jump, max_jump, worst,
            ok: gap <= 0.0001 && worst.ratio <= 1};
    }
    if (dynamics?.join) return velocity(dynamics.step, dynamics.join);
    const selected = new Set(dynamics?.subjects);
    const epsilon = 0.00001;
    const overlaps = new Map();
    let candidates = 0, comparisons = 0;
    function axes(p) {
        const v = p.posed;
        p.half = [1, 2, 4].map(i => v[i].clone().sub(v[0]).multiplyScalar(0.5));
        p.center = v[0].clone().lerp(v[7], 0.5);
        p.dirs = p.half.map(e => e.clone().normalize());
        p.normals = p.dirs.map((e, i) => e.clone().cross(p.dirs[(i+1)%3]).normalize());
        if (!(Math.abs(p.normals[0].dot(p.dirs[2])) > 1e-10)) throw new Error('Degenerate pose: ' + p.id);
    }
    const cross = new THREE.Vector3(), delta = new THREE.Vector3();
    function depth(a, b, trace = null) {
        delta.subVectors(a.center, b.center);
        let minimum = Infinity;
        function test(axis) {
            let overlap = -Math.abs(delta.dot(axis));
            for (let i = 0; i < 3; i++) {
                overlap += Math.abs(a.half[i].dot(axis)) + Math.abs(b.half[i].dot(axis));
            }
            if (trace) {
                const sign = delta.dot(axis) > 0 ? -1 : 1;
                if (overlap < minimum) trace.normal = axis.clone().multiplyScalar(sign).toArray();
                for (let i = 0; i < 3; i++) {
                    const projection = 2 * sign * a.half[i].dot(axis);
                    if (Math.abs(projection) < 1e-12) continue;
                    const side = i + (projection > 0 ? 3 : 0);
                    const amount = (overlap + trace.margin) * trace.size[i] / Math.abs(projection);
                    trace.cuts[side] = Math.min(trace.cuts[side], amount);
                }
            }
            minimum = Math.min(minimum, overlap);
            return trace !== null || minimum > epsilon;
        }
        for (let i = 0; i < 3; i++) if (!test(a.normals[i]) || !test(b.normals[i])) return 0;
        for (const x of a.dirs) for (const y of b.dirs) {
            cross.crossVectors(x, y);
            if (cross.lengthSq() > 1e-20 && !test(cross.normalize())) return 0;
        }
        if (!Number.isFinite(minimum)) throw new Error('Invalid penetration depth');
        return minimum;
    }
    function scan(time) {
        const sorted = parts.toSorted((a, b) => a.box.min.x - b.box.min.x);
        for (const p of parts) axes(p);
        for (const [i, a] of sorted.entries()) {
            for (let j = i+1; j < sorted.length; j++) {
                const b = sorted[j];
                if (b.box.min.x >= a.box.max.x) break;
                if (++comparisons > 100000000) throw new Error('Collision sweep budget exceeded');
                if (!a.box.intersectsBox(b.box)) continue;
                if (selected.size && !selected.has(a.id) && !selected.has(b.id)) continue;
                if (++candidates > 5000000) throw new Error('Collision candidate budget exceeded');
                const value = depth(a, b);
                if (!value) continue;
                const [left, right] = a.id < b.id ? [a.id, b.id] : [b.id, a.id];
                const key = left + ':' + right;
                let row = overlaps.get(key);
                if (!row) {
                    if (overlaps.size >= 50000) throw new Error('Too many overlapping pairs');
                    row = {a: left, b: right, first: time, time, peak: value, samples: 0};
                    overlaps.set(key, row);
                }
                row.samples++;
                if (value > row.peak) Object.assign(row, {time, peak: value});
            }
        }
    }
    if (dynamics?.watch) {
        const {watch, margin} = dynamics;
        const index = new Map(parts.map(p => [p.id, p]));
        const active = new Set(watch.flatMap(w => [index.get(w.a), index.get(w.b)]));
        const rows = watch.map(() => ({gap: Infinity, cuts: Array(6).fill(0)}));
        for (const t of times) {
            pose(t);
            for (const p of active) axes(p);
            for (const [i, pair] of watch.entries()) {
                const a = index.get(pair.a), b = index.get(pair.b), row = rows[i];
                const trace = {margin, size: pair.size, cuts: Array(6).fill(Infinity)};
                const gap = -depth(a, b, trace);
                if (gap < row.gap) Object.assign(row, {gap, closest: t});
                if (gap < margin) {
                    for (let j = 0; j < 6; j++) row.cuts[j] = Math.max(row.cuts[j], trace.cuts[j]);
                }
                if (t === pair.time) {
                    const corners = part => part.posed.map(v => v.toArray());
                    row.snapshot = {a: corners(a), b: corners(b), normal: trace.normal, gap};
                }
            }
        }
        for (const row of rows) row.cuts = row.cuts.map(v => Number.isFinite(v) ? v : null);
        return rows;
    }
    const frames = [];
    const relative = probes ? Group.all.find(g => g.name === probes.anchor).mesh : null;
    const tracks = probes ? Object.fromEntries(probes.ids.map(id => [id, []])) : null;
    const motionStats = dynamics?.measure ? parts.map(p => ({
        cube: p.id, speed: 0, delta: 0, speed_time: null, delta_time: null
    })) : null;
    let frame = 0, previousTime = 0;
    function measure(t) {
        const dt = t-previousTime;
        if (frame && dt < 1e-6) throw new Error('Keys too close to velocity samples');
        for (const [i, p] of parts.entries()) {
            if (!frame) {
                p.previous = p.posed.map(v => v.clone());
                p.speed = p.posed.map(() => new THREE.Vector3());
                continue;
            }
            const row = motionStats[i];
            for (let j = 0; j < 8; j++) {
                delta.subVectors(p.posed[j], p.previous[j]).divideScalar(dt);
                const speed = delta.length(), change = delta.distanceTo(p.speed[j]);
                if (speed > row.speed) Object.assign(row, {speed, speed_time: t});
                if (frame > 1 && change > row.delta) Object.assign(row, {delta: change, delta_time: previousTime});
                p.speed[j].copy(delta);
                p.previous[j].copy(p.posed[j]);
            }
        }
        previousTime = t;
        frame++;
    }
    let worst = null;
    for (const t of times) {
        pose(t);
        if (motionStats) measure(t);
        if (relative) {
            const inverse = relative.matrixWorld.clone().invert();
            for (const id of probes.ids) {
                const v = points.get(id);
                const center = v[0].clone().lerp(v[7], 0.5).applyMatrix4(inverse);
                tracks[id].push(center.toArray());
            }
        }
        let motion = 0;
        for (const p of parts) {
            bounds.union(p.box.setFromPoints(p.posed));
            if (!p.start) p.start = p.posed.map(v => v.clone());
            for (let i = 0; i < 8; i++) motion = Math.max(motion, p.posed[i].distanceTo(p.start[i]));
        }
        if (dynamics) scan(t);
        let gap = 0;
        for (const s of contacts?.seams ?? []) {
            const a = points.get(s.a), b = points.get(s.b);
            const [i, j] = s.edge_a, [k, l] = s.edge_b;
            let error = endpointError(a[i], a[j], b[k], b[l]);
            let length = Math.min(a[i].distanceTo(a[j]), b[k].distanceTo(b[l]));
            if (!clip && s.expected) {
                const [u, v] = s.expected.map(p => new THREE.Vector3(...p));
                length = Math.min(length, u.distanceTo(v));
                error = Math.max(error, endpointError(a[i], a[j], u, v), endpointError(b[k], b[l], u, v));
            }
            if (length <= 2 * contacts.tolerance) throw new Error('Edge too short: ' + s.id);
            gap = Math.max(gap, error);
            if (!worst || error > worst.gap) worst = {id: s.id, gap: error, time: t};
        }
        frames.push({time: t, motion, gap: contacts ? gap : null});
    }
    let anchor = null;
    if (follow) {
        const box = new THREE.Box3();
        for (const id of follow.cubes) for (const v of points.get(id)) box.expandByPoint(v);
        const mesh = Group.all.find(g => g.name === follow.name).mesh;
        anchor = {name: follow.name, inverse: mesh.matrixWorld.clone().invert().toArray(),
            center: box.getCenter(new THREE.Vector3()).toArray(), span: box.min.distanceTo(box.max)};
    }
    return {frames, worst, anchor, tracks, motionStats, velocity: dynamics?.step ? velocity(dynamics.step) : null,
        scan: dynamics ? {epsilon, candidates, pairs: [...overlaps.values()]} : null,
        center: bounds.getCenter(new THREE.Vector3()).toArray(),
        span: bounds.min.distanceTo(bounds.max)};
}

export function capture(direction, center, span, time, anchor = null, clip = null) {
    if (clip && Animation.selected?.uuid !== clip) {
        const active = Animation.all.find(a => a.uuid === clip);
        active.select();
        for (const a of Animation.all) a.playing = a === active;
        if (Animation.selected !== active) throw new Error('Preview selection failed');
    }
    if (time !== null) {
        Timeline.setTime(time);
        Animator.preview();
        if (Math.abs(Animation.selected.time - time) > 1e-7) throw new Error('Preview time mismatch');
    }
    const renderer = Preview.selected.renderer;
    const oldSize = renderer.getSize(new THREE.Vector2());
    const radius = span * 0.55;
    const camera = new THREE.OrthographicCamera(-radius, radius, radius, -radius, 0.01, span * 6 + 1);
    const focus = new THREE.Vector3(...center);
    const offset = new THREE.Vector3(...direction).normalize();
    if (anchor) {
        Project.model_3d.updateWorldMatrix(true, true);
        const mesh = Group.all.find(g => g.name === anchor.name).mesh;
        const delta = mesh.matrixWorld.clone().multiply(new THREE.Matrix4().fromArray(anchor.inverse));
        focus.applyMatrix4(delta);
        offset.transformDirection(delta);
        camera.up.transformDirection(delta);
    }
    camera.position.copy(offset).multiplyScalar(span * 2 + 0.1).add(focus);
    camera.lookAt(focus);
    const size = 512;
    let image;
    try {
        const logical = size / renderer.getPixelRatio();
        renderer.setSize(logical, logical, false);
        Canvas.withoutGizmos(() => {
            renderer.render(Canvas.scene, camera);
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = size;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(renderer.domElement, 0, 0, size, size);
            const pixels = ctx.getImageData(0, 0, size, size).data;
            let count = 0;
            for (let i = 3; i < pixels.length; i += 4) if (pixels[i]) count++;
            if (!count || (!anchor && count === size * size)) throw new Error('Empty or opaque preview');
            image = {png: canvas.toDataURL().split(',')[1], pixels: count};
        });
        return image;
    } finally {
        renderer.setSize(oldSize.x, oldSize.y, false);
    }
}
