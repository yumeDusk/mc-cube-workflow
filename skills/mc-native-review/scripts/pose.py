from uuid import uuid5, UUID

import numpy as np
from scipy.optimize import minimize, linprog
from scipy.sparse import coo_matrix, block_diag, vstack, hstack, eye
from scipy.spatial.transform import Rotation


def require(ok, message):
    if not ok:
        raise ValueError(message)


def rotation(x):
    return Rotation.from_euler("xyz", x, degrees=True).as_matrix()


def apply(r, v):
    return (r @ v[..., None])[..., 0]


def gap(a, b):
    x, u, h = a
    y, v, k = b
    cross = np.cross(u[:, :, None], v[:, None]).reshape(len(x), 9, 3)
    lengths = np.linalg.norm(cross, axis=2)
    axes = np.concatenate((u, v, cross / np.maximum(lengths[..., None], 1e-10)), axis=1)
    span = np.abs(axes @ u.transpose(0, 2, 1)) @ h[..., None]
    span += np.abs(axes @ v.transpose(0, 2, 1)) @ k[..., None]
    z = (np.abs(axes @ (x-y)[..., None]) - span)[..., 0]
    z[:, 6:][lengths < 1e-9] = -np.inf
    return z.max(axis=1)


def keys(track):
    frames = sorted(track["keyframes"], key=lambda k: k["time"])
    require(all(k["channel"] == "rotation" for k in frames), "Expected rotation-only tracks")
    return [k["time"] for k in frames], np.array([[float(k["data_points"][0][a]) for a in "xyz"] for k in frames])


