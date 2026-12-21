export function contactSheet(rows) {
    const vec = a => new THREE.Vector3(...a);
    const edges = points => points.flatMap((p, i) => [1, 2, 4].filter(k => !(k & i)).map(k => [p, points[i+k]]));
    function clipped(a, b) {
        const basis = [1, 2, 4].map(i => b[i].clone().sub(b[0]));
        const world = new THREE.Matrix4().makeBasis(...basis).setPosition(b[0]);
        const local = world.clone().invert();
        const hits = [];
        for (const [p, q] of edges(a)) {
            const start = p.clone().applyMatrix4(local);
            const step = q.clone().applyMatrix4(local).sub(start);
            let lo = 0, hi = 1;
            for (const k of ['x', 'y', 'z']) {
                if (Math.abs(step[k]) < 1e-12) {
                    if (start[k] < 0 || start[k] > 1) hi = -1;
                } else {
                    const t = -start[k] / step[k], u = (1-start[k]) / step[k];
                    lo = Math.max(lo, Math.min(t, u));
                    hi = Math.min(hi, Math.max(t, u));
                }
            }
            if (hi >= lo) hits.push(p.clone().lerp(q, lo), p.clone().lerp(q, hi));
        }
        return hits;
    }
    function hull(points) {
        const sorted = points.sort(([x, y], [u, v]) => x-u || y-v);
        function chain(list) {
            const stack = [];
            for (const [x, y] of list) {
                while (stack.length >= 2) {
                    const [a, b] = stack.at(-2), [c, d] = stack.at(-1);
                    if ((c-a)*(y-b) > (d-b)*(x-a)) break;
                    stack.pop();
                }
                stack.push([x, y]);
            }
            return stack.slice(0, -1);
        }
        const path = new Path2D();
        for (const [x, y] of [...chain(sorted), ...chain(sorted.reverse())]) path.lineTo(x, y);
        path.closePath();
        return path;
    }
    const canvas = document.createElement('canvas');
    canvas.width = 1080;
    canvas.height = 54 + rows.length * 202;
    const ctx = canvas.getContext('2d');
    const colors = ['#54d7ec', '#ffbe62'];
    function text(s, x, y, color = '#e7ecf3', size = 15, width = 260) {
        ctx.fillStyle = color;
        ctx.font = '600 ' + size + 'px Segoe UI, sans-serif';
        ctx.fillText(s, x, y, width);
    }
    function paint(path, color) {
        ctx.fillStyle = color + '47';
        ctx.fill(path);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.7;
        ctx.stroke(path);
    }
    ctx.fillStyle = '#14181e';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    text('Blockbench   /   ' + Animation.selected.name, 20, 33, '#ffffff', 19, 430);
    text('峰值剖面', 477, 33);
    text(rows[0].after ? '同帧复测' : '剖面定位', 776, 33);
    const renderer = Preview.selected.renderer;
    const size = renderer.getSize(new THREE.Vector2());
    try {
        const logical = 384 / renderer.getPixelRatio();
        renderer.setSize(logical, logical, false);
        for (const [i, row] of rows.entries()) {
            const {before, after} = row;
            const a = before.a.map(vec), b = before.b.map(vec);
            const hits = [...clipped(a,b), ...clipped(b,a)];
            if (!hits.length) throw new Error('No intersection to illustrate');
            const center = hits.reduce((s,p) => s.add(p), new THREE.Vector3()).divideScalar(hits.length);
            const u = vec(before.normal);
            let v = hits.map(p => p.clone().sub(center).projectOnPlane(u))
                .sort((p,q) => q.lengthSq() - p.lengthSq())[0].normalize();
            if (after) {
                const fixed = after.a.map(vec);
                const moved = new THREE.Vector3();
                for (const k of [1,2,4]) {
                    const axis = a[k].clone().sub(a[0]);
                    const fraction = center.clone().sub(a[0]).dot(axis) / axis.lengthSq();
                    moved.addScaledVector(axis, (fraction > 0.5 ? fixed[k].clone().sub(a[k]) :
                        fixed[0].clone().sub(a[0])).dot(axis) / axis.lengthSq());
                }
                moved.projectOnPlane(u);
                if (moved.length() > -before.gap*0.2) v = moved.normalize();
            }
            const n = u.clone().cross(v).normalize();
            if (n.lengthSq() < 0.99) throw new Error('Invalid contact section');
            const box = new THREE.Box3().setFromPoints([...a,...b]);
            const span = box.min.distanceTo(box.max);
            const width = Math.max(span * 0.035, -before.gap * 8);
            const top = 54 + i*202;
            ctx.fillStyle = i%2 ? '#20262f' : '#1b2129';
            ctx.fillRect(0,top,1080,201);
            text('#' + (row.number) + '     ' + row.time.toFixed(4) + ' s', 205, top+32);
            text(row.name_a, 205, top+66, colors[0], 17, 246);
            text(row.name_b, 205, top+92, colors[1], 17, 246);
            text('穿入  ' + (-before.gap).toFixed(6), 205, top+132, '#ff8085', 16);
            text('命中  ' + row.samples + ' / ' + row.total + '  采样点', 205, top+163, '#acbccb');
            Timeline.setTime(row.time);
            Animator.preview();
            if (Math.abs(Animation.selected.time - row.time) > 1e-7) throw new Error('Location time mismatch');
            const cam = new THREE.OrthographicCamera(-span, span, span, -span, 0.01, span*12+1);
            cam.position.copy(center).addScaledVector(new THREE.Vector3(-0.48,0.18,-1), span*5);
            cam.lookAt(center);
            cam.updateMatrixWorld();
            Canvas.withoutGizmos(() => {
                renderer.render(Canvas.scene, cam);
                ctx.drawImage(renderer.domElement, 10, top+10, 182, 182);
            });
            for (const [k, points] of [a,b].entries()) {
                paint(hull(points.map(p => {
                    const q = p.clone().project(cam);
                    return [101 + q.x*91, top+101 - q.y*91];
                })), colors[k]);
            }
            ctx.fillStyle = '#ff4c60';
            ctx.beginPath();
            ctx.arc(101, top+101, 4, 0, Math.PI*2);
            ctx.fill();
            function section(snapshot, x, scale) {
                ctx.save();
                ctx.translate(x+140, top+85);
                ctx.beginPath();
                ctx.rect(-140,-74,280,148);
                ctx.clip();
                ctx.fillStyle = '#10151c';
                ctx.fillRect(-140,-74,280,148);
                const paths = [snapshot.a,snapshot.b].map(corners => {
                    const points = [];
                    for (const [p,q] of edges(corners.map(vec))) {
                        const l = p.clone().sub(center), r = q.clone().sub(center);
                        const s = l.dot(n), t = r.dot(n);
                        if (s*t > 0) continue;
                        const hit = l.lerp(r, s === t ? 0 : s/(s-t));
                        points.push([hit.dot(u)*scale,-hit.dot(v)*scale]);
                    }
                    return hull(points);
                });
                paths.forEach((path,k) => paint(path,colors[k]));
                ctx.clip(paths[0]);
                ctx.fillStyle = '#ff465b';
                ctx.fill(paths[1]);
                ctx.restore();
            }
            section(before,477,280/width);
            section(after ?? before,776,280/(after ? width : span*1.1));
            text('视宽  ' + width.toFixed(4), 477, top+184, '#acbccb', 14);
            if (after) text('采样最小间距下界  ' + row.gap.toFixed(6), 776, top+184,
                row.gap >= row.clearance ? '#65e4bc' : '#ff8085', 14);
            else text('红色为实体交叠区域', 776, top+184, '#acbccb', 14);
        }
        return canvas.toDataURL().split(',')[1];
    } finally {
        renderer.setSize(size.x, size.y, false);
    }
}
