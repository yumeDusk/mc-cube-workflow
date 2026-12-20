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

export function sample(clip, times, contacts) {
    if (clip) {
        if (!Modes.animate) Modes.options.animate.select();
        const active = Animation.all.find(a => a.uuid === clip);
        active.select();
        for (const a of Animation.all) a.playing = a === active;
        if (Animation.selected !== active) throw new Error('Animation selection failed');
    }
    const parts = Cube.all.map(c => {
        const mesh = c.mesh;
        mesh.geometry.computeBoundingBox();
        const {min, max} = mesh.geometry.boundingBox;
        const local = Array.from({length: 8}, (_, i) =>
            new THREE.Vector3(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z));
        return {id: c.uuid, mesh, local, posed: local.map(p => p.clone())};
    });
    const points = new Map(parts.map(p => [p.id, p.posed]));
    const bounds = new THREE.Box3();
    function endpointError(a, b, c, d) {
        return Math.min(Math.max(a.distanceTo(c), b.distanceTo(d)), Math.max(a.distanceTo(d), b.distanceTo(c)));
    }
    const frames = [];
    let worst = null;
    for (const t of times) {
        if (clip) {
            Timeline.setTime(t);
            Animator.preview();
            if (Math.abs(Timeline.time - t) > 1e-7 || Math.abs(Animation.selected.time - t) > 1e-7) {
                throw new Error('Timeline did not reach ' + t);
            }
        }
        Project.model_3d.updateWorldMatrix(true, true);
        let motion = 0;
        for (const p of parts) {
            for (let i = 0; i < 8; i++) {
                const v = p.posed[i].copy(p.local[i]).applyMatrix4(p.mesh.matrixWorld);
                if (!Number.isFinite(v.x + v.y + v.z)) throw new Error('Invalid vertex: ' + p.id);
                bounds.expandByPoint(v);
                if (p.start) motion = Math.max(motion, v.distanceTo(p.start[i]));
            }
            if (!p.start) p.start = p.posed.map(v => v.clone());
        }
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
    return {frames, worst, center: bounds.getCenter(new THREE.Vector3()).toArray(),
        span: bounds.min.distanceTo(bounds.max)};
}

export function capture(direction, center, span, time) {
    if (time !== null) {
        Timeline.setTime(time);
        Animator.preview();
    }
    const renderer = Preview.selected.renderer;
    const oldSize = renderer.getSize(new THREE.Vector2());
    const radius = span * 0.55;
    const camera = new THREE.OrthographicCamera(-radius, radius, radius, -radius, 0.01, span * 6 + 1);
    const focus = new THREE.Vector3(...center);
    camera.position.set(...direction).normalize().multiplyScalar(span * 2 + 0.1).add(focus);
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
            if (!count || count === size * size) throw new Error('Empty or opaque preview');
            image = {png: canvas.toDataURL().split(',')[1], pixels: count};
        });
        return image;
    } finally {
        renderer.setSize(oldSize.x, oldSize.y, false);
    }
}