class Rig:
    def __init__(self, model, anchor, branches):
        groups = {g["uuid"]: g for g in model["groups"]}
        elements = {c["uuid"]: c for c in model["elements"]}
        require(len(model["animations"]) == 1, "Expected one loop")
        clip, = model["animations"]
        require(clip["loop"] == "loop", "Expected a looping animation")
        tracks = clip["animators"]
        self.roots, self.flex, self.names, self.ids = [], [], [], []
        pivots, hinges, axes, angles = [], [], [], []
        owners, centers, boxes, extents = [], [], [], []
        self.times = None
        found = set()

        def read(uid):
            times, values = keys(tracks[uid])
            if self.times is None:
                require(6 <= len(times) <= 121 and times[0] == 0 and times[-1] == clip["length"]
                        and np.ptp(np.diff(times)) < 1e-9, "Expected 6-121 uniform loop keys")
                self.times = np.array(times)
            require(np.array_equal(times, self.times), "Mismatched key times")
            return values

        def walk(nodes, active=False, selected=False, root=-1, basis=np.eye(3), shift=np.zeros(3), hinged=False):
            for node in nodes:
                if isinstance(node, str):
                    if active:
                        c = elements[node]
                        f, t, o = map(np.array, (c["from"], c["to"], c["origin"]))
                        rot = rotation(c.get("rotation", [0,0,0]))
                        centers.append(basis @ (rot @ ((f+t)/2-o) + o) + shift)
                        boxes.append((basis @ rot).T)
                        extents.append((t-f)/2)
                        owners.append((root, hinged))
                        self.ids.append(node)
                    continue
                uid = node["uuid"]
                g = groups[uid]
                name = g["name"]
                if not active:
                    walk(node["children"], name == anchor)
                    continue
                if name in branches:
                    require(not selected, "Overlapping branches")
                    found.add(name)
                chosen = selected or name in branches
                o = np.array(g["origin"])
                r = rotation(g.get("rotation", [0,0,0]))
                offset = shift + basis @ (o - r @ o)
                if uid not in tracks:
                    walk(node["children"], True, chosen, root, basis @ r, offset, hinged)
                elif chosen and root == -1:
                    require(np.allclose(basis, np.eye(3)) and np.allclose(shift, 0) and np.allclose(r, basis),
                            "Animated roots require neutral parent frames")
                    self.roots.append(uid)
                    self.names.append(name)
                    self.flex.append(None)
                    pivots.append(o)
                    hinges.append(o)
                    axes.append(np.zeros(3))
                    angles.append(np.column_stack((read(uid), np.zeros((len(self.times), 4)))))
                    walk(node["children"], True, True, len(pivots)-1)
                else:
                    require(chosen and root >= 0 and self.flex[root] is None and np.allclose(r, np.eye(3)),
                            "Unselected motion or unsupported joint inside anchor")
                    values = read(uid)
                    active_axes = np.flatnonzero(np.max(np.abs(values), axis=0) > 0)
                    require(len(active_axes) == 1, "Expected one moving hinge axis")
                    axis = active_axes[0]
                    hinges[root] = basis @ o + shift
                    axes[root] = basis[:, axis]
                    self.flex[root] = uid, int(axis)
                    angles[root][:, 6] = values[:, axis]
                    walk(node["children"], True, True, root, basis, shift, True)

        walk(model["outliner"])
        require(found == set(branches) and 1 <= len(self.roots) <= 96, "Unknown branches or root count")
        require(2 <= len(centers) <= 2048, "Invalid constraint island size")
        self.base = np.array(angles)
        self.pivot, self.hinge, self.axis = map(np.array, (pivots, hinges, axes))
        self.center, self.box, self.half = map(np.array, (centers, boxes, extents))
        self.owner = np.array([a for a, b in owners])
        self.bent = np.array([b for a, b in owners])
        self.tips = []
        for i, p in enumerate(self.pivot):
            members = np.where(self.owner == i)[0]
            require(len(members), "Empty animated group")
            self.tips.append(members[np.linalg.norm(self.center[members]-p, axis=1).argmax()])

    def pose(self, indices, params):
        owner = self.owner[indices]
        o = self.pivot[owner]
        h = self.hinge[owner]
        root = rotation(params[:, :3])
        bend = Rotation.from_rotvec(self.axis[owner] * np.radians(params[:, 6:7]) *
                                    self.bent[indices, None]).as_matrix()
        rot = root @ bend
        mid = apply(rot, self.center[indices]-h) + apply(root, h-o) + o + params[:, 3:6]
        fixed = owner < 0
        mid[fixed] = self.center[indices[fixed]]
        rot[fixed] = np.eye(3)
        return mid, self.box[indices] @ rot.transpose(0, 2, 1), self.half[indices]

    def pairs(self):
        i, j = np.triu_indices(len(self.owner), 1)
        radii = np.linalg.norm(self.half, axis=1)
        possible = ((self.owner[i] != self.owner[j]) | (self.bent[i] != self.bent[j]))
        possible &= np.linalg.norm(self.center[i]-self.center[j], axis=1) < radii[i]+radii[j]+0.7
        i, j = i[possible], j[possible]
        require(0 < len(i) < 60000, "Constraint budget exceeded or no nearby parts")
        def box(k):
            return self.center[k], self.box[k], self.half[k]
        rest = gap(box(i), box(j))
        keep = rest < 0.45
        require(keep.any(), "No nearby constraints")
        return i[keep], j[keep], rest[keep]


def harmonic(times):
    a = 2*np.pi*times/times[-1]
    basis = np.stack([np.ones(len(a)), np.sin(a), np.cos(a), np.sin(2*a)*.55, np.cos(2*a)*.55], axis=1)
    basis[-1] = basis[0]
    step = (basis[1]-basis[-2])/2
    basis[1], basis[-2] = basis[0]+step, basis[0]-step
    return basis


def project(matrix, bound, penalty):
    trans = matrix.T.tocsr()
    def dual(z):
        x = trans @ z
        grad = matrix @ x + penalty*z
        return 0.5 * np.dot(z, grad) - np.dot(z, bound), grad-bound
    sol = minimize(dual, np.zeros(len(bound)), method="L-BFGS-B", jac=True,
                   bounds=[(0, None)]*len(bound), options={"maxiter": 500, "ftol": 1e-13})
    return trans @ sol.x


