"""Cost-aware three-way first decision: 자동 합격 / 불합격 / 재검.

Inputs are limited to quality_flags, detections and anomaly_score, so the same rule
works for our own detections and for inspection records from an earlier mission.
"""
from __future__ import annotations

from weld_common import AUTO_PASS, FAIL, REVIEW

REASON_LOW_CONF = "낮은 신뢰도"
FLAG_REASON = {"low_light": "저조도", "glare": "강한 반사"}


def max_confidence(record: dict) -> float:
    dets = record.get("detections") or []
    if dets:
        return float(max(d["confidence"] for d in dets))
    return float(record.get("anomaly_score") or 0.0)


def condition_from_flags(flags) -> str:
    if "low_light" in flags:
        return "low_light"
    if "glare" in flags:
        return "glare"
    return "standard"


def first_decision(record: dict, th: dict) -> tuple[str, str, list[str]]:
    """-> (decision, decision_reason, review_reasons).

    * poor image quality                        -> 재검, whatever the confidence is
      (neither an auto pass nor an auto reject is trusted on an image we could not see well)
    * good image, confidence >= fail_threshold  -> 불합격
    * good image, pass <= confidence < fail     -> 재검 (낮은 신뢰도)
    * good image, confidence < pass_threshold   -> 자동 합격
    """
    conf = max_confidence(record)
    p, f = float(th["pass_threshold"]), float(th["fail_threshold"])
    if not 0.0 <= p < f <= 1.0:
        raise SystemExit(f"[Fail] 0 <= pass_threshold < fail_threshold <= 1 이어야 함: {p} {f}")
    flags = [x for x in (record.get("quality_flags") or []) if x in FLAG_REASON]
    reasons = []
    if p <= conf < f:
        reasons.append(REASON_LOW_CONF)
    reasons += [FLAG_REASON[x] for x in ("low_light", "glare") if x in flags]
    if flags or reasons:
        return REVIEW, ";".join(reasons), reasons
    if conf >= f:
        return FAIL, "max_confidence>=fail_threshold", []
    return AUTO_PASS, "max_confidence<pass_threshold", []
