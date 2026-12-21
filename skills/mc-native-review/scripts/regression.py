import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coordinate import chain_contacts, chain_links, digest, existing, read, save
from pose import check_motion, motion, np, require


def verified(file, sha):
    require(digest(file) == sha, "Changed evidence: "+str(file))
    return read(file)


def audit(root):
    data = read(root/"coordination.json")
    require(data["ok"] and data["total_after"] == 0, "Failed repair")
    trimmed = data["candidate"] == "full/candidate.bbmodel"
    folder = root/"full/after" if trimmed else root/"full"
    candidate = root/"full/candidate.bbmodel" if trimmed else root/"pose.bbmodel"
    model = verified(candidate,data["candidate_sha256"])
    before = verified(root/"before/report.json",data["baseline_report_sha256"])
    full = verified(folder/"report.json",data["full_report_sha256"])
    require(before["model_sha256"] == data["model_sha256"] and
            full["model_sha256"] == data["candidate_sha256"] and full["ok"] and
            full["roundtrip"] and full["bedrock_readback"] and not full["dynamics"]["subjects"] and
            full["dynamics"]["subject_cubes"] == full["cubes"] == len(model["elements"]),
            "Not a complete native regression")
    manifest = verified(root/("full/seams.json" if trimmed else "pose-seams.json"),full["seams_sha256"])
    require(manifest["model_sha256"] == full["model_sha256"] and
            len(manifest["seams"]) == full["seams"] == before["seams"] > 0, "Unverified seams")
    require(data["max_shift"] <= data["limits"]["shift"] and data["max_angle"] <= data["limits"]["angle"]
            and data["start_correction_spread"] <= 1.1e-6, "Pose outside limits")
    chain = chain_links(model,data["chains"])
    clips = []
    for i,(clip,old,new,detail) in enumerate(zip(model["animations"],before["animations"],
                full["animations"],data["clips"],strict=True),1):
        require(clip["name"] == old["name"] == new["name"] == detail["name"] and
                new["collisions"]["new_pairs"] == 0 and new["boundary"]["ok"] and new["velocity"]["ok"] and
                new["loop_error"] <= .0001 and new["worst"]["gap"] <= full["seam_tolerance"] and
                [f["time"] for f in old["frames"]] == [f["time"] for f in new["frames"]],
                "Clip, timing or motion check failed")
        def evidence(base, report, kind):
            name = f"clip-{i}-{kind}.json"
            return verified(base/name,report["files"][name]["sha256"])
        def points(base, report):
            tracks = evidence(base,report,"tracks")
            pts = np.array([tracks[k] for k in data["tips"].values()]).transpose(1,0,2)
            require(len(pts) == len(new["frames"]), "Incomplete tracks")
            return pts[:-1]
        scores = motion(data["tips"],points(root/"before",before),points(folder,full))
        check_motion(scores,data["limits"]["tip"])
        a,b = evidence(root/"before",before,"contacts"),evidence(folder,full,"contacts")
        growth = existing(a,b)["max_increase"]
        require(growth <= data["limits"]["peak"]+1e-5, "Peak limit exceeded")
        links = chain_contacts(chain,a,b,len(new["frames"])) if data["chains"] else []
        clips.append(dict(name=clip["name"], samples=len(new["frames"]), before=sum(p["new"] for p in a),
                          after=0, max_growth=growth, links=len(links), motion=scores))
    require(clips and sum(c["before"] for c in clips) == data["total_before"] > 0,"Missing baseline")
    shape = sorted(json.dumps([e["from"],e["to"],e["origin"],e.get("rotation",[0,0,0])])
                   for e in model["elements"])
    return dict(shape_sha256=hashlib.sha256(json.dumps(shape).encode()).hexdigest(),
                model_sha256=data["model_sha256"],candidate_sha256=data["candidate_sha256"],
                cubes=full["cubes"],bones=full["bones"],seams=full["seams"],fps=data["fps"],clips=clips)


def aggregate(rows):
    require(len(rows) >= 2 and len(set(r["shape_sha256"] for r in rows)) == len(rows) and
            len(set(r["model_sha256"] for r in rows)) == len(rows), "Expected distinct models and geometry")
    return dict(ok=True,characters=rows,clips=sum(len(r["clips"]) for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folders",type=Path,nargs="+")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    try:
        result = aggregate([audit(root) for root in args.folders])
    except (ValueError,RuntimeError,OSError,KeyError,TypeError,IndexError,OverflowError) as error:
        result = dict(ok=False,error=str(error))
    save(args.out,result)
    print(result.get("error","Verified "+str(len(args.folders))+" models"))
    sys.exit(0 if result["ok"] else 1)