def bounded_step(jac, bound):
    m, n = jac.shape
    unit = eye(n)
    rows = vstack([hstack([-jac, coo_matrix((m,n)), -np.ones((m,1))]),
                   hstack([unit, -unit, coo_matrix((n,1))]),
                   hstack([-unit, -unit, coo_matrix((n,1))])], format="csr")
    rhs = np.r_[-bound, np.zeros(2*n)]
    weights = np.r_[np.zeros(n), np.full(n, 1e-5), 1.]
    result = linprog(weights, rows, rhs, bounds=[(-1,1)]*n+[(0,None)]*(n+1),
                     options={"time_limit": 10, "primal_feasibility_tolerance":1e-9,
                              "dual_feasibility_tolerance":1e-10})
    require(result.success, "Joint pose step failed")
    return result.x[:n]


def swing_constraints(rig, params, basis, scale):
    ids = np.repeat(rig.tips, len(basis))
    def trace(data, center=True):
        points = rig.pose(ids, data.reshape(-1, 7))[0].reshape(*data.shape[:2], 3)[:, :-1]
        return points - points.mean(axis=1, keepdims=True) if center else points
    reference = trace(rig.base)
    error = trace(params) - reference
    changes = []
    for k in range(7):
        d = np.eye(7)[k]*scale[k]*1e-4
        diff = trace(params+d,False)-trace(params-d,False)
        changes.append(diff / 2e-4)
    ref2 = (reference**2).sum(axis=(1,2))
    require(np.all(ref2 > 1e-10), "Stationary tip or invalid motion reference")
    if basis.shape[1] > 5:
        slopes = np.einsum("krtc,tf->rtckf", changes, basis[:-1])
        slopes -= slopes.mean(axis=1,keepdims=True)
        blocks = [coo_matrix(block.reshape(-1,7*len(basis[0]))) for block in slopes]
        matrix = block_diag(blocks,format="csr")
        limit = np.sqrt(ref2[:,None,None]/len(basis[:-1]))*.09
        projection = np.einsum("rtckf,rtc->rkf",slopes,reference)/ref2[:,None,None]
        projected = block_diag([coo_matrix(row.reshape(1,-1)) for row in projection])
        delta = (reference*error).sum(axis=(1,2))/ref2
        return vstack([matrix,-matrix,projected,-projected]), np.r_[
            (-limit-error).ravel(),(error-limit).ravel(),-.012-delta,delta-.012]
    err = np.sqrt((error**2).sum(axis=(1,2))/ref2)
    test = np.stack([reference, -reference, -error/np.maximum(err[:,None,None], 1e-6)], axis=1)
    test /= ref2[:,None,None,None]
    slopes = np.einsum("ritc,krtc,tf->rikf", test, changes, basis[:-1])
    delta = (reference*error).sum(axis=(1,2))/ref2
    limit = np.column_stack((-.045-delta, delta-.045, err-.145))
    blocks = [coo_matrix(block) for block in slopes.reshape(len(rig.roots), 3, -1)]
    return block_diag(blocks, format="csr"), limit.ravel()


def joint_basis(rigs):
    if len(rigs) == 1:
        return [harmonic(rigs[0].times)]
    blocks = []
    for j, rig in enumerate(rigs):
        local = harmonic(rig.times)
        block = np.zeros((len(local), 1+4*len(rigs)))
        block[:, 0] = 1
        block[:, 1+4*j:5+4*j] = (local[:,1:]-local[0,1:])*.65
        blocks.append(block)
    return blocks


def solve(rig, log, fps=120, peak_budget=.01):
    return joint_solve([rig], log, fps, peak_budget)[0]


