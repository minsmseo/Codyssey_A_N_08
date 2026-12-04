"""Evaluation: metrics, cost, gates - and peer-challenge variants.

python -m weld_eval --config configs/<split>.yaml --output outputs/<split>
python -m weld_eval --config configs/eval.yaml --output outputs/challenge_seed --challenge seed:20260901
python -m weld_eval --config configs/eval.yaml --output outputs/challenge_cost \
    --challenge cost:miss=120,reject=20,review=6
"""
from __future__ import annotations

import argparse
import copy
from pathlib import Path

import yaml

from weld_common import (AUTO_PASS, FAIL, PASS, REPO_ROOT, RunLog, git_commit, load_yaml, posix,
                         read_csv, read_json, read_jsonl, sha256_file, utc_now, write_json)
from weld_eval.metrics import (cost_summary, detection_counts, detection_metrics, gate_results,
                               load_truth)


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def run(config_path, output, cfg: dict | None = None, config_hash_path=None) -> dict:
    cfg = cfg or load_yaml(config_path)
    paths = cfg["paths"]
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    log = RunLog("weld_eval", config_path)
    log.read(config_path)
    th_path = REPO_ROOT / cfg["thresholds"]
    th = load_yaml(log.read(th_path))

    # eval_run.json is written before any annotation is read
    run_rec = {"code_commit": git_commit(),
               "config_sha256": sha256_file(config_hash_path or config_path),
               "thresholds_sha256": sha256_file(th_path)}
    model = th.get("model_path")
    if model and (REPO_ROOT / model).exists():
        run_rec["model_sha256"] = sha256_file(REPO_ROOT / model)
    run_rec["recorded_at"] = utc_now()
    dry = cfg["split"] == "dry_run"
    write_json(log.wrote(out / "eval_run.json"), run_rec)

    finals = read_csv(log.read(REPO_ROOT / paths["final_decisions"]))
    records = read_jsonl(log.read(REPO_ROOT / paths["detections"]))
    meta = read_csv(log.read(REPO_ROOT / paths["metadata"]))
    coco = read_json(log.read(REPO_ROOT / paths["annotations"]))
    truth = load_truth(coco, meta)
    condition = {r["weld_id"]: r["condition"] for r in meta if str(r["inspection_round"]) == "1"}

    cost = cost_summary(finals, truth, cfg["costs"])
    write_json(log.wrote(out / "cost_summary.json"), _public(cost))
    result = {"cost": cost}

    # baseline for the report: one fixed threshold, no review
    bt = float(cfg.get("baseline_threshold", 0.5))
    base_finals = [{"weld_id": f["weld_id"],
                    "first_decision": FAIL if float(f["max_confidence"]) >= bt else AUTO_PASS,
                    "final_decision": FAIL if float(f["max_confidence"]) >= bt else PASS}
                   for f in finals]
    baseline = cost_summary(base_finals, truth, cfg["costs"])
    write_json(log.wrote(out / "baseline_cost_summary.json"),
               {"threshold": bt, **_public(baseline)})

    if not dry:
        rows = detection_counts(records, truth, condition, float(th["pass_threshold"]))
        by, overall = detection_metrics(rows)
        gates = gate_results(by, overall, cost, cfg["gates"])
        keys = ("recall", "precision", "image_false_alarm_rate")
        metrics = {"by_condition": {c: {k: by[c][k] for k in keys} for c in by},
                   "overall": {k: overall[k] for k in keys},
                   "gates": gates, "passed": all(g["passed"] for g in gates),
                   "counts": {"overall": overall, "by_condition": by},
                   "computed_at": utc_now()}
        write_json(log.wrote(out / "eval_metrics.json"), metrics)
        result["metrics"] = metrics
        for g in gates:
            print(f"[{'Pass' if g['passed'] else 'Fail'}] gate {g['name']}: value={g['value']} "
                  f"threshold={g['threshold']}")
    log.save(out / "run_args_eval.json")
    print(f"[{'Pass' if dry or result['metrics']['passed'] else 'Fail'}] eval {cfg['split']}: "
          f"total_cost={cost['total_cost']} missed={cost['missed_defects']} "
          f"false_rejects={cost['false_rejects']} reinspections={cost['reinspections']} "
          f"(baseline@{bt}: {baseline['total_cost']}) -> {out}")
    return result


# ----------------------------------------------------------------------------- peer challenge
COST_RULES = {"miss": ("missed_defect", 80, 140, 10), "reject": ("false_reject", 10, 25, 5),
              "review": ("reinspection", 2, 8, 2)}


