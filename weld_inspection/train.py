"""Fine-tune the detection model on data/weld/train (CPU).

python -m weld_inspection.train --config configs/train.yaml

Reads data/weld/train and labels/annotations_train.json only (never dev or eval) and writes
the model file and run_args_train.json under models/. The COCO labels are converted to the
model's box/label tensors here. A share of the train photos is held out as validation data
(photo level, so no photo is on both sides); the epoch with the lowest validation loss is kept.
"""
from __future__ import annotations

import argparse
import random
import time
from pathlib import Path

import numpy as np

from weld_common import REPO_ROOT, RunLog, load_yaml, read_csv, read_json
from weld_inspection.detector import load_gray
from weld_inspection.model import build_model, to_tensor


def load_dataset(cfg: dict, log: RunLog):
    meta = read_csv(log.read(REPO_ROOT / cfg["data"]["metadata"]))
    coco = read_json(log.read(REPO_ROOT / cfg["data"]["annotations"]))
    cats = [c["name"] for c in sorted(coco["categories"], key=lambda c: c["id"])]
    cat_index = {c["id"]: i + 1 for i, c in enumerate(sorted(coco["categories"], key=lambda c: c["id"]))}
    img_id = {i["inspection_id"]: i["id"] for i in coco["images"]}
    by_img: dict[int, list] = {}
    for a in coco["annotations"]:
        x, y, w, h = a["bbox"]
        by_img.setdefault(a["image_id"], []).append(([x, y, x + w, y + h], cat_index[a["category_id"]]))
    items = []
    for r in meta:
        if str(r["inspection_round"]) != "1":
            continue
        img = load_gray(REPO_ROOT / r["image_path"])
        anns = [a for a in by_img.get(img_id.get(r["inspection_id"]), [])
                if a[0][2] - a[0][0] >= 2 and a[0][3] - a[0][1] >= 2]
        items.append((img, [a[0] for a in anns], [a[1] for a in anns], r["source_photo"]))
    return items, cats


def augment(img: np.ndarray, boxes: list, rng: random.Random):
    h, w = img.shape
    boxes = [list(b) for b in boxes]
    if rng.random() < 0.5:
        img = img[:, ::-1]
        boxes = [[w - b[2], b[1], w - b[0], b[3]] for b in boxes]
    if rng.random() < 0.5:
        img = img[::-1, :]
        boxes = [[b[0], h - b[3], b[2], h - b[1]] for b in boxes]
    if rng.random() < 0.5:  # mild gain / offset jitter
        gain, off = rng.uniform(0.8, 1.2), rng.uniform(-12, 12)
        img = np.clip(img.astype(np.float32) * gain + off, 0, 255).astype(np.uint8)
    return img, boxes


