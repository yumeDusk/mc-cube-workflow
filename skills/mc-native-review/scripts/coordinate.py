import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
from pose import Rig, bake, check_motion, motion, np, require, solve


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)


def probe_data(folder, rig):
    report = read(folder / "report.json")
    clip, = report["animations"]
    name = "clip-1-tracks.json"
    require(digest(folder / name) == report["files"][name]["sha256"], "Changed probe evidence")
    points = read(folder / name)
    samples = np.array([points[rig.ids[k]] for k in rig.tips]).transpose(1,0,2)
    times = [f["time"] for f in clip["frames"]]
    require(len(samples) == len(times), "Incomplete trajectory")
    return times, samples


def comparison(out, folder, preview):
    from PIL import Image, ImageDraw
    from preview import frame
    frames, scores = [], []
    columns = len(preview["directions"])
    width = columns * 320
    for i in range(preview["count"]):
        panel = Image.new("RGB", (width, 640))
        masks = []
        for j, root in enumerate((out/"before", folder)):
            prefix = root/"clip-1/frame"
            rendered = frame(prefix, i, columns).resize((width, 320), Image.Resampling.LANCZOS)
            panel.paste(rendered, (0,320*j))
            with Image.open(f"{prefix}-{i}-0.png") as source:
                masks.append(np.asarray(source.getchannel("A")) > 127)
        scores.append(float(np.sum(masks[0] & masks[1])/np.sum(masks[0] | masks[1])))
        draw = ImageDraw.Draw(panel)
        for y, label in ((10,"BEFORE"), (330,"AFTER")):
            draw.text((12,y), label, fill="#ffffff", stroke_width=1, stroke_fill="#15151a")
        draw.line((0,319,width,319), fill="#7b8490")
        frames.append(panel.quantize(256))
    ticks = [round(t*100) for t in preview["times"] + [preview["duration"]]]
    with (out/"comparison.gif").open("xb") as f:
        frames[0].save(f, format="GIF", save_all=True, append_images=frames[1:], loop=0,
                       duration=[10*(b-a) for a,b in zip(ticks,ticks[1:])], optimize=False)
    return dict(min_front_iou=min(scores), mean_front_iou=float(np.mean(scores)),
                sha256=digest(out/"comparison.gif"))


def existing(before, after):
    peaks = {(p["a"], p["b"]):p["peak"] for p in before if not p["new"]}
    increases = []
    for p in after:
        key = p["a"], p["b"]
        require(key in peaks and not p["new"], "Unresolved contact or new rest overlap")
        increases.append(p["peak"] - peaks[key])
    return dict(pairs=len(after), deeper=sum(x > 1e-5 for x in increases), max_increase=max([0]+increases))


