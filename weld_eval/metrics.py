"""Metric, cost and gate calculations shared by weld_eval, tuning and reconcile."""
from __future__ import annotations

from weld_common import CONDITIONS, FAIL, PASS, REVIEW

IOU_MATCH = 0.3
GATE_NAMES = ["defect_detection", "defect_detection_by_condition", "normal_final_reject",
              "reinspections", "total_cost"]


def iou(a, b) -> float:
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def load_truth(coco: dict, meta_rows: list[dict]) -> dict[str, list]:
    """weld_id -> list of ground-truth boxes [x0, y0, x1, y1] (empty list = normal zone)."""
    truth = {r["weld_id"]: [] for r in meta_rows if str(r["inspection_round"]) == "1"}
    first_ids = {r["inspection_id"]: r["weld_id"] for r in meta_rows
                 if str(r["inspection_round"]) == "1"}
    img_weld = {i["id"]: first_ids.get(i.get("inspection_id")) for i in coco["images"]}
    for a in coco["annotations"]:
        wid = img_weld.get(a["image_id"])
        if wid is not None:
            x, y, w, h = a["bbox"]
            truth[wid].append([x, y, x + w, y + h])
    return truth


def detection_counts(records: list[dict], truth: dict, condition: dict, pass_threshold: float):
    """Per-zone detection facts used by recall / precision / false-alarm rate."""
    rows = []
    for rec in records:
        wid = rec["item_id"]
        if wid not in truth:
            continue
        counted = [d for d in rec["detections"] if d["confidence"] >= pass_threshold]
        matched = sum(any(iou(d["bbox"], g) >= IOU_MATCH for g in truth[wid]) for d in counted)
        rows.append({"weld_id": wid, "condition": condition[wid], "defect": bool(truth[wid]),
                     "counted": len(counted), "matched": matched})
    return rows


def _metrics(rows: list[dict]) -> dict:
    defects = [r for r in rows if r["defect"]]
    normals = [r for r in rows if not r["defect"]]
    detected = sum(r["matched"] > 0 for r in defects)
    counted = sum(r["counted"] for r in rows)
    matched = sum(r["matched"] for r in rows)
    false_alarm = sum(r["counted"] > 0 for r in normals)
    return {"recall": detected / len(defects) if defects else 0.0,
            "precision": matched / counted if counted else 0.0,
            "image_false_alarm_rate": false_alarm / len(normals) if normals else 0.0,
            "defect_zones": len(defects), "detected_defect_zones": detected,
            "normal_zones": len(normals), "counted_candidates": counted,
            "matched_candidates": matched, "false_alarm_zones": false_alarm}


def detection_metrics(rows: list[dict]) -> tuple[dict, dict]:
    by = {c: _metrics([r for r in rows if r["condition"] == c]) for c in CONDITIONS}
    return by, _metrics(rows)


def cost_summary(finals: list[dict], truth: dict, costs: dict) -> dict:
    missed = sum(f["final_decision"] == PASS and bool(truth.get(f["weld_id"])) for f in finals)
    false_rejects = sum(f["final_decision"] == FAIL and f["weld_id"] in truth
                        and not truth[f["weld_id"]] for f in finals)
    reinspections = sum(f["first_decision"] == REVIEW for f in finals)
    total = (missed * costs["missed_defect"] + false_rejects * costs["false_reject"]
             + reinspections * costs["reinspection"])
    costly = sum((f["final_decision"] == PASS and bool(truth.get(f["weld_id"])))
                 or (f["final_decision"] == FAIL and not truth.get(f["weld_id"], [1]))
                 or f["first_decision"] == REVIEW for f in finals)
    return {"total_cost": total, "missed_defects": missed, "false_rejects": false_rejects,
            "reinspections": reinspections, "_costly_zones": costly}


def gate_results(by: dict, overall: dict, cost: dict, gates: dict) -> list[dict]:
    worst = min(by[c]["detected_defect_zones"] for c in CONDITIONS)
    spec = [
        ("defect_detection", overall["detected_defect_zones"], overall["detected_defect_zones"], "min"),
        ("defect_detection_by_condition", worst, worst, "min"),
        ("normal_final_reject", cost["false_rejects"], cost["false_rejects"], "max"),
        ("reinspections", cost["reinspections"], cost["reinspections"], "max"),
        ("total_cost", cost["_costly_zones"], cost["total_cost"], "max"),
    ]
    out = []
    for name, count, value, kind in spec:
        thr = gates[name][kind]
        out.append({"name": name, "count": count, "value": value, "threshold": thr,
                    "passed": bool(value >= thr if kind == "min" else value <= thr)})
    return out
