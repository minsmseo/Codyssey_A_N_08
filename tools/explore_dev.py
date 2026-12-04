"""Dev-only exploration: score separation, localisation hit rate and quality statistics."""
import sys
import numpy as np
from weld_common import REPO_ROOT, load_yaml, read_csv, read_json
from weld_eval.metrics import iou, load_truth
from weld_inspection.detector import build_detector, load_gray
from weld_inspection.quality import quality_stats

th = load_yaml(sys.argv[sys.argv.index("--thresholds") + 1] if "--thresholds" in sys.argv
               else REPO_ROOT / "configs/thresholds.yaml")
meta = read_csv(REPO_ROOT / "data/weld/dev/metadata.csv")
truth = load_truth(read_json(REPO_ROOT / "data/weld/labels/annotations_dev.json"), meta)
det = build_detector(th)
rows = []
for r in meta:
    if r["inspection_round"] != "1":
        continue
    img = load_gray(REPO_ROOT / r["image_path"])
    dets, score = det.detect(img, [])
    gt = truth[r["weld_id"]]
    hit = [max((iou(d["bbox"], g) for g in gt), default=0) >= 0.3 for d in dets]
    rows.append((r["weld_id"], r["condition"], bool(gt), score, hit, quality_stats(img), dets))
for cond in ("standard", "low_light", "glare", None):
    sel = [x for x in rows if cond is None or x[1] == cond]
    d = np.array([x[3] for x in sel if x[2]]); n = np.array([x[3] for x in sel if not x[2]])
    auc = (d[:, None] > n[None, :]).mean() + 0.5 * (d[:, None] == n[None, :]).mean()
    top1 = sum(bool(x[4]) and x[4][0] for x in sel if x[2]); anyhit = sum(any(x[4]) for x in sel if x[2])
    print(f"{cond or 'all':9s} AUC={auc:.3f} top1hit={top1}/{len(d)} top5hit={anyhit}/{len(d)} "
          f"def q25/50/75={np.percentile(d,[25,50,75]).round(2)} norm={np.percentile(n,[25,50,75]).round(2)}")
if "-q" in sys.argv:
    for cond in ("standard", "low_light", "glare"):
        m = sorted(round(x[5]["mean"]) for x in rows if x[1] == cond)
        s = sorted(round(x[5]["saturated_fraction"], 3) for x in rows if x[1] == cond)
        print(cond, "mean", m[::3], "\n   sat", s[::3])
