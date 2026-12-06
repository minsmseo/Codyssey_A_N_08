"""dev 탐색: 구역마다 촬영 품질 지표와 탐지 결과를 표로 만들어 품질 기준의 근거를 본다.

PYTHONPATH=. python tools/explore_dev.py [--thresholds configs/thresholds.yaml]
출력: outputs/analysis/dev_zone_table.csv 와 품질 지표 구간별 탐지 성공률 (dev 만 읽는다)
"""
import argparse

import pandas as pd

from weld_common import REPO_ROOT, load_yaml, read_csv, read_json
from weld_eval.metrics import IOU_MATCH, iou, load_truth
from weld_inspection.detector import build_detector, load_gray
from weld_inspection.quality import quality_stats


def zone_table(split: str, th: dict) -> pd.DataFrame:
    cfg = load_yaml(REPO_ROOT / f"configs/{split}.yaml")
    meta = read_csv(REPO_ROOT / cfg["paths"]["metadata"])
    truth = load_truth(read_json(REPO_ROOT / cfg["paths"]["annotations"]), meta)
    det = build_detector(th)
    rows = []
    for r in meta:
        if r["inspection_round"] != "1":
            continue
        img = load_gray(REPO_ROOT / r["image_path"])
        dets, score = det.detect(img, [])
        q = quality_stats(img)
        gt = truth[r["weld_id"]]
        hits = [d["confidence"] for d in dets[:5] if any(iou(d["bbox"], g) >= IOU_MATCH for g in gt)]
        rows.append({"weld_id": r["weld_id"], "condition": r["condition"], "defect": bool(gt),
                     "mean": round(q["mean"], 1), "saturated_fraction": round(q["saturated_fraction"], 4),
                     "max_confidence": score, "best_matched_confidence": max(hits) if hits else 0.0,
                     "located": bool(hits)})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresholds", default="configs/thresholds.yaml")
    a = ap.parse_args()
    df = zone_table("dev", load_yaml(REPO_ROOT / a.thresholds))
    out = REPO_ROOT / "outputs/analysis/dev_zone_table.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False, lineterminator="\n")
    pd.set_option("display.width", 200)
    print("== 조건별 품질 지표 ==")
    print(df.groupby("condition")[["mean", "saturated_fraction"]].describe().round(3).T.to_string())
    d = df[df.defect]
    print("\n== 결함 구역: 평균 밝기 구간별 위치 일치 후보가 있는 비율 (후보 5개 안, IoU 0.3) ==")
    d1 = d.assign(bin=pd.cut(d["mean"], [0, 60, 70, 80, 90, 100, 120, 256]))
    print(d1.groupby("bin", observed=True)["located"].agg(["count", "sum", "mean"]).round(2).to_string())
    print("\n== 결함 구역: 포화 픽셀 비율 구간별 위치 일치 후보가 있는 비율 ==")
    d2 = d.assign(bin=pd.cut(d["saturated_fraction"], [-1, 0.005, 0.01, 0.02, 0.03, 0.05, 1]))
    print(d2.groupby("bin", observed=True)["located"].agg(["count", "sum", "mean"]).round(2).to_string())
    print("\n== 조건별 최대 신뢰도 (결함 / 정상) ==")
    print(df.groupby(["condition", "defect"])["max_confidence"].describe().round(3).to_string())
    print("\n== 조건별 결함 구역의 위치 일치 비율 ==")
    print(d.groupby("condition")["located"].agg(["count", "sum", "mean"]).round(2).to_string())