def run(args, record):
    out = args.out
    for path in (args.model, args.seams):
        require(path.is_file() and path.stat().st_size <= 32*1024**2, "Expected local file up to 32 MiB")
    require(1 <= len(args.branch) <= 96 and len(set(args.branch)) == len(args.branch), "Duplicate or missing branch")
    require(1 <= args.fps <= 120 and 0 < args.max_shift <= 1 and 0 < args.max_angle <= 10,
            "Invalid frequency or correction budget")
    require(0 <= args.peak_budget <= 1, "Invalid peak budget")
    require(args.max_tip is None or 0 < args.max_tip < float("inf"), "Invalid tip budget")
    require(bool(args.trim) == (args.limit is not None) and
            (not args.trim or 0 < args.limit <= 100000), "Specify --trim and --limit together")
    require(args.preview or not (args.ffmpeg or args.follow), "Use --preview")
    source = digest(args.model)
    seams_hash = digest(args.seams)
    model = read(args.model)
    manifest = read(args.seams)
    rig = Rig(model, args.anchor, args.branch)
    probes = {name: rig.ids[k] for name,k in zip(rig.names,rig.tips)}
    record.update(model_sha256=source, seams_sha256=seams_hash, anchor=args.anchor,
                  limits=dict(shift=args.max_shift,angle=args.max_angle,peak=args.peak_budget,tip=args.max_tip),
                  branches=args.branch, tips=probes, fps=args.fps, iterations=[])

    def review(path, seams, folder, extra, preview=False):
        command = ["node", HERE/"review.mjs", path.resolve(), "--blockbench", args.blockbench.resolve(),
                   "--out", folder.resolve(), "--animations", "--seams", seams.resolve(), "--fps", str(args.fps),
                   "--dynamics", "--relative-to", args.anchor]
        for uid in probes.values():
            command.extend(["--probe",uid])
        if preview and args.preview:
            command.extend(["--preview","--python",sys.executable])
            if args.ffmpeg:
                command.extend(["--ffmpeg",args.ffmpeg.resolve()])
            if args.follow:
                command.extend(["--follow",args.follow])
        status = subprocess.run(command+extra, check=False).returncode
        if "--trim" in extra:
            require(status == 0 and read(folder/"repair.json")["ok"], "Additional trim failed")
            folder = folder/"after"
        require(status in (0,1), "Native review could not run")
        report = read(folder/"report.json")
        if folder == out/"before":
            require(status == 1 and report["roundtrip"] and report["bedrock_readback"] and
                    len(report["errors"]) == 1 and ": new penetrations: " in report["errors"][0],
                    "Expected only dynamic penetrations at baseline")
        else:
            require(status == 0 and report["ok"], "Native validation failed: "+str(folder))
        return report

    before = review(args.model,args.seams,out/"before",[],True)
    require(before["model_sha256"] == source and before["seams_sha256"] == seams_hash, "Stale input")
    pairs = read(out/"before/clip-1-contacts.json")
    affected = {uid for uid,owner in zip(rig.ids,rig.owner) if owner >= 0}
    selected = [p for p in pairs if p["new"] and (p["a"] in affected or p["b"] in affected)]
    require(selected, "No new penetrations on selected parts")
    record.update(selected_before=len(selected), total_before=sum(p["new"] for p in pairs))
    params = solve(rig,record["iterations"],args.fps,args.peak_budget)
    change = np.abs(params-rig.base)
    shift = np.linalg.norm(change[:,:,3:6],axis=2).max()
    angle = change[:,:,[0,1,2,6]].max()
    record.update(max_shift=float(shift),max_angle=float(angle))
    require(shift <= args.max_shift and angle <= args.max_angle, "Pose budget exceeded")
    bake(model,rig,params)
    path = out/"pose.bbmodel"
    seams = out/"pose-seams.json"
    save(path,model)
    manifest["model_sha256"] = digest(path)
    save(seams,manifest)
    scope = [arg for name in args.branch for arg in ("--subject",name)]
    local = review(path,seams,out/"parts",scope)
    require(local["model_sha256"] == manifest["model_sha256"], "Changed pose candidate")
    record["selected_after"] = local["animations"][0]["collisions"]["new_pairs"]
    record["part_overlap"] = existing(pairs, read(out/"parts/clip-1-contacts.json"))
    require(record["part_overlap"]["max_increase"] <= args.peak_budget+1e-5, "Existing overlap budget exceeded")
    times, old = probe_data(out/"before",rig)
    actual, new = probe_data(out/"parts",rig)
    require(times == actual, "Different sample grids")
    scores = motion(rig.names,old[:-1],new[:-1])
    record["motion"] = scores
    check_motion(scores, args.max_tip)
    extra = []
    if args.trim:
        require(args.trim not in rig.ids, "Additional trim must be outside anchor")
        extra = ["--locate","--trim",args.trim,"--limit",str(args.limit)]
    full = review(path,seams,out/"full",extra,True)
    final = out/"full/candidate.bbmodel" if args.trim else path
    folder = out/"full/after" if args.trim else out/"full"
    final_times, points = probe_data(folder,rig)
    require(times == final_times and np.allclose(points,new,atol=1e-7,rtol=0), "Final motion changed")
    require(digest(final) == full["model_sha256"] and not full["dynamics"]["subjects"], "Invalid full review")
    final_seams = out/"full/seams.json" if args.trim else seams
    manifest["model_sha256"] = full["model_sha256"]
    require(digest(final_seams) == full["seams_sha256"] and read(final_seams) == manifest,
            "Changed seam constraints")
    record["full_overlap"] = existing(pairs, read(folder/"clip-1-contacts.json"))
    require(record["full_overlap"]["max_increase"] <= args.peak_budget+1e-5, "Full overlap budget exceeded")
    current = read(final)
    baseline = read(args.model)
    for k in baseline:
        if k not in ("elements","animations"):
            require(current[k] == baseline[k], "Changed frozen field: "+k)
    require(len(current["elements"]) == len(baseline["elements"]), "Changed cube count")
    for old_cube, cube in zip(baseline["elements"],current["elements"]):
        if old_cube["uuid"] == args.trim:
            cube = {**cube, "from":old_cube["from"], "to":old_cube["to"]}
        require(old_cube == cube, "Changed frozen geometry")
    require(current["animations"] == model["animations"], "Unexpected animation edits")
    record["locked_cubes"] = len(current["elements"]) - int(bool(args.trim))
    if args.preview:
        record["comparison"] = comparison(out,folder,full["animations"][0]["preview"])
    require(digest(args.model) == source and digest(args.seams) == seams_hash, "Source changed")
    record.update(ok=True, candidate=final.relative_to(out).as_posix(), candidate_sha256=digest(final),
                  full_report=(folder/"report.json").relative_to(out).as_posix(),
                  total_after=full["animations"][0]["collisions"]["new_pairs"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    for option in ("blockbench","out","seams"):
        parser.add_argument("--"+option, type=Path, required=True)
    parser.add_argument("--anchor",required=True)
    parser.add_argument("--branch",action="append",required=True)
    parser.add_argument("--fps",type=int,default=120)
    parser.add_argument("--max-shift",type=float,required=True)
    parser.add_argument("--max-angle",type=float,required=True)
    parser.add_argument("--peak-budget",type=float,default=.01)
    parser.add_argument("--max-tip",type=float)
    parser.add_argument("--trim")
    parser.add_argument("--limit",type=float)
    parser.add_argument("--preview",action="store_true")
    parser.add_argument("--ffmpeg",type=Path)
    parser.add_argument("--follow")
    args = parser.parse_args()
    args.out.mkdir()
    record = {"ok":False}
    try:
        run(args,record)
    except (ValueError,RuntimeError,OSError,KeyError,TypeError,IndexError,OverflowError,RecursionError) as error:
        record["error"] = str(error)
        print(str(error),file=sys.stderr)
    save(args.out/"coordination.json",record)
    return 0 if record["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
