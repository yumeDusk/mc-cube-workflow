from uuid import uuid5, UUID

import numpy as np
from scipy.optimize import minimize
from scipy.sparse import coo_matrix, block_diag, vstack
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
        require(2 <= len(centers) <= 1400, "Invalid constraint island size")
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
    err = np.sqrt((error**2).sum(axis=(1,2))/ref2)
    test = np.stack([reference, -reference, -error/np.maximum(err[:,None,None], 1e-6)], axis=1)
    test /= ref2[:,None,None,None]
    slopes = np.einsum("ritc,krtc,tf->rikf", test, changes, basis[:-1])
    delta = (reference*error).sum(axis=(1,2))/ref2
    limit = np.column_stack((-.045-delta, delta-.045, err-.145))
    blocks = [coo_matrix(block) for block in slopes.reshape(len(rig.roots), 3, -1)]
    return block_diag(blocks, format="csr"), limit.ravel()


def solve(rig, log, fps=120, peak_budget=.01):
    a, b, rest = rig.pairs()
    moving = rest >= -1e-5
    basis = harmonic(rig.times)
    scale = np.array([.8, .8, .8, .038, .038, .038, 2.0])
    shape = (len(rig.roots), 7, len(basis[0]))
    coeff = np.zeros(shape)
    indices = np.arange(len(rig.owner))
    require(len(a)*len(basis) <= 500000, "Too many nearby constraints")

    def values():
        return rig.base + np.einsum("ijk,tk->itj", coeff, basis)*scale

    def sample(params, select):
        i, j = a[select], b[select]
        frames = []
        for p in params.transpose(1,0,2):
            boxes = rig.pose(indices, p[rig.owner])
            frames.append(gap(tuple(v[i] for v in boxes), tuple(v[j] for v in boxes)))
        return np.array(frames)

    select = np.arange(len(a))
    original = sample(values(), select)
    targets = np.where(moving, np.clip(rest*.35, 0.00001, .0006), original.min(axis=0)-peak_budget*.5)
    blend = np.eye(len(basis))
    for step in range(18):
        keys_now = values()
        if step == 5:
            times = np.unique(np.r_[rig.times,np.arange(0,rig.times[-1],1/fps)])
            blend = np.array([np.interp(times,rig.times,x) for x in np.eye(len(basis))]).T
            closest = sample(keys_now, select).min(axis=0)
            select = np.flatnonzero(closest < np.where(moving, .008, targets+.003))
            if not len(select):
                break
            require(len(select)*len(times) < 800000, "Subframe budget exceeded")
        params = blend @ keys_now
        signed = original if step == 0 else sample(params, select)
        loss = targets[select] - signed
        count = int(((signed.min(axis=0) < -1e-5) & moving[select]).sum())
        log.append(dict(step=step, phase="keys" if step < 5 else "nearby_samples",
                        pairs=count, residual=float(loss.max())))
        if step >= 5 and count == 0 and loss.max() < .00005:
            break
        t, pair = np.where(loss > (-.001 if step<5 else 0))
        if step < 5 and not len(t):
            continue
        require(len(t) and len(t) <= 16000, "Constraint count out of range")
        i, j = a[select[pair]], b[select[pair]]
        left, right = rig.owner[i], rig.owner[j]
        p, q = params[left,t], params[right,t]
        x, y = rig.pose(i,p), rig.pose(j,q)
        rows, cols, data = [], [], []
        for ids, owner, v, box in [(i,left,p,y), (j,right,q,x)]:
            for k in range(7):
                d = np.eye(7)[k]*scale[k]*1e-4
                slope = (gap(rig.pose(ids,v+d),box)-gap(rig.pose(ids,v-d),box)) / 2e-4
                live = np.where((owner >= 0) & (np.abs(slope) > 1e-10))[0]
                rows.append(np.repeat(live, shape[2]))
                cols.append(((owner[live,None]*7+k)*shape[2]+np.arange(shape[2])).ravel())
                data.append((slope[live,None]*(blend @ basis)[t[live]]).ravel())
        jac = coo_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                         shape=(len(t), coeff.size)).tocsr()
        swing, limits = swing_constraints(rig, keys_now, basis, scale)
        jac = vstack([jac, swing*.1],format="csr")
        bound = np.r_[loss[t,pair], limits*.1]
        if step < 4:
            bound += jac @ coeff.ravel()
        solution = project(jac, bound, 1e-6 if step < 4 else 1e-8)
        if step < 4:
            coeff += (solution.reshape(shape)-coeff) * (1 if step == 0 else .7)
        else:
            coeff += solution.reshape(shape)
    result = values().round(6)
    result[:,-1] = result[:,0]
    result[:,-2] = 2*result[:,0]-result[:,1]
    return result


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


def bake(model, rig, result):
    tracks = model["animations"][0]["animators"]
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
            for time, point in zip(rig.times, position):
                tracks[uid]["keyframes"].append(dict(uuid=str(uuid5(UUID(uid),"offset:"+str(time))),
                    channel="position",time=float(time),interpolation="linear",
                    data_points=[{a: format(v, ".6f") for a,v in zip("xyz",point)}]))