def main(argv=None) -> int:
    import torch

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args(argv)
    cfg = load_yaml(args.config)
    log = RunLog("weld_inspection.train", args.config)
    log.read(args.config)
    tc = cfg["train"]
    seed = int(tc["seed"])
    torch.manual_seed(seed)
    rng = random.Random(seed)

    all_items, cats = load_dataset(cfg, log)
    photos = sorted({it_[3] for it_ in all_items})
    random.Random(seed + 1).shuffle(photos)
    n_val = max(1, round(len(photos) * float(tc.get("val_fraction", 0.15))))
    val_photos = set(photos[:n_val])
    items = [it_[:3] for it_ in all_items if it_[3] not in val_photos]
    val_items = [it_[:3] for it_ in all_items if it_[3] in val_photos]
    n_def = sum(bool(b) for _, b, _ in items)
    print(f"train: {len(items)} zones (defect {n_def}, normal {len(items) - n_def}), "
          f"validation: {len(val_items)} zones from {n_val} of {len(photos)} photos, classes {cats}")

    def tensors(batch_items):
        return ([to_tensor(img) for img, _, _ in batch_items],
                [{"boxes": torch.tensor(b, dtype=torch.float32).reshape(-1, 4),
                  "labels": torch.tensor(l, dtype=torch.int64)} for _, b, l in batch_items])

    def val_loss() -> float:
        """Mean loss on the held-out photos (train mode gives the losses; no weight update)."""
        total, n = 0.0, 0
        with torch.no_grad():
            for s in range(0, len(val_items), 8):
                batch = val_items[s:s + 8]
                if not any(b for _, b, _ in batch):
                    continue
                total += float(sum(model(*tensors(batch)).values()))
                n += 1
        return total / max(n, 1)
    model = build_model(len(cats) + 1, int(cfg["model"]["min_size"]), pretrained=True)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.SGD(params, lr=float(tc["lr"]), momentum=0.9, weight_decay=1e-4)
    epochs, bs = int(tc["epochs"]), int(tc["batch_size"])
    sched = torch.optim.lr_scheduler.MultiStepLR(opt, milestones=[int(epochs * 0.7), int(epochs * 0.9)],
                                                 gamma=0.1)
    defect_idx = [i for i, it_ in enumerate(items) if it_[1]]
    history, val_history, best = [], [], (float("inf"), 0, None)
    it, warmup = 0, int(tc.get("warmup_steps", 100))
    t0 = time.time()
    for ep in range(1, epochs + 1):
        model.train()
        order = list(range(len(items)))
        rng.shuffle(order)
        total, steps = 0.0, 0
        for s in range(0, len(order), bs):
            images, targets = [], []
            batch = order[s:s + bs]
            if not any(items[i][1] for i in batch):
                # an all-normal batch gives the box head no samples and its loss turns NaN
                batch[0] = rng.choice(defect_idx)
            for i in batch:
                img, boxes, labels = items[i]
                img, boxes = augment(img, boxes, rng)
                images.append(to_tensor(img))
                targets.append({"boxes": torch.tensor(boxes, dtype=torch.float32).reshape(-1, 4),
                                "labels": torch.tensor(labels, dtype=torch.int64)})
            it += 1
            for g in opt.param_groups:  # linear warm-up, then the step schedule
                g["lr"] = sched.get_last_lr()[0] * min(1.0, it / warmup)
            loss = sum(model(images, targets).values())
            if not torch.isfinite(loss):
                raise SystemExit(f"[Fail] loss diverged at epoch {ep} step {steps}")
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 5.0)
            opt.step()
            total += loss.item()
            steps += 1
        sched.step()
        history.append(round(total / steps, 4))
        for m in model.modules():  # keep batch-norm statistics untouched while measuring
            if isinstance(m, torch.nn.modules.batchnorm._BatchNorm):
                m.eval()
        val_history.append(round(val_loss(), 4))
        if val_history[-1] < best[0]:
            best = (val_history[-1], ep, {k: v.clone() for k, v in model.state_dict().items()})
        print(f"epoch {ep}/{epochs} loss={history[-1]} val_loss={val_history[-1]} "
              f"elapsed={time.time() - t0:.0f}s", flush=True)
    model.load_state_dict(best[2])
    print(f"best epoch by validation loss: {best[1]} (val_loss={best[0]})")

    out = REPO_ROOT / cfg["output"]["model"]
    out.parent.mkdir(parents=True, exist_ok=True)
    state = {k: (v.half() if v.is_floating_point() else v) for k, v in model.state_dict().items()}
    torch.save({"arch": cfg["model"]["arch"], "categories": cats,
                "min_size": int(cfg["model"]["min_size"]), "state_dict": state}, out)
    log.wrote(out)
    log.save(out.parent / "run_args_train.json", zones=len(items), defect_zones=n_def,
             validation_zones=len(val_items), validation_photos=sorted(val_photos),
             epochs=epochs, best_epoch=best[1], loss_history=history,
             val_loss_history=val_history, torch=torch.__version__)
    print(f"[Pass] model saved: {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
