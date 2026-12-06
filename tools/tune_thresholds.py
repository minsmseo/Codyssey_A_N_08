"""dev 에서 pass/fail 임계값과 촬영 품질 기준을 고른다.

신뢰도는 보정된 확률이 아니므로 비용 비율에서 임계값을 직접 유도하지 않는다. 후보 설정마다
dev 판정을 모의 실행하고(모의 검토가 재검을 바르게 확정), dev 게이트 5개 가운데 하나라도
깨는 설정은 버린 뒤 총비용으로 줄 세운다. dev 만 읽는다.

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

GRID_P = [round(0.02 + 0.02 * i, 2) for i in range(40)]
GRID_F = [round(0.04 + 0.02 * i, 2) for i in range(48)]
GRID_MEAN = [0, 70, 75, 80, 85, 90, 95, 100]
GRID_SAT = [0.01, 0.02, 0.03, 0.04, 0.05, 0.1, 1.0]


def load_zones(cfg: dict, th: dict):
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
    return zones, truth


def simulate(zones, truth, cfg, p, f, mean_below, sat_above, costs=None):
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
    cost = cost_summary(finals, truth, costs or cfg["costs"])
    cond = {z["weld_id"]: z["condition"] for z in zones}
    by, overall = detection_metrics(detection_counts(recs, truth, cond, p))
    # the total-cost gate is defined for the standard costs, so it is always judged with them
    gate_cost = cost if costs is None else cost_summary(finals, truth, cfg["costs"])
    return cost, gate_results(by, overall, gate_cost, cfg["gates"])


def search(zones, truth, cfg, costs=None, means=GRID_MEAN, sats=GRID_SAT):
    res = []
    for p, f, mb, sa in itertools.product(GRID_P, GRID_F, means, sats):
        if f <= p:
            continue
        cost, gates = simulate(zones, truth, cfg, p, f, mb, sa, costs)
        if all(g["passed"] for g in gates):
            res.append((cost["total_cost"], p, f, mb, sa, cost, gates))
    res.sort(key=lambda t: t[:5])
    return res


def select(res):
    """선택 규칙: 게이트 5개를 모두 통과하고 두 품질 기준이 모두 켜진 설정 가운데 총비용이 가장
    낮은 것. 동률이면 pass_threshold 가 낮은 쪽(자동 합격을 덜 함), 그다음 포화 기준이 엄한 쪽,
    그다음 fail_threshold 가 높은 쪽."""
    both = [r for r in res if r[3] > 0 and r[4] < 1.0]
    return min(both, key=lambda r: (r[0], r[1], r[4], -r[2])) if both else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--thresholds", default=None, help="다른 판정 설정 파일로 탐색")
    a = ap.parse_args()
    cfg = load_yaml(REPO_ROOT / "configs/dev.yaml")
    th = load_yaml(a.thresholds or REPO_ROOT / cfg["thresholds"])
    zones, truth = load_zones(cfg, th)
    res = search(zones, truth, cfg)
    print(f"feasible settings: {len(res)}")
    for total, p, f, mb, sa, cost, gates in res[:a.top]:
        print(f"cost={total:4d} pass={p:.2f} fail={f:.2f} mean_below={mb} sat_above={sa} "
              f"missed={cost['missed_defects']} false_rejects={cost['false_rejects']} "
              f"reinspections={cost['reinspections']} detected={gates[0]['value']} "
              f"worst_cond={gates[1]['value']}")
    best = select(res)
    if best:
        total, p, f, mb, sa, cost, gates = best
        print(f"selected: pass={p:.2f} fail={f:.2f} mean_below={mb} sat_above={sa} cost={total} "
              f"reinspections={cost['reinspections']}")
    cur_cost, cur_gates = simulate(zones, truth, cfg, th["pass_threshold"], th["fail_threshold"],
                                   th["quality"]["low_light"]["mean_below"],
                                   th["quality"]["glare"]["saturated_fraction_above"])
    print("current file:", {k: v for k, v in cur_cost.items() if not k.startswith("_")},
          [(g["name"], g["value"], g["passed"]) for g in cur_gates])
