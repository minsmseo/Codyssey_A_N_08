"""Pick pass/fail thresholds and quality limits on dev.

Scores are not calibrated probabilities, so thresholds are not derived from the cost ratio.
Every candidate setting is simulated on dev (mock review resolves 재검 correctly); settings
that break any of the five dev gates are discarded and the rest are ranked by total cost.

PYTHONPATH=. python tools/tune_thresholds.py [--thresholds configs/thresholds.yaml]
"""
import argparse
import itertools

from weld_common import FAIL, PASS, REPO_ROOT, REVIEW, load_yaml, read_csv, read_json
from weld_eval.metrics import (cost_summary, detection_counts, detection_metrics, gate_results,
                               load_truth)
from weld_inspection.decide import first_decision
from weld_inspection.detector import build_detector, load_gray
from weld_inspection.quality import quality_stats

ap = argparse.ArgumentParser()
ap.add_argument("--split", default="dev")
ap.add_argument("--top", type=int, default=12)
ap.add_argument("--thresholds", default=None, help="다른 판정 설정 파일로 탐색")
a = ap.parse_args()
cfg = load_yaml(REPO_ROOT / f"configs/{a.split}.yaml")
th = load_yaml(a.thresholds or REPO_ROOT / cfg["thresholds"])
meta = read_csv(REPO_ROOT / cfg["paths"]["metadata"])
truth = load_truth(read_json(REPO_ROOT / cfg["paths"]["annotations"]), meta)
det = build_detector(th)
zones = []
for r in meta:
    if r["inspection_round"] != "1":
        continue
    img = load_gray(REPO_ROOT / r["image_path"])
    dets, score = det.detect(img, [])
    zones.append({"weld_id": r["weld_id"], "condition": r["condition"], "dets": dets[:5],
                  "score": score, "q": quality_stats(img)})
cond = {z["weld_id"]: z["condition"] for z in zones}


def simulate(p, f, mean_below, sat_above):
    finals, recs = [], []
    for z in zones:
        flags = ([] if z["q"]["mean"] >= mean_below else ["low_light"]) + \
                ([] if z["q"]["saturated_fraction"] <= sat_above else ["glare"])
        rec = {"item_id": z["weld_id"], "detections": z["dets"], "anomaly_score": z["score"],
               "quality_flags": flags}
        d, _, _ = first_decision(rec, {"pass_threshold": p, "fail_threshold": f})
        final = d if d == FAIL else (PASS if d != REVIEW else (FAIL if truth[z["weld_id"]] else PASS))
        finals.append({"weld_id": z["weld_id"], "first_decision": d, "final_decision": final})
        recs.append(rec)
    cost = cost_summary(finals, truth, cfg["costs"])
    by, overall = detection_metrics(detection_counts(recs, truth, cond, p))
    gates = gate_results(by, overall, cost, cfg["gates"])
    return cost, gates, overall


grid_p = [round(0.02 + 0.02 * i, 2) for i in range(40)]
grid_f = [round(0.04 + 0.02 * i, 2) for i in range(48)]
res = []
for p, f, mb, sa in itertools.product(grid_p, grid_f, [0, 70, 75, 80, 85, 90, 95, 100], [0.01, 0.02, 0.03, 0.04, 0.05, 0.1, 1.0]):
    if f <= p:
        continue
    cost, gates, overall = simulate(p, f, mb, sa)
    if all(g["passed"] for g in gates):
        res.append((cost["total_cost"], p, f, mb, sa, cost, gates))
res.sort(key=lambda t: t[:5])
print(f"feasible settings: {len(res)}")
for total, p, f, mb, sa, cost, gates in res[:a.top]:
    print(f"cost={total:4d} pass={p:.2f} fail={f:.2f} mean_below={mb} sat_above={sa} "
          f"missed={cost['missed_defects']} false_rejects={cost['false_rejects']} "
          f"reinspections={cost['reinspections']} detected={gates[0]['value']} worst_cond={gates[1]['value']}")
# 선택 규칙 (dev 만 사용): 게이트 5개를 모두 통과하고 두 품질 기준이 모두 켜진 설정 가운데
# 총비용이 가장 낮은 것. 동률이면 pass_threshold 가 낮은 쪽(자동 합격을 덜 함), 그다음
# 포화 기준이 엄한 쪽, 그다음 fail_threshold 가 높은 쪽.
both = [r for r in res if r[3] > 0 and r[4] < 1.0]
if both:
    total, p, f, mb, sa, cost, gates = min(both, key=lambda r: (r[0], r[1], r[4], -r[2]))
    print(f"selected: pass={p:.2f} fail={f:.2f} mean_below={mb} sat_above={sa} cost={total} "
          f"reinspections={cost['reinspections']}")
cur = simulate(th["pass_threshold"], th["fail_threshold"], th["quality"]["low_light"]["mean_below"],
               th["quality"]["glare"]["saturated_fraction_above"])
print("current thresholds.yaml:", {k: v for k, v in cur[0].items() if not k.startswith("_")},
      [(g["name"], g["value"], g["passed"]) for g in cur[1]])