def _parse_challenge(spec: str) -> tuple[str, object]:
    kind, _, value = spec.partition(":")
    if kind == "seed":
        seed = int(value)
        if not 20260824 <= seed <= 20260930:
            raise SystemExit("[Fail] seed 변형은 20260824 ~ 20260930 의 정수")
        return kind, seed
    if kind == "cost":
        costs = {}
        for part in value.split(","):
            k, _, v = part.partition("=")
            if k not in COST_RULES:
                raise SystemExit(f"[Fail] cost 변형 키는 miss, reject, review: {k}")
            key, lo, hi, step = COST_RULES[k]
            v = int(v)
            if not lo <= v <= hi or (v - lo) % step:
                raise SystemExit(f"[Fail] {k} 값은 {lo} ~ {hi} ({step} 단위): {v}")
            costs[key] = v
        if not costs:
            raise SystemExit("[Fail] cost 변형 값이 없음")
        return kind, costs
    raise SystemExit(f"[Fail] 알 수 없는 변형: {spec}")


def _pipeline(cfg: dict, cfg_path: Path, out: Path, hash_path: Path) -> dict:
    """inspection -> review -> eval, all artefacts under `out`."""
    from weld_inspection.__main__ import run as inspect
    from weld_review.__main__ import run as review
    cfg = copy.deepcopy(cfg)
    for key in ("detections", "first_decisions", "review_queue", "final_decisions"):
        cfg["paths"][key] = posix(out / Path(cfg["paths"][key]).name)
    out.mkdir(parents=True, exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    inspect(cfg_path, out)
    review(cfg_path, out)
    return run(cfg_path, out, config_hash_path=hash_path)


def run_challenge(config_path, output, spec: str) -> int:
    kind, value = _parse_challenge(spec)
    base_cfg = load_yaml(config_path)
    out = Path(output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    commit_before = git_commit()

    ch_cfg = copy.deepcopy(base_cfg)
    if kind == "seed":
        from weld_data.generate import generate_peer_challenge
        data_cfg = load_yaml(REPO_ROOT / base_cfg["data_config"])
        root = REPO_ROOT / "data" / "weld"
        res = generate_peer_challenge(data_cfg, value, root)
        print(f"[Pass] generated peer_challenge (seed {value}): zones={res['zones']}")
        ch_cfg["split"] = "peer_challenge"
        ch_cfg["paths"].update({
            "input": "data/weld/peer_challenge",
            "metadata": "data/weld/peer_challenge/metadata.csv",
            "annotations": "data/weld/labels/annotations_peer_challenge.json",
            "review_outcomes": "data/weld/labels/review_outcomes_peer_challenge.csv"})
        challenge_value = str(value)
    else:
        ch_cfg["costs"].update(value)
        challenge_value = ",".join(f"{k}={v}" for k, v in value.items())

    base = _pipeline(base_cfg, out / "base" / "config.yaml", out / "base", Path(config_path))
    ch_cfg_path = out / "challenge_config.yaml"
    chal = _pipeline(ch_cfg, ch_cfg_path, out, ch_cfg_path)

    insp_inputs = read_json(out / "run_args_inspection.json")["inputs"]
    exposed = any("annotations_" in p or "review_outcomes_" in p for p in insp_inputs)
    commit_after = git_commit()
    bg, cg = base["metrics"]["gates"], chal["metrics"]["gates"]
    write_json(out / "peer_challenge_run.json", {
        "challenge_type": kind, "challenge_value": challenge_value,
        "base_config_hash": sha256_file(config_path),
        "challenge_config_hash": sha256_file(ch_cfg_path),
        "code_commit_before": commit_before, "code_commit_after": commit_after,
        "code_changed": commit_before != commit_after,
        "inspection_labels_exposed": exposed,
        "base_gate_results": bg, "challenge_gate_results": cg,
        "gate_deltas": {b["name"]: c["value"] - b["value"] for b, c in zip(bg, cg)},
        "base_passed": base["metrics"]["passed"], "challenge_passed": chal["metrics"]["passed"],
    })
    ok = chal["metrics"]["passed"]
    print(f"[{'Pass' if ok else 'Fail'}] peer challenge {spec} -> {posix(out / 'peer_challenge_run.json')}")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--challenge", default=None)
    args = ap.parse_args(argv)
    if args.challenge:
        return run_challenge(args.config, args.output, args.challenge)
    res = run(args.config, args.output)
    return 0 if "metrics" not in res or res["metrics"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
