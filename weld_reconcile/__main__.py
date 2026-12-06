"""Collect disagreements between the AI final decision and the annotation, record the criteria
revision and re-judge with the revised decision config.

python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile

Individual mode (configs/reconcile.yaml `mode: individual`): the inspector's visual labelling
and inspector_labels.csv are omitted, so `inspector_label` stays empty and a disagreement is
"AI final decision != annotation label".

One run does, in order:
  1. fix the sample of dev first-inspection zones (sample.csv, same sample after a revision)
  2. disagreements.csv + one evidence image per case (AI candidates and annotation boxes)
  3. trusted_source_decisions.csv - the per-case trusted source and reason, edited by a person
  4. if a revised decision config is named: append the revision to criteria_revisions.csv,
     re-judge dev and re-measure eval once with it (outputs under the output folder only),
     and write disagreements_after.csv and rejudge_summary.json
configs/thresholds.yaml, configs/eval.yaml and outputs/eval/ are never modified.
"""
from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from pathlib import Path

import cv2

from weld_common import (FAIL, PASS, REPO_ROOT, REVIEW, append_csv, git_commit, load_yaml, posix,
                         read_bgr, read_csv, read_gray, read_json, read_jsonl, sha256_file,
                         utc_now, write_csv, write_json, write_png)
from weld_eval.metrics import cost_summary, load_truth
from weld_inspection.quality import quality_stats

SAMPLE_COLS = ["weld_id", "image_path", "stratum"]
DIS_COLS = ["weld_id", "ai_final", "inspector_label", "annotation_label", "disagreement_type",
            "evidence_image", "trusted_source"]
REV_COLS = ["version", "changed_at", "target_type", "change", "reason", "inspector_feedback",
            "feedback_applied", "code_commit"]
DECISION_COLS = ["weld_id", "disagreement_type", "trusted_source", "reason"]
TRUSTED = ("ai", "inspector", "annotation", "undecided")

# 불일치 유형 체계 (개인 진행): 어긋난 방향 x 1차 이미지의 상태(자체 지표)
TYPES = {
    "miss_auto_pass": "어노테이션은 결함인데 AI 가 자동 합격시킴",
    "false_reject_dark": "어노테이션은 정상인데 AI 가 자동 불합격시킴 - 품질 플래그는 없지만 어두운 구역",
    "false_reject_bright_spot": "어노테이션은 정상인데 AI 가 자동 불합격시킴 - 품질 플래그는 없지만 포화 픽셀이 있는 구역",
    "false_reject_clear": "어노테이션은 정상인데 AI 가 자동 불합격시킴 - 밝기와 포화 모두 정상인 구역",
    "pending_review": "AI 최종 판정이 검토 대기로 남음",
}


def classify(ai: str, ann: str, stats: dict, tc: dict) -> str | None:
    if ai == ann:
        return None
    if ai not in (PASS, FAIL):
        return "pending_review"
    if ai == PASS:
        return "miss_auto_pass"
    if stats["mean"] < tc["dark_mean_below"]:
        return "false_reject_dark"
    if stats["saturated_fraction"] > tc["bright_spot_fraction_above"]:
        return "false_reject_bright_spot"
    return "false_reject_clear"


