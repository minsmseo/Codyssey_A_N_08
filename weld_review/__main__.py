"""Review step: resolve the 재검 queue with review input and fix final decisions.

python -m weld_review --config configs/<split>.yaml --output outputs/<split> [--outcomes FILE]
                      [--no-outcomes] [--interactive]

Review input is the mock review file (annotation based) unless --outcomes gives another one.
Without review input a queued zone stays 검토 대기 - it is never turned into an auto pass.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from weld_common import (AUTO_PASS, FAIL, PASS, PENDING, REPO_ROOT, REVIEW, RunLog, append_csv,
                         load_yaml, read_csv, read_gray, sha256_file, utc_now, write_csv)

FINAL_COLS = ["weld_id", "first_decision", "final_decision", "reviewer", "changed_at", "condition",
              "max_confidence"]
HIST_COLS = ["weld_id", "seq", "decision", "actor", "changed_at"]


def _open_evidence(path: str, log: RunLog) -> bool:
    """Open the second image as review evidence (proves it exists and is readable)."""
    if not path:
        return False
    p = REPO_ROOT / path
    try:
        read_gray(p)
        log.read(p)
        return True
    except Exception:
        return False


def run(config_path, output, outcomes_path=None, no_outcomes=False, interactive=False) -> dict:
    cfg = load_yaml(config_path)
    paths = cfg["paths"]
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    log = RunLog("weld_review", config_path)
    log.read(config_path)

    queue_path = REPO_ROOT / paths["review_queue"]
    first_path = REPO_ROOT / paths["first_decisions"]
    # hashes are taken before any review input is read
    queue_sha = {queue_path.name: sha256_file(queue_path), first_path.name: sha256_file(first_path)}
    queue = read_csv(log.read(queue_path))
    first = read_csv(log.read(first_path))
    meta = read_csv(log.read(REPO_ROOT / paths["metadata"]))
    condition = {r["weld_id"]: r["condition"] for r in meta if str(r["inspection_round"]) == "1"}

    reviewer = cfg.get("reviewer", "mock_annotation_review")
    queued = {q["weld_id"]: q for q in queue}
    outcomes = {}
    if not no_outcomes and not interactive:
        src = Path(outcomes_path) if outcomes_path else REPO_ROOT / paths["review_outcomes"]
        if src.exists():  # only the rows of zones that are in the review queue are used
            outcomes = {r["weld_id"]: r["final_label"] for r in read_csv(log.read(src))
                        if r["weld_id"] in queued}

    # decision_history.csv is append-only: rows are added when a decision is set or changes,
    # earlier rows are never rewritten. A re-run with the same result adds nothing.
    hist_path = out / "decision_history.csv"
    past: dict[str, list[str]] = {}
    if hist_path.exists():
        for h in read_csv(hist_path):
            past.setdefault(h["weld_id"], []).append(h["decision"])
    finals, history = [], []

    def record(wid, chain):
        """chain: [(decision, actor, changed_at)] - first decision, then the review result."""
        old = past.setdefault(wid, [])
        want = [c[0] for c in chain]
        if old[-len(want):] == want:
            return
        if old and old[-1] == want[0]:
            chain = chain[1:]  # e.g. 재검 was already recorded while the zone was 검토 대기
        for decision, actor, when in chain:
            old.append(decision)
            history.append({"weld_id": wid, "seq": len(old), "decision": decision, "actor": actor,
                            "changed_at": when})

    for f in first:
        wid, fd = f["weld_id"], f["first_decision"]
        now = utc_now()
        chain = [(fd, "system", now)]
        if fd == AUTO_PASS:
            final, actor = PASS, "system"
        elif fd == FAIL:
            final, actor = FAIL, "system"
        else:
            q = queued.get(wid, {})
            _open_evidence(q.get("second_image", ""), log)
            label = None
            if interactive:
                ans = input(f"{wid} [{q.get('review_reason', '')}] 근거 {q.get('second_image') or '(없음)'}"
                            f" - 결함이면 d, 정상이면 n, 건너뛰려면 Enter: ").strip().lower()
                label = {"d": "defect", "n": "normal"}.get(ans)
            elif wid in outcomes:
                label = outcomes[wid]
            if label is None:
                final, actor = PENDING, "system"
            else:
                final, actor = (PASS if label == "normal" else FAIL), reviewer
                now = utc_now()
                chain.append((final, actor, now))
        record(wid, chain)
        finals.append({"weld_id": wid, "first_decision": fd, "final_decision": final,
                       "reviewer": actor, "changed_at": now,
                       "condition": condition.get(wid, ""), "max_confidence": f["max_confidence"]})

    write_csv(log.wrote(out / "final_decisions.csv"), FINAL_COLS, finals)
    append_csv(log.wrote(hist_path), HIST_COLS, history)
    log.save(out / "run_args_review.json", queue_sha256=queue_sha)
    n = {k: sum(x["final_decision"] == k for x in finals) for k in (PASS, FAIL, PENDING)}
    print(f"[Pass] review: 재검 {sum(x['first_decision'] == REVIEW for x in finals)}건 -> "
          f"합격={n[PASS]} 불합격={n[FAIL]} 검토 대기={n[PENDING]} -> {out}")
    return {"finals": finals}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--outcomes", default=None, help="다른 검토 결과 CSV (weld_id,final_label,review_note)")
    ap.add_argument("--no-outcomes", action="store_true", help="검토 입력 없이 실행 (재검 구역은 검토 대기)")
    ap.add_argument("--interactive", action="store_true", help="사람이 재검 이미지를 보고 직접 입력")
    args = ap.parse_args(argv)
    run(args.config, args.output, args.outcomes, args.no_outcomes, args.interactive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
