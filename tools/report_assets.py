"""보고서용 표와 그림을 만든다 (이미 실행된 outputs/ 를 읽기만 한다. 설정은 바꾸지 않는다).

PYTHONPATH=. python tools/report_assets.py [--model]

만드는 것
  docs/figures/condition_metrics.png      조건별 재현율 / 정밀도 / 오검출률 (dev, eval)
  docs/figures/cost_comparison.png        3단계 판정과 고정 임계값 0.5 의 비용 구성
  docs/figures/miss_*.png, false_alarm_*.png   실패 사례 근거 이미지
  docs/figures/miss_cost_sensitivity.png  결함 누락 비용 민감도 (보너스 2)
  outputs/analysis/*.csv                  위 그림의 수치
"""
import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from weld_common import (AUTO_PASS, CONDITIONS, FAIL, PASS, REPO_ROOT, load_yaml, read_csv,
                         read_gray, read_json, read_jsonl)
from weld_eval.metrics import IOU_MATCH, cost_summary, iou, load_truth
from weld_inspection.quality import quality_stats
from weld_reconcile.__main__ import draw_evidence

FIG = REPO_ROOT / "docs/figures"
OUT = REPO_ROOT / "outputs/analysis"
BLUE, ORANGE, GRAY = "#3b6ea8", "#d9822b", "#8a8a8a"


def load(split: str, out_dir: str):
    cfg = load_yaml(REPO_ROOT / f"configs/{split}.yaml")
    meta = read_csv(REPO_ROOT / cfg["paths"]["metadata"])
    truth = load_truth(read_json(REPO_ROOT / cfg["paths"]["annotations"]), meta)
    o = REPO_ROOT / out_dir
    return {"cfg": cfg, "meta": [r for r in meta if r["inspection_round"] == "1"], "truth": truth,
            "records": read_jsonl(o / "detections.jsonl"),
            "finals": read_csv(o / "final_decisions.csv"),
            "metrics": read_json(o / "eval_metrics.json"),
            "cost": read_json(o / "cost_summary.json"),
            "baseline": read_json(o / "baseline_cost_summary.json"),
            "th": load_yaml(REPO_ROOT / cfg["thresholds"])}


def condition_figure(runs: dict, name: str):
    keys = [("recall", "recall"), ("precision", "precision"),
            ("image_false_alarm_rate", "image false-alarm rate")]
    fig, axes = plt.subplots(1, len(runs), figsize=(5.2 * len(runs), 3.6), sharey=True)
    axes = [axes] if len(runs) == 1 else list(axes)
    rows = []
    for ax, (label, run) in zip(axes, runs.items()):
        m = run["metrics"]
        groups = list(CONDITIONS) + ["overall"]
        for j, (k, lab) in enumerate(keys):
            vals = [m["by_condition"][c][k] for c in CONDITIONS] + [m["overall"][k]]
            xs = [i + (j - 1) * 0.26 for i in range(len(groups))]
            ax.bar(xs, vals, 0.24, label=lab, color=[BLUE, ORANGE, GRAY][j])
            for x, v in zip(xs, vals):
                ax.text(x, v + 0.015, f"{v:.2f}", ha="center", fontsize=7)
        for c in groups:
            src = m["overall"] if c == "overall" else m["by_condition"][c]
            rows.append({"run": label, "condition": c, **{k: round(src[k], 4) for k, _ in keys}})
        ax.set_xticks(range(len(groups)), groups)
        ax.set_ylim(0, 1.12)
        ax.set_title(label, fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("rate")
    axes[-1].legend(fontsize=7, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=130)
    plt.close(fig)
    return pd.DataFrame(rows)


def cost_figure(runs: dict):
    rows = []
    for label, run in runs.items():
        c = run["cfg"]["costs"]
        for way, s in (("3-way", run["cost"]), ("fixed 0.5", run["baseline"])):
            rows.append({"run": label, "decision": way,
                         "missed defects": s["missed_defects"] * c["missed_defect"],
                         "false rejects": s["false_rejects"] * c["false_reject"],
                         "re-inspections": s["reinspections"] * c["reinspection"],
                         "total_cost": s["total_cost"]})
    df = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=(6, 3.6))
    bottom = [0] * len(df)
    for part, col in (("missed defects", ORANGE), ("false rejects", GRAY), ("re-inspections", BLUE)):
        ax.bar(range(len(df)), df[part], bottom=bottom, label=part, color=col, width=0.6)
        bottom = [b + v for b, v in zip(bottom, df[part])]
    for i, t in enumerate(df["total_cost"]):
        ax.text(i, t + 8, str(t), ha="center", fontsize=8)
    ax.set_xticks(range(len(df)), [f"{r.run}\n{r.decision}" for r in df.itertuples()], fontsize=8)
    ax.set_ylabel("total cost")
    ax.legend(fontsize=7, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIG / "cost_comparison.png", dpi=130)
    plt.close(fig)
    return df


