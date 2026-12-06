"""Inspection: quality check -> candidate detection -> first decision -> review queue.

python -m weld_inspection --config configs/<split>.yaml --input data/weld/<split> --output outputs/<split>
python -m weld_inspection --config configs/dev.yaml --records data/prior/inspection_records.jsonl \
    --output outputs/prior_records

This command never reads annotations_<split>.json or review_outcomes_<split>.csv.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from weld_common import (REPO_ROOT, REVIEW, RunLog, load_yaml, read_csv, read_jsonl, write_csv,
                         write_jsonl)
from weld_inspection.decide import condition_from_flags, first_decision, max_confidence

FIRST_COLS = ["inspection_id", "weld_id", "first_decision", "decision_reason", "max_confidence",
              "method"]
QUEUE_COLS = ["weld_id", "pair_id", "second_image", "review_reason"]
GUIDE_COLS = ["weld_id", "inspection_id", "quality_flags", "mean_brightness", "saturated_fraction",
              "cause", "retake_guidance"]


def retake_guidance(records: list[dict], stats: dict, qc: dict) -> list[dict]:
    """Bonus 1: for every zone with a quality flag, the measured cause and what to change."""
    rows = []
    for rec in records:
        if not rec["quality_flags"]:
            continue
        s = stats[rec["inspection_id"]]
        cause, guide = [], []
        if "low_light" in rec["quality_flags"]:
            limit = qc["low_light"]["mean_below"]
            cause.append(f"평균 밝기 {s['mean']:.1f} < 기준 {limit}")
            guide.append(f"조명을 밝히거나 노출을 늘려 평균 밝기 {limit} 이상으로 재촬영 "
                         f"(지금의 약 {limit / max(s['mean'], 1e-6):.2f}배)")
        if "glare" in rec["quality_flags"]:
            limit = qc["glare"]["saturated_fraction_above"]
            cause.append(f"포화 픽셀 비율 {s['saturated_fraction']:.3f} > 기준 {limit}")
            guide.append("조명 각도를 바꾸거나 확산판·편광 필터로 정반사를 줄여 재촬영 "
                         f"(포화 픽셀 비율 {limit} 이하)")
        rows.append({"weld_id": rec["item_id"], "inspection_id": rec["inspection_id"],
                     "quality_flags": ";".join(rec["quality_flags"]),
                     "mean_brightness": f"{s['mean']:.1f}",
                     "saturated_fraction": f"{s['saturated_fraction']:.4f}",
                     "cause": "; ".join(cause), "retake_guidance": "; ".join(guide)})
    return rows


def detect_split(meta_rows: list[dict], th: dict, log: RunLog) -> tuple[list[dict], dict]:
    from weld_inspection.detector import build_detector, load_gray
    from weld_inspection.quality import quality_flags, quality_stats

    det = build_detector(th, log)
    records, stats = [], {}
    for r in meta_rows:
        if str(r["inspection_round"]) != "1":
            continue  # second images are review evidence, not first-inspection input
        img = load_gray(REPO_ROOT / r["image_path"])
        log.read(REPO_ROOT / r["image_path"])
        flags = quality_flags(img, th["quality"])
        stats[r["inspection_id"]] = quality_stats(img)
        dets, score = det.detect(img, flags)
        records.append({"inspection_id": r["inspection_id"], "item_id": r["weld_id"],
                        "condition": condition_from_flags(flags), "split": r["split"],
                        "detections": dets[:5], "quality_flags": flags,
                        "anomaly_score": round(float(score), 4), "method": det.name})
    return records, stats


def decide(records: list[dict], th: dict, pairs: dict) -> tuple[list[dict], list[dict]]:
    first, queue = [], []
    for rec in records:
        decision, reason, review_reasons = first_decision(rec, th)
        first.append({"inspection_id": rec["inspection_id"], "weld_id": rec["item_id"],
                      "first_decision": decision, "decision_reason": reason,
                      "max_confidence": f"{max_confidence(rec):.4f}", "method": rec["method"]})
        if decision == REVIEW:
            pair_id, second = pairs.get(rec["item_id"], ("", ""))
            queue.append({"weld_id": rec["item_id"], "pair_id": pair_id, "second_image": second,
                          "review_reason": ";".join(review_reasons)})
    return first, queue


def run(config_path, output, input_dir=None, records_path=None) -> dict:
    cfg = load_yaml(config_path)
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    log = RunLog("weld_inspection", config_path)
    th_path = REPO_ROOT / cfg["thresholds"]
    th = load_yaml(log.read(th_path))
    log.read(config_path)

    if records_path:
        records = read_jsonl(log.read(records_path))
        pairs = {}
    else:
        in_dir = Path(input_dir) if input_dir else REPO_ROOT / cfg["paths"]["input"]
        meta = read_csv(log.read(in_dir / "metadata.csv"))
        # second image of each pair: metadata pair_id + the round-2 row's image_path
        pairs = {r["weld_id"]: (r["pair_id"], r["image_path"]) for r in meta
                 if str(r["inspection_round"]) == "2" and r["pair_id"]}
        records, stats = detect_split(meta, th, log)
        write_jsonl(log.wrote(out / "detections.jsonl"), records)
        write_csv(log.wrote(out / "retake_guidance.csv"), GUIDE_COLS,
                  retake_guidance(records, stats, th["quality"]))

    first, queue = decide(records, th, pairs)
    write_csv(log.wrote(out / "first_decisions.csv"), FIRST_COLS, first)
    write_csv(log.wrote(out / "review_queue.csv"), QUEUE_COLS, queue)
    log.save(out / "run_args_inspection.json")
    n = {k: sum(f["first_decision"] == k for f in first) for k in ("자동 합격", "불합격", "재검")}
    print(f"[Pass] inspection: {len(first)}건 자동 합격={n['자동 합격']} 불합격={n['불합격']} "
          f"재검={n['재검']} -> {out}")
    return {"first": first, "queue": queue, "records": records}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--input", default=None)
    ap.add_argument("--records", default=None)
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    run(args.config, args.output, args.input, args.records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
