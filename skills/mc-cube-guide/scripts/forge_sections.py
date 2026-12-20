import cv2
import numpy as np


def _runs(occ, min_gap):
    """Indices where occ is true -> [(start, end)] merging gaps narrower than min_gap."""
    idx = np.flatnonzero(occ)
    if len(idx) == 0:
        return []
    runs, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev - 1 >= min_gap:
            runs.append((int(start), int(prev)))
            start = i
        prev = i
    runs.append((int(start), int(prev)))
    return runs


def row_runs(mask, n=100):
    """Silhouette spans at n heights, bottom to top: [[z_frac, [[x0, x1], ...]], ...] in pixels of the crop."""
    h = mask.shape[0]
    out = []
    for i in range(n):
        zf = (i + 0.5) / n
        y = int(round((1 - zf) * (h - 1)))
        runs = _runs(mask[y] > 0, 2)
        out.append((zf, runs))
    return out


def palette_of(bgr, mask, k=10, seed=1):
    """Dominant colours inside the mask. -> [(hex, share)] sorted by share, and (labels image, centres BGR)."""
    pts = bgr[mask > 0].reshape(-1, 3)
    if len(pts) == 0:
        return [], None, None
    lab = cv2.cvtColor(pts.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    rng = np.random.default_rng(seed)
    sample = lab if len(lab) <= 60000 else lab[rng.choice(len(lab), 60000, replace=False)]
    k = int(min(k, max(1, len(np.unique(sample.astype(np.int16), axis=0)))))
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.5)
    cv2.setRNGSeed(seed)
    _c, _l, centres = cv2.kmeans(sample, k, None, crit, 4, cv2.KMEANS_PP_CENTERS)
    d = ((lab[:, None, :] - centres[None, :, :]) ** 2).sum(2) if len(lab) * k < 4e7 else None
    if d is None:
        labels = np.empty(len(lab), np.int32)
        for s in range(0, len(lab), 200000):
            labels[s:s + 200000] = ((lab[s:s + 200000, None, :] - centres[None]) ** 2).sum(2).argmin(1)
    else:
        labels = d.argmin(1)
    counts = np.bincount(labels, minlength=k).astype(np.float64)
    order = np.argsort(-counts)
    cb = cv2.cvtColor(centres.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_LAB2BGR).reshape(-1, 3)
    pal = [("#%02x%02x%02x" % (int(cb[i][2]), int(cb[i][1]), int(cb[i][0])), float(counts[i] / counts.sum()))
           for i in order if counts[i] > 0]
    remap = np.empty(k, np.int32)
    remap[order] = np.arange(k)
    lab_img = np.full(mask.shape, -1, np.int32)
    lab_img[mask > 0] = remap[labels]
    return pal, lab_img, cb[order]