def joint_solve(rigs, log, fps=120, peak_budget=.01):
    require(1 <= len(rigs) <= 8, "Expected 1-8 loops")
    rig = rigs[0]
    require(all((r.roots,r.flex,r.ids) == (rig.roots,rig.flex,rig.ids)
            for r in rigs), "Clips require matching roots and hinge axes")
    a, b, rest = rig.pairs()
    moving = rest >= -1e-5
    blocks = joint_basis(rigs)
    basis = np.vstack(blocks)
    base = np.concatenate([r.base for r in rigs], axis=1)
    ends = np.cumsum([0]+[len(block) for block in blocks])
    spans = [slice(x,y) for x,y in zip(ends,ends[1:])]
    scale = np.array([.8, .8, .8, .038, .038, .038, 2.0])
    shape = (len(rig.roots), 7, len(basis[0]))
    require(len(rigs) == 1 or len(rig.roots)*len(basis)*shape[2] <= 100000,
            "Joint motion budget exceeded")
    coeff = np.zeros(shape)
    require(len(a)*len(basis) <= 500000, "Too many nearby constraints")

    def values():
        return base + np.einsum("ijk,tk->itj", coeff, basis)*scale

    def sample(params, select):
        i, j = a[select], b[select]
        indices, inverse = np.unique(np.r_[i,j], return_inverse=True)
        i, j = np.split(inverse,2)
        frames = []
        for p in params.transpose(1,0,2):
            boxes = rig.pose(indices, p[rig.owner[indices]])
            frames.append(gap(tuple(v[i] for v in boxes), tuple(v[j] for v in boxes)))
        return np.array(frames)

    select = np.arange(len(a))
    original = sample(values(), select)
    margin = .92 if len(rigs)>1 else .5
    targets = np.array([np.where(moving, np.clip(rest*.35, 0.00001, .0006),
                                 original[span].min(axis=0)-peak_budget*margin) for span in spans])
    clip_index = np.repeat(np.arange(len(rigs)), np.diff(ends))
    blend = np.eye(len(basis))
    for step in range(18):
        keys_now = values()
        if step == 5:
            grids = [np.unique(np.r_[r.times,np.arange(0,r.times[-1],1/fps)]) for r in rigs]
            current = sample(keys_now, select)
            closest = np.array([current[s].min(axis=0) for s in spans])
            near = targets+.025 if len(rigs)>1 else np.where(moving, .008, targets+.003)
            select = np.flatnonzero((closest < near).any(axis=0))
            if not len(select):
                break
            clip_index = np.repeat(np.arange(len(rigs)), [len(g) for g in grids])
            require(len(select)*len(clip_index) < 800000 and len(clip_index)*len(basis) < 5000000,
                    "Subframe budget exceeded")
            blend = block_diag([coo_matrix(np.array([np.interp(g,r.times,x)
                                for x in np.eye(len(r.times))]).T) for r,g in zip(rigs,grids)]).toarray()
        params = blend @ keys_now
        signed = original if step == 0 else sample(params, select)
        loss = targets[clip_index[:,None],select] - signed
        count = int(((signed.min(axis=0) < -1e-5) & moving[select]).sum())
        log.append(dict(step=step, phase="keys" if step < 5 else "nearby_samples",
                        pairs=count, residual=float(loss.max())))
        if step >= 5 and count == 0 and loss.max() < .00005:
            break
        if len(rigs) > 1:
            peaks = []
            for j in range(len(rigs)):
                for rows in np.array_split(np.flatnonzero(clip_index == j),len(rigs[j].times)):
                    peaks.append(rows[np.argmax(loss[rows],axis=0)])
            t = np.concatenate(peaks)
            pair = np.tile(np.arange(len(select)),len(peaks))
            active = loss[t,pair] > (-.004 if step < 3 else -.0015)
            t, pair = t[active],pair[active]
        else:
            t, pair = np.where(loss > (-.001 if step<5 else 0))
        if step < 5 and not len(t):
            continue
        require(len(t) and len(t) <= 16000, "Constraint count out of range")
        i, j = a[select[pair]], b[select[pair]]
        left, right = rig.owner[i], rig.owner[j]
        p, q = params[left,t], params[right,t]
        x, y = rig.pose(i,p), rig.pose(j,q)
        rows, cols, data = [], [], []
        evaluated = (blend @ basis)[t]
        for ids, owner, v, box in [(i,left,p,y), (j,right,q,x)]:
            for k in range(7):
                d = np.eye(7)[k]*scale[k]*1e-4
                slope = (gap(rig.pose(ids,v+d),box)-gap(rig.pose(ids,v-d),box)) / 2e-4
                live = np.where((owner >= 0) & (np.abs(slope) > 1e-10))[0]
                rows.append(np.repeat(live, shape[2]))
                cols.append(((owner[live,None]*7+k)*shape[2]+np.arange(shape[2])).ravel())
                data.append((slope[live,None]*evaluated[live]).ravel())
        jac = coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                         shape=(len(t), coeff.size)).tocsr()
        constraints = [swing_constraints(r, keys_now[:,span], block, scale)
                       for r,span,block in zip(rigs,spans,blocks)]
        swing = vstack([s for s,_ in constraints])
        limits = np.concatenate([v for _,v in constraints])
        weight = 1. if len(rigs)>1 else .1
        jac = vstack([jac, swing*weight],format="csr")
        bound = np.r_[loss[t,pair], limits*weight]
        if len(rigs) > 1:
            delta = bounded_step(jac, bound)
            coeff += delta.reshape(shape)*.75
            continue
        if step < 4:
            bound += jac @ coeff.ravel()
        solution = project(jac, bound, 1e-6 if step < 4 else 1e-8)
        if step < 4:
            coeff += (solution.reshape(shape)-coeff) * (1 if step == 0 else .7)
        else:
            coeff += solution.reshape(shape)
    result = values().round(6)
    results = []
    for span in spans:
        part = result[:,span]
        part[:,-1] = part[:,0]
        part[:,-2] = 2*part[:,0]-part[:,1]
        results.append(part)
    return results


