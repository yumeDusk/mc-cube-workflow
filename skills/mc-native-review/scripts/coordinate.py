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
from pose import Rig, bake, check_motion, joint_solve, motion, np, require


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False)


def probe_data(folder, rig, index):
    report = read(folder / "report.json")
    clip = report["animations"][index]
    name = f"clip-{index+1}-tracks.json"
    require(digest(folder / name) == report["files"][name]["sha256"], "Changed probe evidence")
    points = read(folder / name)
    samples = np.array([points[rig.ids[k]] for k in rig.tips]).transpose(1,0,2)
    times = [f["time"] for f in clip["frames"]]
    require(len(samples) == len(times), "Incomplete trajectory")
    return times, samples


def comparison(out, folder, preview, index):
    from PIL import Image, ImageDraw
    from preview import frame
    frames, scores = [], []
    columns = len(preview["directions"])
    width = columns * 320
    for i in range(preview["count"]):
        panel = Image.new("RGB", (width, 640))
        masks = []
        for j, root in enumerate((out/"before", folder)):
            prefix = root/f"clip-{index+1}/frame"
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
    name = "comparison.gif" if not index else f"comparison-{index+1}.gif"
    with (out/name).open("xb") as f:
        frames[0].save(f, format="GIF", save_all=True, append_images=frames[1:], loop=0,
                       duration=[10*(b-a) for a,b in zip(ticks,ticks[1:])], optimize=False)
    return dict(min_front_iou=min(scores), mean_front_iou=float(np.mean(scores)),
                file=name, sha256=digest(out/name))


def existing(before, after):
    peaks = {(p["a"], p["b"]):p["peak"] for p in before if not p["new"]}
    increases = []
    for p in after:
        key = p["a"], p["b"]
        require(key in peaks and not p["new"], "Unresolved contact or new rest overlap")
        increases.append(p["peak"] - peaks[key])
    return dict(pairs=len(after), deeper=sum(x > 1e-5 for x in increases), max_increase=max([0]+increases))


def chain_links(model, roots):
    groups = {g["uuid"]:g["name"] for g in model["groups"]}
    children, owners = {}, {}
    def walk(nodes, parent):
        for node in nodes:
            if isinstance(node,str):
                owners[node] = parent
            else:
                name = groups[node["uuid"]]
                children.setdefault(parent,[]).append(name)
                walk(node["children"],name)
    walk(model["outliner"],None)
    links = []
    for name in roots:
        require(name in children, "Unknown or empty chain: "+name)
        while name in children:
            require(len(children[name]) == 1, "Branched chain: "+name)
            child, = children[name]
            require((name,child) not in links, "Repeated chain")
            links.append((name,child))
            name = child
    return owners, links


