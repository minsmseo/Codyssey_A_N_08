"""Fine-tuned detection model (bonus 5): Faster R-CNN with a MobileNetV3-FPN backbone."""
from __future__ import annotations

from pathlib import Path

import numpy as np


def build_model(num_classes: int, min_size: int, pretrained: bool, score_thresh: float = 0.02):
    import torchvision
    from torchvision.models.detection import (FasterRCNN_MobileNet_V3_Large_FPN_Weights,
                                              fasterrcnn_mobilenet_v3_large_fpn)
    from torchvision.models.detection.faster_rcnn import FastRCNNPredictor

    weights = FasterRCNN_MobileNet_V3_Large_FPN_Weights.COCO_V1 if pretrained else None
    model = fasterrcnn_mobilenet_v3_large_fpn(
        weights=weights, weights_backbone=None, min_size=min_size, max_size=min_size,
        box_score_thresh=score_thresh, box_detections_per_img=20)
    in_features = model.roi_heads.box_predictor.cls_score.in_features
    model.roi_heads.box_predictor = FastRCNNPredictor(in_features, num_classes)
    return model


def to_tensor(img: np.ndarray):
    import torch
    t = torch.from_numpy(np.array(img, dtype=np.uint8)).float().div(255.0)
    return t.unsqueeze(0).repeat(3, 1, 1)


class TorchDetector:
    """Confidence = the model's class score. It ranks candidates; it is not calibrated."""

    def __init__(self, path: Path, th: dict):
        import torch
        self.torch = torch
        ck = torch.load(path, map_location="cpu", weights_only=True)
        self.name = ck["arch"]
        self.categories = ck["categories"]
        self.model = build_model(len(self.categories) + 1, ck["min_size"], pretrained=False,
                                 score_thresh=float(th.get("model_min_score", 0.02)))
        self.model.load_state_dict({k: v.float() if v.is_floating_point() else v
                                    for k, v in ck["state_dict"].items()})
        self.model.eval()
        torch.set_num_threads(max(1, torch.get_num_threads()))

    def detect(self, img: np.ndarray, flags: list[str]) -> tuple[list[dict], float]:
        with self.torch.no_grad():
            out = self.model([to_tensor(img)])[0]
        h, w = img.shape
        dets = []
        for box, label, score in zip(out["boxes"].tolist(), out["labels"].tolist(),
                                     out["scores"].tolist()):
            x0, y0, x1, y1 = box
            x0, y0 = max(0, int(round(x0))), max(0, int(round(y0)))
            x1, y1 = min(w, int(round(x1))), min(h, int(round(y1)))
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            dets.append({"category": self.categories[label - 1], "bbox": [x0, y0, x1, y1],
                         "confidence": round(float(score), 4)})
        dets.sort(key=lambda d: -d["confidence"])
        dets = dets[:5]
        return dets, (dets[0]["confidence"] if dets else 0.0)