def motion(names, a, b):
    require(a.shape == b.shape and np.isfinite([a,b]).all(), "Invalid sampled motion")
    x, y = a-a.mean(axis=0), b-b.mean(axis=0)
    rms = lambda v: np.sqrt((v*v).sum(axis=(0,2))/len(v))
    require(np.all(rms(x)>1e-6) and np.all(rms(y)>1e-6), "Missing swing")
    ratio = rms(y)/rms(x)
    corr = (x*y).sum(axis=(0,2))/(len(x)*rms(x)*rms(y))
    delta = np.linalg.norm(a-b,axis=2).max(axis=0)
    return {n: dict(ratio=float(r), correlation=float(c), deviation=float(d),
                    before_rms=float(old), after_rms=float(new))
            for n,r,c,d,old,new in zip(names,ratio,corr,delta,rms(x),rms(y))}


def check_motion(scores, max_tip):
    for name, score in scores.items():
        require(.9 <= score["ratio"] <= 1.1 and score["correlation"] >= .97,
                "Motion retention check failed: "+name)
        require(max_tip is None or score["deviation"] <= max_tip, "Tip deviation exceeded: "+name)


def bake(model, rig, result, index=0):
    tracks = model["animations"][index]["animators"]
    for i, uid in enumerate(rig.roots):
        def update(bone, values):
            frames = sorted(tracks[bone]["keyframes"], key=lambda k: k["time"])
            for key, point in zip(frames, values):
                key["data_points"] = [{a: format(v, ".6f") for a,v in zip("xyz",point)}]
        if np.max(np.abs(result[i]-rig.base[i])) < 1e-10:
            continue
        update(uid, result[i,:,:3])
        if rig.flex[i]:
            hinge, axis = rig.flex[i]
            rot = np.zeros((len(rig.times),3))
            rot[:,axis] = result[i,:,6]
            update(hinge, rot)
        position = result[i,:,3:6]
        if np.max(np.abs(position)) > 1e-10:
            namespace = UUID(model["animations"][index]["uuid"]) if len(model["animations"]) > 1 else UUID(uid)
            for time, point in zip(rig.times, position):
                token = (uid if len(model["animations"]) > 1 else "")+"offset:"+str(time)
                tracks[uid]["keyframes"].append(dict(uuid=str(uuid5(namespace,token)),
                    channel="position",time=float(time),interpolation="linear",
                    data_points=[{a: format(v, ".6f") for a,v in zip("xyz",point)}]))
