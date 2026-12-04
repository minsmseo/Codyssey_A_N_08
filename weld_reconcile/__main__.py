"""Reconcile AI final decisions, inspector labels and annotations; track criteria revisions.

python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --make-sample
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --label --inspector NAME
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile            # disagreements
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --record-revision ...
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --rejudge  # after revision
"""
from __future__ import annotations

import argparse
import hashlib
import os
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw

from weld_common import (FAIL, PASS, REPO_ROOT, REVIEW, git_commit, load_yaml, posix, read_csv,
                         read_json, read_jsonl, sha256_file, utc_now, write_csv, write_json)
from weld_eval.metrics import cost_summary, load_truth

SAMPLE_COLS = ["weld_id", "image_path", "stratum"]
LABEL_COLS = ["weld_id", "inspector_label", "inspector", "labeled_at"]
DIS_COLS = ["weld_id", "ai_final", "inspector_label", "annotation_label", "disagreement_type",
            "evidence_image", "trusted_source"]
REV_COLS = ["version", "changed_at", "target_type", "change", "reason", "inspector_feedback",
            "feedback_applied", "code_commit"]
DECISION_COLS = ["weld_id", "trusted_source", "reason"]

# 불일치 유형 체계: 누가 혼자 다른지 x 어느 방향으로 다른지
TYPES = {
    "ai_missed_defect": "AI 만 합격 (검사자와 어노테이션은 불합격)",
    "ai_false_reject": "AI 만 불합격 (검사자와 어노테이션은 합격)",
    "ai_pending": "AI 가 검토 대기로 남김",
    "inspector_missed_defect": "검사자만 합격 (AI 와 어노테이션은 불합격)",
    "inspector_over_reject": "검사자만 불합격 (AI 와 어노테이션은 합격)",
    "annotation_possibly_missing": "어노테이션만 합격 (AI 와 검사자는 불합격) - 라벨 누락 가능성",
    "annotation_not_visible": "어노테이션만 불합격 (AI 와 검사자는 합격) - 사진에서 결함이 안 보임",
}
# 기본 신뢰 출처 (사람이 trusted_source_decisions.csv 로 사례마다 고쳐 쓴다)
DEFAULT_TRUST = {"ai_missed_defect": "annotation", "ai_false_reject": "annotation",
                 "ai_pending": "inspector", "inspector_missed_defect": "annotation",
                 "inspector_over_reject": "undecided", "annotation_possibly_missing": "undecided",
                 "annotation_not_visible": "undecided"}


def classify(ai: str, insp: str, ann: str) -> str | None:
    if ai == insp == ann:
        return None
    if ai not in (PASS, FAIL):
        return "ai_pending"
    if insp == ann:
        return "ai_missed_defect" if ai == PASS else "ai_false_reject"
    if ai == ann:
        return "inspector_missed_defect" if insp == PASS else "inspector_over_reject"
    return "annotation_possibly_missing" if ann == PASS else "annotation_not_visible"


class Ctx:
    def __init__(self, config_path, output):
        self.cfg = load_yaml(config_path)
        self.out = Path(output)
        self.out.mkdir(parents=True, exist_ok=True)
        self.dev = load_yaml(REPO_ROOT / self.cfg["dev_config"])
        p = self.dev["paths"]
        self.meta = [r for r in read_csv(REPO_ROOT / p["metadata"])
                     if str(r["inspection_round"]) == "1"]
        self.sample_path = self.out / "inspector_sample.csv"
        self.labels_path = REPO_ROOT / self.cfg["paths"]["inspector_labels"]

    def finals(self):
        return read_csv(REPO_ROOT / self.dev["paths"]["final_decisions"])

    def truth(self):
        p = self.dev["paths"]
        return load_truth(read_json(REPO_ROOT / p["annotations"]), read_csv(REPO_ROOT / p["metadata"]))


