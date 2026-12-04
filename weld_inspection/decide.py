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

    * confidence >= fail_threshold            -> 불합격 (also under poor image quality:
      a defect that is visible despite the poor image is still a defect)
    * poor image quality, otherwise            -> 재검 (never auto-pass what we could not see)
    * pass_threshold <= confidence < fail      -> 재검 (낮은 신뢰도)
    * confidence < pass_threshold, good image  -> 자동 합격
    """
    conf = max_confidence(record)
    p, f = float(th["pass_threshold"]), float(th["fail_threshold"])
    flags = [x for x in (record.get("quality_flags") or []) if x in FLAG_REASON]
    if conf >= f:
        return FAIL, "max_confidence>=fail_threshold", []
    reasons = []
    if p <= conf < f:
        reasons.append(REASON_LOW_CONF)
    reasons += [FLAG_REASON[x] for x in ("low_light", "glare") if x in flags]
    if reasons:
        return REVIEW, ";".join(reasons), reasons
    return AUTO_PASS, "max_confidence<pass_threshold", []