def chain_contacts(chain, before, after, frames):
    owners, links = chain
    def persistent(rows):
        return {(p["a"],p["b"]) for p in rows if p["rest"] > 0 and p["samples"] == frames}
    common = persistent(before) & persistent(after)
    pairs = {}
    for a,b in sorted(common):
        pairs.setdefault(frozenset((owners[a],owners[b])),(a,b))
    result = []
    for parent,child in links:
        pair = pairs.get(frozenset((parent,child)))
        require(pair, "No persistent chain contact: "+parent+" / "+child)
        result.append(dict(parent=parent,child=child,pair=pair))
    return result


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
    clips = model["animations"]
    require(1 <= len(clips) <= 8, "Expected 1-8 loops")
    rigs = [Rig(dict(model, animations=[clip]), args.anchor, args.branch) for clip in clips]
    rig = rigs[0]
    probes = {name: rig.ids[k] for name,k in zip(rig.names,rig.tips)}
    record.update(model_sha256=source, seams_sha256=seams_hash, anchor=args.anchor, chains=args.chain,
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
        require([a["name"] for a in report["animations"]] == [a["name"] for a in clips],
                "Missing or reordered animation")
        if folder == out/"before":
            expected = [a["name"]+": new penetrations: "+str(a["collisions"]["new_pairs"])
                        for a in report["animations"] if a["collisions"]["new_pairs"]]
            require(status == 1 and report["roundtrip"] and report["bedrock_readback"] and
                    expected and report["errors"] == expected,
                    "Expected only dynamic penetrations at baseline")
        else:
            require(status == 0 and report["ok"], "Native validation failed: "+str(folder))
        return report

    before = review(args.model,args.seams,out/"before",[],True)
    require(before["model_sha256"] == source and before["seams_sha256"] == seams_hash, "Stale input")
    chain = chain_links(model,args.chain)
    def contacts(folder, index):
        name = f"clip-{index+1}-contacts.json"
        require(digest(folder/name) == read(folder/"report.json")["files"][name]["sha256"],
                "Changed contact evidence")
        return read(folder/name)

    affected = {uid for uid,owner in zip(rig.ids,rig.owner) if owner >= 0}
    details = []
    record["clips"] = details
    for i, clip in enumerate(clips):
        pairs = contacts(out/"before",i)
        added = [p for p in pairs if p["new"]]
        selected = [p for p in added if p["a"] in affected or p["b"] in affected]
        details.append(dict(name=clip["name"],selected_before=len(selected),total_before=len(added)))
    record.update(selected_before=sum(d["selected_before"] for d in details),
                  total_before=sum(d["total_before"] for d in details))
    require(record["selected_before"], "No new penetrations on selected parts")
    results = joint_solve(rigs,record["iterations"],args.fps,args.peak_budget)
    changes = [p-r.base for p,r in zip(results,rigs)]
    spread = float(np.ptp([v[:,0] for v in changes],axis=0).max())
    record["start_correction_spread"] = spread
    require(spread <= 1.1e-6, "Unmatched initial corrections")
    change = np.abs(np.concatenate(changes,axis=1))
    shift = np.linalg.norm(change[:,:,3:6],axis=2).max()
    angle = change[:,:,[0,1,2,6]].max()
    record.update(max_shift=float(shift),max_angle=float(angle))
    require(shift <= args.max_shift and angle <= args.max_angle, "Pose budget exceeded")
    for i,(r,params) in enumerate(zip(rigs,results)):
        bake(model,r,params,i)
    path = out/"pose.bbmodel"
    seams = out/"pose-seams.json"
    save(path,model)
    manifest["model_sha256"] = digest(path)
    save(seams,manifest)
    scope = [arg for name in args.branch for arg in ("--subject",name)]
    local = review(path,seams,out/"parts",scope)
    require(local["model_sha256"] == manifest["model_sha256"], "Changed pose candidate")
    for i,detail in enumerate(details):
        detail["selected_after"] = local["animations"][i]["collisions"]["new_pairs"]
        detail["part_overlap"] = existing(contacts(out/"before",i),contacts(out/"parts",i))
        require(detail["part_overlap"]["max_increase"] <= args.peak_budget+1e-5, "Existing overlap budget exceeded")
        times, old = probe_data(out/"before",rig,i)
        actual, new = probe_data(out/"parts",rig,i)
        require(times == actual, "Different sample grids")
        detail["motion"] = motion(rig.names,old[:-1],new[:-1])
        check_motion(detail["motion"], args.max_tip)
    record["selected_after"] = sum(d["selected_after"] for d in details)
    extra = []
    if args.trim:
        require(args.trim not in rig.ids, "Additional trim must be outside anchor")
        extra = ["--locate","--trim",args.trim,"--limit",str(args.limit)]
    full = review(path,seams,out/"full",extra,True)
    final = out/"full/candidate.bbmodel" if args.trim else path
    folder = out/"full/after" if args.trim else out/"full"
    require(digest(final) == full["model_sha256"] and not full["dynamics"]["subjects"], "Invalid full review")
    final_seams = out/"full/seams.json" if args.trim else seams
    manifest["model_sha256"] = full["model_sha256"]
    require(digest(final_seams) == full["seams_sha256"] and read(final_seams) == manifest,
            "Changed seam constraints")
    for i,detail in enumerate(details):
        times, new = probe_data(out/"parts",rig,i)
        final_times, points = probe_data(folder,rig,i)
        require(times == final_times and np.allclose(points,new,atol=1e-7,rtol=0), "Final motion changed")
        detail["total_after"] = full["animations"][i]["collisions"]["new_pairs"]
        original, final_pairs = contacts(out/"before",i), contacts(folder,i)
        detail["full_overlap"] = existing(original,final_pairs)
        if args.chain:
            detail["chain_links"] = chain_contacts(chain,original,final_pairs,len(times))
        require(detail["full_overlap"]["max_increase"] <= args.peak_budget+1e-5, "Full overlap budget exceeded")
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
        for i,detail in enumerate(details):
            detail["comparison"] = comparison(out,folder,full["animations"][i]["preview"],i)
    if len(details) == 1:
        record.update(details[0])
    require(digest(args.model) == source and digest(args.seams) == seams_hash, "Source changed")
    record.update(ok=True, candidate=final.relative_to(out).as_posix(), candidate_sha256=digest(final),
                  baseline_report_sha256=digest(out/"before/report.json"),
                  full_report_sha256=digest(folder/"report.json"),
                  full_report=(folder/"report.json").relative_to(out).as_posix(),
                  total_after=sum(d["total_after"] for d in details))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    for option in ("blockbench","out","seams"):
        parser.add_argument("--"+option, type=Path, required=True)
    parser.add_argument("--anchor",required=True)
    parser.add_argument("--branch",action="append",required=True)
    parser.add_argument("--chain",action="append",default=[])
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