def flag_table(run: dict) -> pd.DataFrame:
    cond = {r["weld_id"]: r["condition"] for r in run["meta"]}
    rows = [{"condition": cond[r["item_id"]],
             "flag": ";".join(r["quality_flags"]) or "(none)"} for r in run["records"]]
    return pd.crosstab(pd.DataFrame(rows)["condition"], pd.DataFrame(rows)["flag"]).reindex(list(CONDITIONS))


def failure_cases(split: str, run: dict) -> pd.DataFrame:
    """Missed detections: defect zones with no candidate >= pass_threshold at IoU >= 0.3
    (not the same as cost_summary's missed_defects). False alarms: normal zones with a
    candidate >= pass_threshold."""
    p = float(run["th"]["pass_threshold"])
    meta = {r["weld_id"]: r for r in run["meta"]}
    final = {f["weld_id"]: f for f in run["finals"]}
    rows = []
    for rec in run["records"]:
        wid = rec["item_id"]
        gts = run["truth"][wid]
        counted = [d for d in rec["detections"] if d["confidence"] >= p]
        q = quality_stats(read_gray(REPO_ROOT / meta[wid]["image_path"]))
        base = {"split": split, "weld_id": wid, "image_path": meta[wid]["image_path"],
                "condition": meta[wid]["condition"], "mean_brightness": round(q["mean"], 1),
                "saturated_fraction": round(q["saturated_fraction"], 4),
                "max_confidence": rec["anomaly_score"],
                "first_decision": final[wid]["first_decision"],
                "final_decision": final[wid]["final_decision"]}
        if gts and not any(iou(d["bbox"], g) >= IOU_MATCH for d in counted for g in gts):
            g = max(gts, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
            w, h = g[2] - g[0], g[3] - g[1]
            best = max((iou(d["bbox"], x) for d in rec["detections"] for x in gts), default=0.0)
            rows.append({**base, "kind": "missed_detection", "box_w": round(w), "box_h": round(h),
                         "box_aspect": round(w / h, 2), "box_area_share": round(w * h / 65536, 3),
                         "best_iou_any_candidate": round(best, 2)})
        if not gts and counted:
            d = counted[0]
            w, h = d["bbox"][2] - d["bbox"][0], d["bbox"][3] - d["bbox"][1]
            rows.append({**base, "kind": "false_alarm", "box_w": w, "box_h": h,
                         "box_aspect": round(w / h, 2), "box_area_share": round(w * h / 65536, 3),
                         "best_iou_any_candidate": ""})
    return pd.DataFrame(rows)


def pick_cases(df: pd.DataFrame, run: dict, n: int = 3) -> pd.DataFrame:
    """>= n misses (starting with the lowest-recall condition) and the n strongest false alarms."""
    by = run["metrics"]["by_condition"]
    worst = min(CONDITIONS, key=lambda c: by[c]["recall"])
    miss = df[df.kind == "missed_detection"]
    miss = pd.concat([miss[miss.condition == worst], miss[miss.condition != worst]]).head(max(n, 1))
    fa = df[df.kind == "false_alarm"].sort_values("max_confidence", ascending=False).head(n)
    return pd.concat([miss, fa])


def sensitivity(miss_costs=(5, 10, 20, 40, 80, 100, 140, 200)) -> pd.DataFrame:
    """Bonus 2: re-pick the thresholds on dev for other miss costs (same selection rule)."""
    from tools.tune_thresholds import load_zones, search, select
    cfg = load_yaml(REPO_ROOT / "configs/dev.yaml")
    th = load_yaml(REPO_ROOT / cfg["thresholds"])
    zones, truth = load_zones(cfg, th)
    q = th["quality"]
    rows = []
    for mc in miss_costs:
        costs = dict(cfg["costs"], missed_defect=mc)
        # quality limits stay at the configured values: they come from visibility, not from cost
        best = select(search(zones, truth, cfg, costs, [q["low_light"]["mean_below"]],
                             [q["glare"]["saturated_fraction_above"]]))
        total, p, f, _, _, cost, _ = best
        rows.append({"miss_cost": mc, "pass_threshold": p, "fail_threshold": f,
                     "reinspections": cost["reinspections"],
                     "reinspection_rate": round(cost["reinspections"] / len(zones), 3),
                     "missed_defects": cost["missed_defects"],
                     "false_rejects": cost["false_rejects"], "total_cost": total})
    df = pd.DataFrame(rows)
    fig, ax = plt.subplots(1, 2, figsize=(8.4, 3.3))
    ax[0].plot(df.miss_cost, df.pass_threshold, "o-", color=BLUE, label="pass_threshold")
    ax[0].plot(df.miss_cost, df.fail_threshold, "s-", color=ORANGE, label="fail_threshold")
    ax[0].set_xlabel("missed-defect cost")
    ax[0].set_ylabel("threshold chosen on dev")
    ax[0].legend(fontsize=7, frameon=False)
    ax[1].plot(df.miss_cost, df.total_cost, "o-", color=GRAY)
    ax[1].set_xlabel("missed-defect cost")
    ax[1].set_ylabel("dev total cost")
    ax2 = ax[1].twinx()
    ax2.plot(df.miss_cost, df.reinspection_rate, "s--", color=BLUE)
    ax2.set_ylabel("re-inspection rate", color=BLUE)
    ax2.set_ylim(0, 1)
    for a in ax:
        a.spines[["top"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIG / "miss_cost_sensitivity.png", dpi=130)
    plt.close(fig)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="store_true", help="보너스 5 모델 결과 그림도 만든다")
    a = ap.parse_args()
    FIG.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 220)
    runs = {"dev": load("dev", "outputs/dev"), "eval": load("eval", "outputs/eval")}

    cm = condition_figure(runs, "condition_metrics.png")
    cm.to_csv(OUT / "condition_metrics.csv", index=False, lineterminator="\n")
    print("== 조건별 성능 ==\n" + cm.to_string(index=False))
    cc = cost_figure(runs)
    cc.to_csv(OUT / "cost_comparison.csv", index=False, lineterminator="\n")
    print("\n== 판정 방식 비교 ==\n" + cc.to_string(index=False))

    ft = flag_table(runs["dev"])
    ft.to_csv(OUT / "flag_vs_condition_dev.csv", lineterminator="\n")
    print("\n== dev: 합성 조건(행) x 촬영 품질 플래그(열) ==\n" + ft.to_string())

    picked = []
    for split, run in runs.items():
        df = failure_cases(split, run)
        df.to_csv(OUT / f"failure_cases_{split}.csv", index=False, lineterminator="\n")
        print(f"\n== {split}: 탐지 누락 {sum(df.kind == 'missed_detection')}건, "
              f"정상 구역 오검출 {sum(df.kind == 'false_alarm')}건 ==")
        print(df.groupby(["kind", "condition"]).size().unstack(fill_value=0).to_string())
        sel = pick_cases(df, run)
        recs = {r["item_id"]: r for r in run["records"]}
        for r in sel.itertuples():
            name = ("miss" if r.kind == "missed_detection" else "false_alarm") + f"_{r.weld_id}.png"
            draw_evidence(r.image_path, recs[r.weld_id], run["truth"][r.weld_id], run["th"], FIG / name)
        picked.append(sel)
    sel = pd.concat(picked)
    sel.to_csv(OUT / "failure_cases_selected.csv", index=False, lineterminator="\n")
    print("\n== 분석 대상 실패 사례 ==\n" + sel.drop(columns=["image_path"]).to_string(index=False))

    sv = sensitivity()
    sv.to_csv(OUT / "miss_cost_sensitivity.csv", index=False, lineterminator="\n")
    print("\n== 결함 누락 비용 민감도 (dev) ==\n" + sv.to_string(index=False))

    if a.model:
        mruns = {"model dev": load("dev_model", "outputs/model_dev"),
                 "model eval": load("eval_model", "outputs/model_eval")}
        mm = condition_figure(mruns, "condition_metrics_model.png")
        mm.to_csv(OUT / "condition_metrics_model.csv", index=False, lineterminator="\n")
        rows = []
        for label, run in {**runs, **mruns}.items():
            n = {k: sum(f["first_decision"] == k for f in run["finals"])
                 for k in (AUTO_PASS, FAIL, "재검")}
            rows.append({"run": label, "method": run["records"][0]["method"],
                         "recall": round(run["metrics"]["overall"]["recall"], 3),
                         "precision": round(run["metrics"]["overall"]["precision"], 3),
                         "false_alarm": round(run["metrics"]["overall"]["image_false_alarm_rate"], 3),
                         **{f"recall_{c}": round(run["metrics"]["by_condition"][c]["recall"], 3)
                            for c in CONDITIONS},
                         "auto_pass": n[AUTO_PASS], "auto_reject": n[FAIL], "reinspect": n["재검"],
                         **run["cost"]})
        cmp_ = pd.DataFrame(rows)
        cmp_.to_csv(OUT / "method_comparison.csv", index=False, lineterminator="\n")
        print("\n== 규칙 기반과 모델 비교 ==\n" + cmp_.to_string(index=False))


if __name__ == "__main__":
    main()