class Stage:
    """One judged state of dev: the config it was run with and where its outputs are."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        p = cfg["paths"]
        self.meta = read_csv(REPO_ROOT / p["metadata"])
        self.finals = read_csv(REPO_ROOT / p["final_decisions"])
        self.truth = load_truth(read_json(REPO_ROOT / p["annotations"]), self.meta)
        self.records = {r["item_id"]: r for r in read_jsonl(REPO_ROOT / p["detections"])}
        self.th = load_yaml(REPO_ROOT / cfg["thresholds"])


def make_sample(rc: dict, stage: Stage, path: Path) -> list[dict]:
    """Seeded sample of dev first-inspection zones holding both 재검 and auto-decided zones."""
    if path.exists():
        return read_csv(path)
    sc = rc["sample"]
    first = {f["weld_id"]: f["first_decision"] for f in stage.finals}
    rows = [r for r in stage.meta if str(r["inspection_round"]) == "1"]
    rows.sort(key=lambda r: hashlib.sha256(f"{sc['seed']}:{r['weld_id']}".encode()).hexdigest())
    review = [r for r in rows if first.get(r["weld_id"]) == REVIEW]
    auto = [r for r in rows if first.get(r["weld_id"]) != REVIEW]
    size = min(int(sc["size"]), len(rows))
    n_review = min(len(review), max(int(sc["min_review"]), size * len(review) // max(len(rows), 1)))
    picked = sorted(review[:n_review] + auto[:size - n_review], key=lambda r: r["weld_id"])
    if len(picked) < 30:
        raise SystemExit(f"[Fail] 표본은 30개 이상이어야 함: {len(picked)}")
    out = [{"weld_id": r["weld_id"], "image_path": r["image_path"],
            "stratum": "review" if first.get(r["weld_id"]) == REVIEW else "auto"} for r in picked]
    write_csv(path, SAMPLE_COLS, out)
    return out


def draw_evidence(image_path: str, rec: dict | None, boxes: list, th: dict, dest: Path) -> None:
    """AI candidates (red, with confidence) and annotation boxes (green) on one image."""
    gray = read_gray(REPO_ROOT / image_path)
    im = cv2.cvtColor(cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST),
                      cv2.COLOR_GRAY2BGR)
    for b in boxes:
        x0, y0, x1, y1 = [int(round(v * 2)) for v in b]
        cv2.rectangle(im, (x0, y0), (x1, y1), (0, 220, 0), 2)
    for det in (rec or {}).get("detections", []):
        x0, y0, x1, y1 = [int(v * 2) for v in det["bbox"]]
        cv2.rectangle(im, (x0, y0), (x1, y1), (40, 40, 255), 2)
        cv2.putText(im, f"{det['category']} {det['confidence']:.2f}", (x0 + 3, y0 + 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(im, f"red=AI candidate green=annotation pass={th['pass_threshold']} "
                    f"fail={th['fail_threshold']}", (4, 506), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                (255, 255, 255), 1, cv2.LINE_AA)
    write_png(dest, im)


def disagreements(rc: dict, stage: Stage, sample: list[dict], ev_dir: Path, decided: dict):
    finals = {f["weld_id"]: f for f in stage.finals}
    img = {r["weld_id"]: r["image_path"] for r in stage.meta if str(r["inspection_round"]) == "1"}
    rows = []
    for s in sample:
        wid = s["weld_id"]
        ai = finals[wid]["final_decision"]
        ann = FAIL if stage.truth[wid] else PASS
        kind = classify(ai, ann, quality_stats(read_gray(REPO_ROOT / img[wid])), rc["types"])
        if kind is None:
            continue
        dest = ev_dir / f"{wid}.png"
        draw_evidence(img[wid], stage.records.get(wid), stage.truth[wid], stage.th, dest)
        trusted = decided.get(wid, {}).get("trusted_source") or "undecided"
        if trusted not in TRUSTED:
            raise SystemExit(f"[Fail] trusted_source 값 오류 {wid}: {trusted}")
        rows.append({"weld_id": wid, "ai_final": ai, "inspector_label": "",
                     "annotation_label": ann, "disagreement_type": kind,
                     "evidence_image": posix(dest), "trusted_source": trusted})
    return rows


def state(stage: Stage, rows: list[dict], gates: list) -> dict:
    cost = cost_summary(stage.finals, stage.truth, stage.cfg["costs"])
    return {"disagreements": len(rows), "reinspections": cost["reinspections"],
            "total_cost": cost["total_cost"], "gate_results": gates,
            "by_type": dict(sorted(Counter(r["disagreement_type"] for r in rows).items()))}


def rejudge(cfg_path: Path, thresholds: str, out: Path, once: bool) -> dict:
    """Run inspection -> review -> eval with the revised decision config under `out`."""
    from weld_eval.__main__ import _pipeline
    cfg = load_yaml(cfg_path)
    cfg["thresholds"] = thresholds
    done = out / "eval_run.json"
    derived = out / "config.yaml"
    if once and done.exists() and derived.exists() and \
            read_json(done).get("thresholds_sha256") == sha256_file(REPO_ROOT / thresholds):
        print(f"[Pass] 이미 측정함 (같은 개정 설정으로 한 번만 측정): {posix(out)}")
    else:
        _pipeline(cfg, derived, out, derived)
    return load_yaml(derived)


def run(config_path, output) -> int:
    rc = load_yaml(config_path)
    out = Path(output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if rc.get("mode") != "individual":
        raise SystemExit("[Fail] 이 저장소는 개인 진행(mode: individual)만 구현함 - "
                         "검사자 판정을 쓰려면 inspector_labels.csv 비교를 추가해야 함")

    before = Stage(load_yaml(REPO_ROOT / rc["dev_config"]))
    sample = make_sample(rc, before, out / "sample.csv")
    n_rev = sum(s["stratum"] == "review" for s in sample)
    print(f"[Pass] sample: {len(sample)}구역 (재검 {n_rev}, 자동 판정 {len(sample) - n_rev})")

    dpath = out / "trusted_source_decisions.csv"
    decided = {r["weld_id"]: r for r in read_csv(dpath)} if dpath.exists() else {}
    rows = disagreements(rc, before, sample, out / "evidence", decided)
    write_csv(out / "disagreements.csv", DIS_COLS, rows)
    print(f"[Pass] disagreements: {len(rows)}건 "
          f"{dict(Counter(r['disagreement_type'] for r in rows))} -> {posix(out / 'disagreements.csv')}")

    # representative evidence image per type for the report
    fig_dir = REPO_ROOT / rc["figures_dir"]
    for kind in sorted({r["disagreement_type"] for r in rows}):
        rep = next(r for r in rows if r["disagreement_type"] == kind)
        write_png(fig_dir / f"disagreement_{kind}.png", read_bgr(REPO_ROOT / rep["evidence_image"]))
        print(f"[Pass] 유형 대표 근거 이미지: {posix(fig_dir / f'disagreement_{kind}.png')} ({rep['weld_id']})")

    eval_gates = read_json(REPO_ROOT / rc["paths"]["eval_metrics"])["gates"]
    before_state = state(before, rows, eval_gates)

    revised = rc.get("revised_thresholds")
    after_rows = None
    if revised and (REPO_ROOT / revised).exists():
        th2 = load_yaml(REPO_ROOT / revised)
        rev = th2["revision"]
        rpath = out / "criteria_revisions.csv"
        known = {r["version"] for r in read_csv(rpath)} if rpath.exists() else set()
        if th2["version"] not in known:  # append-only: one row per revision
            append_csv(rpath, REV_COLS, [{
                "version": th2["version"], "changed_at": utc_now(), "target_type": rev["target_type"],
                "change": rev["change"], "reason": rev["reason"], "inspector_feedback": "",
                "feedback_applied": "", "code_commit": git_commit()}])
            print(f"[Pass] revision {th2['version']} -> {posix(rpath)}")
        dev2 = rejudge(REPO_ROOT / rc["dev_config"], revised, out / "dev_rejudge", once=False)
        eval2 = rejudge(REPO_ROOT / rc["eval_config"], revised, out / "eval_rejudge", once=True)
        after = Stage(dev2)
        after_rows = disagreements(rc, after, sample, out / "evidence_after", decided)
        write_csv(out / "disagreements_after.csv", DIS_COLS, after_rows)
        after_gates = read_json(out / "eval_rejudge" / "eval_metrics.json")["gates"]
        after_state = state(after, after_rows, after_gates)
        write_json(out / "rejudge_summary.json", {"before": before_state, "after": after_state})
        print(f"[Pass] rejudge {th2['version']}: 불일치 {before_state['disagreements']} -> "
              f"{after_state['disagreements']} / dev 재검 {before_state['reinspections']} -> "
              f"{after_state['reinspections']} / dev 총비용 {before_state['total_cost']} -> "
              f"{after_state['total_cost']} / eval 게이트 통과 "
              f"{all(g['passed'] for g in eval_gates)} -> {all(g['passed'] for g in after_gates)}")

    # per-case trusted source and reason: written by a person, kept across runs
    cases = {r["weld_id"]: r for r in (after_rows or [])}
    cases.update({r["weld_id"]: r for r in rows})
    merged = dict(decided)
    for wid, r in cases.items():
        merged[wid] = {"weld_id": wid, "disagreement_type": r["disagreement_type"],
                       "trusted_source": decided.get(wid, {}).get("trusted_source", "undecided"),
                       "reason": decided.get(wid, {}).get("reason", "")}
    write_csv(dpath, DECISION_COLS, [merged[k] for k in sorted(merged)])
    todo = [w for w in cases if not merged[w]["reason"]]
    if todo:
        print(f"[Info] 신뢰 출처와 이유를 적지 않은 사례 {len(todo)}건: {posix(dpath)} 를 채우고 다시 실행")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args(argv)
    return run(a.config, a.output)


if __name__ == "__main__":
    raise SystemExit(main())