def make_sample(ctx: Ctx) -> None:
    """Fixed sample of dev first-inspection zones; keeps both review and auto-decided zones."""
    if ctx.sample_path.exists():
        print(f"[Pass] sample already fixed: {posix(ctx.sample_path)} (개정 뒤에도 같은 표본 사용)")
        return
    sc = ctx.cfg["sample"]
    first = {f["weld_id"]: f["first_decision"] for f in ctx.finals()}

    def key(r):
        return hashlib.sha256(f"{sc['seed']}:{r['weld_id']}".encode()).hexdigest()

    rows = sorted(ctx.meta, key=key)
    review = [r for r in rows if first.get(r["weld_id"]) == REVIEW]
    auto = [r for r in rows if first.get(r["weld_id"]) != REVIEW]
    n_review = min(len(review), max(sc["min_review"], sc["size"] * len(review) // max(len(rows), 1)))
    picked = review[:n_review] + auto[:sc["size"] - n_review]
    picked.sort(key=lambda r: r["weld_id"])
    write_csv(ctx.sample_path, SAMPLE_COLS,
              [{"weld_id": r["weld_id"], "image_path": r["image_path"],
                "stratum": "review" if first.get(r["weld_id"]) == REVIEW else "auto"} for r in picked])
    print(f"[Pass] sample: {len(picked)}구역 (재검 {n_review}, 자동 판정 {len(picked) - n_review}) "
          f"-> {posix(ctx.sample_path)}")


def label(ctx: Ctx, inspector: str) -> None:
    """Interactive labelling: the inspector sees only the image, not the AI result or annotation."""
    sample = read_csv(ctx.sample_path)
    done = {r["weld_id"]: r for r in read_csv(ctx.labels_path)} if ctx.labels_path.exists() else {}
    for i, s in enumerate(sample, 1):
        if s["weld_id"] in done:
            continue
        img = REPO_ROOT / s["image_path"]
        try:
            os.startfile(img)  # Windows: default image viewer
        except Exception:
            pass
        ans = ""
        while ans not in ("p", "f", "q"):
            ans = input(f"[{i}/{len(sample)}] {s['weld_id']} {s['image_path']} - 합격 p / 불합격 f / 중단 q: ").strip().lower()
        if ans == "q":
            break
        done[s["weld_id"]] = {"weld_id": s["weld_id"], "inspector_label": PASS if ans == "p" else FAIL,
                              "inspector": inspector, "labeled_at": utc_now()}
        write_csv(ctx.labels_path, LABEL_COLS, [done[k] for k in sorted(done)])
    print(f"[Pass] inspector labels: {len(done)}/{len(sample)} -> {posix(ctx.labels_path)}")


def evidence(ctx: Ctx, weld_id: str, image_path: str, rec: dict, boxes: list) -> str:
    """AI candidates (red, with confidence) and annotation boxes (green) on one image."""
    with Image.open(REPO_ROOT / image_path) as im:
        im = im.convert("RGB").resize((512, 512), Image.NEAREST)
    d = ImageDraw.Draw(im)
    for b in boxes:
        d.rectangle([v * 2 for v in b], outline=(0, 220, 0), width=2)
    for det in (rec or {}).get("detections", []):
        x0, y0, x1, y1 = [v * 2 for v in det["bbox"]]
        d.rectangle([x0, y0, x1, y1], outline=(255, 40, 40), width=2)
        d.text((x0 + 3, y0 + 3), f"{det['category']} {det['confidence']:.2f}", fill=(255, 255, 0))
    d.text((4, 496), "red=AI candidate  green=annotation", fill=(255, 255, 255))
    path = ctx.out / "evidence" / f"{weld_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return posix(path)


def compute(ctx: Ctx, draw: bool = True) -> tuple[list[dict], dict]:
    if not ctx.labels_path.exists():
        raise SystemExit(f"[Fail] 검사자 판정 파일이 없음: {posix(ctx.labels_path)} "
                         f"(--make-sample 다음 --label 로 만든다)")
    labels = {r["weld_id"]: r["inspector_label"] for r in read_csv(ctx.labels_path)}
    sample = read_csv(ctx.sample_path) if ctx.sample_path.exists() else \
        [{"weld_id": w} for w in sorted(labels)]
    missing = [s["weld_id"] for s in sample if s["weld_id"] not in labels]
    if missing:
        raise SystemExit(f"[Fail] 검사자 판정이 빠진 표본 {len(missing)}건: {missing[:5]}")
    if len(sample) < 30:
        raise SystemExit(f"[Fail] 검사자 표본은 30개 이상: {len(sample)}")
    finals = {f["weld_id"]: f for f in ctx.finals()}
    truth = ctx.truth()
    recs = {r["item_id"]: r for r in read_jsonl(REPO_ROOT / ctx.dev["paths"]["detections"])}
    img = {r["weld_id"]: r["image_path"] for r in ctx.meta}
    dpath = ctx.out / "trusted_source_decisions.csv"
    decided = {r["weld_id"]: r for r in read_csv(dpath)} if dpath.exists() else {}
    rows = []
    for s in sample:
        wid = s["weld_id"]
        ai = finals[wid]["final_decision"]
        ann = FAIL if truth[wid] else PASS
        kind = classify(ai, labels[wid], ann)
        if kind is None:
            continue
        trusted = decided.get(wid, {}).get("trusted_source") or DEFAULT_TRUST[kind]
        ev = evidence(ctx, wid, img[wid], recs.get(wid), truth[wid]) if draw else \
            posix(ctx.out / "evidence" / f"{wid}.png")
        rows.append({"weld_id": wid, "ai_final": ai, "inspector_label": labels[wid],
                     "annotation_label": ann, "disagreement_type": kind, "evidence_image": ev,
                     "trusted_source": trusted})
    # template for the per-case reasons the human fills in
    current = {r["weld_id"]: {"weld_id": r["weld_id"], "trusted_source": r["trusted_source"],
                              "reason": decided.get(r["weld_id"], {}).get("reason", "")} for r in rows}
    # cases that stopped disagreeing after a revision keep their recorded reason
    merged = {**{k: v for k, v in decided.items() if k not in current}, **current}
    write_csv(dpath, DECISION_COLS, [merged[k] for k in sorted(merged)])
    return rows, snapshot(ctx, rows)


def snapshot(ctx: Ctx, rows: list[dict]) -> dict:
    cost = cost_summary(ctx.finals(), ctx.truth(), ctx.dev["costs"])
    em = REPO_ROOT / ctx.cfg["paths"]["eval_metrics"]
    gates = read_json(em)["gates"] if em.exists() else []
    return {"disagreements": len(rows), "reinspections": cost["reinspections"],
            "total_cost": cost["total_cost"], "gate_results": gates,
            "by_type": dict(sorted(Counter(r["disagreement_type"] for r in rows).items())),
            "thresholds_sha256": sha256_file(REPO_ROOT / ctx.dev["thresholds"])}


def record_revision(ctx: Ctx, a) -> None:
    path = ctx.out / "criteria_revisions.csv"
    rows = read_csv(path) if path.exists() else []
    if a.feedback_applied not in ("반영", "미반영"):
        raise SystemExit("[Fail] --feedback-applied 는 반영 또는 미반영")
    rows.append({"version": a.version, "changed_at": utc_now(), "target_type": a.target_type,
                 "change": a.change, "reason": a.reason, "inspector_feedback": a.inspector_feedback,
                 "feedback_applied": a.feedback_applied, "code_commit": git_commit()})
    write_csv(path, REV_COLS, rows)
    print(f"[Pass] revision {a.version} -> {posix(path)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--make-sample", action="store_true")
    ap.add_argument("--label", action="store_true")
    ap.add_argument("--inspector", default="inspector")
    ap.add_argument("--rejudge", action="store_true")
    ap.add_argument("--record-revision", action="store_true")
    for k in ("version", "target-type", "change", "reason", "inspector-feedback", "feedback-applied"):
        ap.add_argument(f"--{k}", default="")
    a = ap.parse_args(argv)
    ctx = Ctx(a.config, a.output)
    if a.make_sample:
        make_sample(ctx)
        return 0
    if a.label:
        label(ctx, a.inspector)
        return 0
    if a.record_revision:
        record_revision(ctx, a)
        return 0
    rows, snap = compute(ctx)
    before_path = ctx.out / "before_snapshot.json"
    if a.rejudge:
        if not before_path.exists():
            raise SystemExit("[Fail] 개정 전 실행 기록(before_snapshot.json)이 없음")
        before = read_json(before_path)
        write_csv(ctx.out / "disagreements_after.csv", DIS_COLS, rows)
        keys = ("disagreements", "reinspections", "total_cost", "gate_results", "by_type")
        write_json(ctx.out / "rejudge_summary.json",
                   {"before": {k: before[k] for k in keys}, "after": {k: snap[k] for k in keys}})
        print(f"[Pass] rejudge: 불일치 {before['disagreements']} -> {snap['disagreements']}, "
              f"재검 {before['reinspections']} -> {snap['reinspections']}, "
              f"총비용 {before['total_cost']} -> {snap['total_cost']}")
        return 0
    write_csv(ctx.out / "disagreements.csv", DIS_COLS, rows)
    write_json(before_path, snap)
    print(f"[Pass] disagreements: {len(rows)}건 {snap['by_type']} -> {posix(ctx.out / 'disagreements.csv')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
