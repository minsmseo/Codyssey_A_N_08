"""Image-quality check. The formula and its thresholds live in configs/thresholds.yaml."""
from __future__ import annotations

import numpy as np


def quality_stats(img: np.ndarray) -> dict:
    return {"mean": float(img.mean()),
            "saturated_fraction": float((img >= 250).mean())}


def quality_flags(img: np.ndarray, qc: dict) -> list[str]:
    """low_light: mean brightness below the limit.
    glare: share of saturated pixels (>= 250) above the limit."""
    s = quality_stats(img)
    flags = []
    if s["mean"] < qc["low_light"]["mean_below"]:
        flags.append("low_light")
    if s["saturated_fraction"] > qc["glare"]["saturated_fraction_above"]:
        flags.append("glare")
    return flags
