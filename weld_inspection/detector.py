"""Candidate detectors.

rule_saliency (the one image-processing method of the required part): multi-scale
  centre/surround saliency on OpenCV integral images (cv2.integral).
  A weld defect in this data is a blob tens to ~150 px wide whose brightness or texture
  differs from the surface around it, so every window is scored by
      |mean_in - mean_ring| / sigma  +  w_tex * |std_in - std_ring| / sigma
  (sigma = global standard deviation, which makes the score invariant to the low_light
  gain). Saturated glare pixels are replaced by the median and windows mostly covered by
  glare are skipped. The confidence is a monotone squash of the score to 0..1 - it orders
  candidates, it is not a defect probability.

A trained model (bonus 5) plugs in through build_detector when thresholds.yaml names one.
"""
from __future__ import annotations

import cv2
import numpy as np

from weld_common import read_gray


def load_gray(path) -> np.ndarray:
    return read_gray(path)


def _integral(a: np.ndarray) -> np.ndarray:
    """Summed-area table with a leading zero row and column (cv2.integral)."""
    return cv2.integral(a, sdepth=cv2.CV_64F)


def _box_sum(ii, x0, y0, x1, y1):
    return ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]


def _iou(a, b) -> float:
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class RuleSaliencyDetector:
    name = "rule_saliency"

    def __init__(self, dc: dict):
        self.c = dc

    def detect(self, img: np.ndarray, flags: list[str]) -> tuple[list[dict], float]:
        c = self.c
        H, W = img.shape
        f = img.astype(np.float64)
        sat = img >= c["saturation_level"]
        if sat.any():
            f[sat] = np.median(f[~sat]) if (~sat).any() else 0.0
        sigma = float(f.std()) + 1e-6
        mu = float(f.mean())
        ii, ii2, isat = _integral(f), _integral(f * f), _integral(sat.astype(np.float64))
        cands = []
        stride = c["stride"]
        for bw, bh in c["window_sizes"]:
            m = int(round(c["ring"] * min(bw, bh)))
            xs = np.arange(0, W - bw + 1, stride)
            ys = np.arange(0, H - bh + 1, stride)
            X0, Y0 = np.meshgrid(xs, ys)
            X1, Y1 = X0 + bw, Y0 + bh
            OX0, OY0 = np.maximum(X0 - m, 0), np.maximum(Y0 - m, 0)
            OX1, OY1 = np.minimum(X1 + m, W), np.minimum(Y1 + m, H)
            n_in = float(bw * bh)
            n_ring = (OX1 - OX0) * (OY1 - OY0) - n_in
            s_in, s_out = _box_sum(ii, X0, Y0, X1, Y1), _box_sum(ii, OX0, OY0, OX1, OY1)
            q_in, q_out = _box_sum(ii2, X0, Y0, X1, Y1), _box_sum(ii2, OX0, OY0, OX1, OY1)
            mean_in = s_in / n_in
            mean_ring = (s_out - s_in) / np.maximum(n_ring, 1)
            std_in = np.sqrt(np.maximum(q_in / n_in - mean_in ** 2, 0))
            var_ring = (q_out - q_in) / np.maximum(n_ring, 1) - mean_ring ** 2
            std_ring = np.sqrt(np.maximum(var_ring, 0))
            score = (np.abs(mean_in - mean_ring) + c["texture_weight"] * np.abs(std_in - std_ring)
                     + c["contrast_weight"] * std_in) / sigma
            sat_frac = _box_sum(isat, X0, Y0, X1, Y1) / n_in
            score = np.where(sat_frac > c["max_saturated_in_window"], 0.0, score)
            sign = mean_in - mean_ring
            for j, i in zip(*np.nonzero(score > c["min_score"])):
                cands.append((float(score[j, i]), int(X0[j, i]), int(Y0[j, i]), int(X1[j, i]),
                              int(Y1[j, i]), float(sign[j, i]), float(std_in[j, i]), bw / bh))
        cands.sort(key=lambda t: -t[0])
        kept = []
        for cand in cands:
            if all(_iou(cand[1:5], k[1:5]) < c["nms_iou"] for k in kept):
                kept.append(cand)
                if len(kept) >= c["max_candidates"]:
                    break
        dets = []
        for s, x0, y0, x1, y1, sign, std_in, aspect in kept:
            conf = 1.0 - float(np.exp(-max(s - c["score_offset"], 0.0) / c["score_scale"]))
            if aspect >= 2.0 or aspect <= 0.5:
                cat = "undercut"          # long narrow groove along the bead
            elif sign < 0 and std_in / sigma < 1.0:
                cat = "slag_inclusion"    # dark lump
            else:
                cat = "spatter"           # bright / high-contrast blob
            dets.append({"category": cat, "bbox": [x0, y0, x1, y1], "confidence": round(conf, 4)})
        dets.sort(key=lambda d: -d["confidence"])
        score = dets[0]["confidence"] if dets else 0.0
        return dets, score


def build_detector(th: dict, log=None):
    method = th.get("method", "rule_saliency")
    if method == "rule_saliency":
        return RuleSaliencyDetector(th["detector"])
    if method == "fasterrcnn_mobilenet":
        from weld_common import REPO_ROOT
        from weld_inspection.model import TorchDetector
        path = REPO_ROOT / th["model_path"]
        if not path.exists():
            raise SystemExit(f"[Fail] 모델 파일이 없음: {th['model_path']} "
                             f"(python -m weld_inspection.train --config configs/train.yaml)")
        if log is not None:
            log.read(path)
        return TorchDetector(path, th)
    raise SystemExit(f"[Fail] unknown detection method: {method}")
