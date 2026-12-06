"""Cut 256x256 grayscale inspection zones from the raw tiles and synthesise conditions.

python -m weld_data.generate --config configs/weld_data.yaml \
    --splits train dev eval dry_run invalid --output data/weld
"""
from __future__ import annotations

import argparse
import platform
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import matplotlib
import numpy as np
import pandas
import yaml

from weld_common import (CONDITIONS, REPO_ROOT, load_yaml, posix, read_bgr, read_csv, read_json,
                         sha256_file, to_gray, write_csv, write_json, write_png)

META_COLS = ["inspection_id", "weld_id", "split", "condition", "inspection_round", "pair_id",
             "source_photo", "width", "height", "image_path"]
PAIR_COLS = ["pair_id", "weld_id", "first_inspection_id", "second_inspection_id", "reason"]
OUTCOME_COLS = ["weld_id", "final_label", "review_note"]
ZONE_COLS = ["weld_id", "tile_file", "tile_hash", "x0", "y0", "kind", "condition",
             "low_light_q", "glare_cx", "glare_cy", "glare_rx", "glare_ry"]
SPLIT_CODE = {"train": 1, "dev": 2, "eval": 3, "dry_run": 4, "invalid": 5, "peer_challenge": 6}
_AUG_PREFIX = re.compile(r"^(?:[A-Za-z]+_)+(?=\d)")


# ----------------------------------------------------------------------------- raw tiles
@dataclass
class Tile:
    path: Path
    name: str
    photo: str
    tile_hash: str
    width: int
    height: int
    boxes: list = field(default_factory=list)  # (category, x, y, w, h) in tile coordinates


def category_name(raw: str) -> str:
    return raw.strip().lower().replace(" ", "_").replace("-", "_")


def split_name(file_name: str) -> tuple[str, str]:
    """-> (photo, tile_hash). Photo = name before '.rf.' without augmentation prefixes."""
    stem, _, rest = file_name.partition(".rf.")
    return _AUG_PREFIX.sub("", stem), rest.rsplit(".", 1)[0]


def load_tiles(src_dir: Path) -> list[Tile]:
    """Read a raw folder; variant copies of one tile (same hash after '.rf.') are merged."""
    coco = read_json(src_dir / "_annotations.coco.json")
    cats = {c["id"]: category_name(c["name"]) for c in coco["categories"]}
    by_image: dict[int, list] = {}
    for a in coco["annotations"]:
        x, y, w, h = a["bbox"]
        by_image.setdefault(a["image_id"], []).append((cats[a["category_id"]], x, y, w, h))
    best: dict[str, Tile] = {}
    for im in sorted(coco["images"], key=lambda i: i["file_name"]):
        path = src_dir / im["file_name"]
        if not path.exists():
            path = src_dir / "images" / im["file_name"]
        if not path.exists():
            continue  # only part of the train folder is downloaded
        photo, tile_hash = split_name(im["file_name"])
        t = Tile(path, im["file_name"], photo, tile_hash, im["width"], im["height"],
                 by_image.get(im["id"], []))
        cur = best.get(tile_hash)
        # prefer the un-augmented copy, then the first by file name
        is_orig = im["file_name"].split(".rf.")[0] == photo
        if cur is None or (is_orig and cur.name.split(".rf.")[0] != cur.photo):
            best[tile_hash] = t
    return sorted(best.values(), key=lambda t: t.name)


# ----------------------------------------------------------------------------- zones
@dataclass
class Zone:
    tile: Tile
    x0: int
    y0: int
    kind: str                      # defect | normal
    labels: list                   # (category, x_min, y_min, x_max, y_max) in zone coordinates
    condition: str = "standard"
    params: dict = field(default_factory=dict)


def _gray(tile: Tile, cache: dict) -> np.ndarray:
    if tile.name not in cache:
        cache[tile.name] = to_gray(read_bgr(tile.path))
    return cache[tile.name]


def classify_window(tile: Tile, x0: int, y0: int, zc: dict):
    """-> ('defect', labels) | ('normal', []) | (None, []) for ambiguous windows."""
    size = zc["size"]
    labels, anchor, touched = [], False, False
    for cat, bx, by, bw, bh in tile.boxes:
        ix0, iy0 = max(bx, x0), max(by, y0)
        ix1, iy1 = min(bx + bw, x0 + size), min(by + bh, y0 + size)
        # margin test for normal zones
        m = zc["normal_margin"]
        if bx < x0 + size + m and bx + bw > x0 - m and by < y0 + size + m and by + bh > y0 - m:
            touched = True
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        visible = (ix1 - ix0) * (iy1 - iy0) / max(bw * bh, 1e-9)
        lx0, ly0 = int(round(ix0 - x0)), int(round(iy0 - y0))
        lx1, ly1 = int(round(ix1 - x0)), int(round(iy1 - y0))
        lx0, ly0, lx1, ly1 = max(lx0, 0), max(ly0, 0), min(lx1, size), min(ly1, size)
        if min(lx1 - lx0, ly1 - ly0) < zc["min_label_side"] or visible < zc["min_label_visible"]:
            continue  # sliver: not a label, and the zone cannot be normal either
        labels.append((cat, lx0, ly0, lx1, ly1))
        if visible >= zc["anchor_visible"]:
            anchor = True
    if anchor:
        return "defect", labels
    if not touched:
        return "normal", []
    return None, []


def inspectable(crop: np.ndarray, zc: dict) -> bool:
    """Normal zones must show a weld surface: reject flat background-only windows."""
    if float(crop.std()) < zc["normal_min_std"]:
        return False
    gy = np.abs(np.diff(crop.astype(np.int16), axis=0)).mean()
    gx = np.abs(np.diff(crop.astype(np.int16), axis=1)).mean()
    return float(gx + gy) >= zc["normal_min_gradient"]


def candidates(tiles: list[Tile], zc: dict, cache: dict) -> list[Zone]:
    size, stride = zc["size"], zc["stride"]
    out = []
    for t in tiles:
        if t.width < size or t.height < size:
            continue
        for y0 in range(0, t.height - size + 1, stride):
            for x0 in range(0, t.width - size + 1, stride):
                kind, labels = classify_window(t, x0, y0, zc)
                if kind is None:
                    continue
                if kind == "normal":
                    g = _gray(t, cache)
                    if not inspectable(g[y0:y0 + size, x0:x0 + size], zc):
                        continue
                out.append(Zone(t, x0, y0, kind, labels))
    return out


def _win_iou(a: Zone, b: Zone, size: int) -> float:
    iw = max(0, size - abs(a.x0 - b.x0))
    ih = max(0, size - abs(a.y0 - b.y0))
    inter = iw * ih
    return inter / (2 * size * size - inter)


def select(cands: list[Zone], n_defect, n_normal, zc: dict, rng) -> list[Zone]:
    """Seeded greedy pick spread over tiles. n_* = None means 'as many as the caps allow'."""
    order = [cands[i] for i in rng.permutation(len(cands))]
    chosen: list[Zone] = []
    per_tile: dict[tuple, int] = {}
    need = {"defect": n_defect, "normal": n_normal}
    got = {"defect": 0, "normal": 0}
    for cap in range(1, zc["max_per_tile"] + 1):
        for z in order:
            if need[z.kind] is not None and got[z.kind] >= need[z.kind]:
                continue
            if per_tile.get((z.tile.name, z.kind), 0) >= cap:
                continue
            if any(c.tile.name == z.tile.name and _win_iou(c, z, zc["size"]) > zc["max_window_iou"]
                   for c in chosen):
                continue
            chosen.append(z)
            per_tile[(z.tile.name, z.kind)] = per_tile.get((z.tile.name, z.kind), 0) + 1
            got[z.kind] += 1
    for k in need:
        if need[k] is not None and got[k] < need[k]:
            raise SystemExit(f"[Fail] not enough {k} zones: {got[k]} < {need[k]}")
    return chosen


# ----------------------------------------------------------------------------- conditions
def synth(crop: np.ndarray, condition: str, rng, sc: dict) -> tuple[np.ndarray, dict]:
    if condition == "low_light":
        q = int(rng.integers(sc["low_light"]["q"][0], sc["low_light"]["q"][1] + 1))
        out = ((crop.astype(np.uint32) * q + 127) // 255).astype(np.uint8)
        return out, {"low_light_q": q}
    if condition == "glare":
        g = sc["glare"]
        cx = int(rng.integers(g["cx"][0], g["cx"][1] + 1))
        cy = int(rng.integers(g["cy"][0], g["cy"][1] + 1))
        rx = int(rng.integers(g["rx"][0], g["rx"][1] + 1))
        ry = int(rng.integers(g["ry"][0], g["ry"][1] + 1))
        yy, xx = np.mgrid[0:crop.shape[0], 0:crop.shape[1]]
        mask = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1.0
        out = crop.copy()
        out[mask] = 255
        return out, {"glare_cx": cx, "glare_cy": cy, "glare_rx": rx, "glare_ry": ry}
    return crop.copy(), {}


def assign_conditions(zones: list[Zone], plan, rng) -> None:
    """plan: {'defect': {cond: n}, 'normal': {cond: n}} or {'ratio': {cond: weight}}."""
    for kind in ("defect", "normal"):
        group = [z for z in zones if z.kind == kind]
        group = [group[i] for i in rng.permutation(len(group))]
        if "ratio" in plan:
            w = np.array([plan["ratio"].get(c, 0) for c in CONDITIONS], dtype=float)
            bounds = np.floor(np.cumsum(w / w.sum()) * len(group)).astype(int)
            start = 0
            for c, end in zip(CONDITIONS, bounds):
                for z in group[start:end]:
                    z.condition = c
                start = end
        else:
            start = 0
            for c in CONDITIONS:
                n = plan[kind].get(c, 0)
                for z in group[start:start + n]:
                    z.condition = c
                start += n


# ----------------------------------------------------------------------------- writing
def _save_png(arr: np.ndarray, path: Path) -> None:
    write_png(path, np.ascontiguousarray(arr))


def write_split(name: str, zones: list[Zone], out_root: Path, seed: int, cfg: dict, cache: dict,
                with_pairs: bool = True, split_dir: str | None = None,
                labels_dir: Path | None = None) -> dict:
    """Write images, metadata, pairs, zone sources, labels and mock review outcomes."""
    zc, sc = cfg["zones"], cfg["conditions"]
    size = zc["size"]
    sdir = out_root / (split_dir or name)
    ldir = labels_dir or (out_root / "labels")
    if sdir.exists():
        shutil.rmtree(sdir)
    (sdir / "images").mkdir(parents=True)
    ldir.mkdir(parents=True, exist_ok=True)
    meta, pairs, outcomes, zrows = [], [], [], []
    coco = {"images": [], "annotations": [],
            "categories": [{"id": i + 1, "name": c} for i, c in enumerate(cfg["categories"])]}
    cat_id = {c["name"]: c["id"] for c in coco["categories"]}
    ann_id = 0
    for i, z in enumerate(zones, 1):
        weld_id = f"{name}_w{i:04d}"
        rng = np.random.default_rng([seed, SPLIT_CODE.get(name, 9), i])
        crop = _gray(z.tile, cache)[z.y0:z.y0 + size, z.x0:z.x0 + size]
        first, params = synth(crop, z.condition, rng, sc)
        z.params = params
        paired = with_pairs and z.condition != "standard"
        pair_id = f"{name}_p{i:04d}" if paired else ""
        rounds = [(1, z.condition, first)] + ([(2, "standard", crop)] if paired else [])
        for rnd, cond, arr in rounds:
            iid = f"{name}_{i:04d}_r{rnd}"
            img_path = sdir / "images" / f"{iid}.png"
            _save_png(arr, img_path)
            rel = posix(img_path)
            meta.append({"inspection_id": iid, "weld_id": weld_id, "split": name, "condition": cond,
                         "inspection_round": rnd, "pair_id": pair_id, "source_photo": z.tile.photo,
                         "width": size, "height": size, "image_path": rel})
            image_id = len(coco["images"]) + 1
            coco["images"].append({"id": image_id, "file_name": rel, "width": size, "height": size,
                                   "weld_id": weld_id, "inspection_id": iid})
            for cat, x0, y0, x1, y1 in z.labels:
                ann_id += 1
                coco["annotations"].append({"id": ann_id, "image_id": image_id,
                                            "category_id": cat_id[cat],
                                            "bbox": [x0, y0, x1 - x0, y1 - y0],
                                            "area": (x1 - x0) * (y1 - y0), "iscrowd": 0})
        if paired:
            pairs.append({"pair_id": pair_id, "weld_id": weld_id,
                          "first_inspection_id": f"{name}_{i:04d}_r1",
                          "second_inspection_id": f"{name}_{i:04d}_r2", "reason": z.condition})
        if z.labels:
            biggest = max(z.labels, key=lambda l: (l[3] - l[1]) * (l[4] - l[2]))[0]
        else:
            biggest = "normal"
        outcomes.append({"weld_id": weld_id, "final_label": biggest,
                         "review_note": "annotation_based_mock_review"})
        zrows.append({"weld_id": weld_id, "tile_file": z.tile.name, "tile_hash": z.tile.tile_hash,
                      "x0": z.x0, "y0": z.y0, "kind": z.kind, "condition": z.condition, **params})
    write_csv(sdir / "metadata.csv", META_COLS, meta)
    write_csv(sdir / "reinspection_pairs.csv", PAIR_COLS, pairs)
    write_csv(sdir / "zone_sources.csv", ZONE_COLS, zrows)
    label_name = "invalid" if name == "invalid" else name
    write_json(ldir / f"annotations_{label_name}.json", coco)
    write_csv(ldir / f"review_outcomes_{label_name}.csv", OUTCOME_COLS,
              outcomes if with_pairs else [])
    return {"zones": len(zones), "defect": sum(z.kind == "defect" for z in zones),
            "normal": sum(z.kind == "normal" for z in zones)}


# ----------------------------------------------------------------------------- splits
def photo_assignment(cfg: dict, tiles: list[Tile]) -> dict[str, list[str]]:
    """Seeded photo-level split of the test folder into dev and eval."""
    rng = np.random.default_rng([cfg["seed"], 100])
    photos = sorted({t.photo for t in tiles})
    photos = [photos[i] for i in rng.permutation(len(photos))]
    n_dev, n_eval = cfg["splits"]["dev"]["photos"], cfg["splits"]["eval"]["photos"]
    if n_dev + n_eval > len(photos):
        raise SystemExit(f"[Fail] {len(photos)} photos < dev {n_dev} + eval {n_eval}")
    return {"dev": sorted(photos[:n_dev]), "eval": sorted(photos[n_dev:n_dev + n_eval]),
            "unassigned": sorted(photos[n_dev + n_eval:])}


def build_eval_like(name: str, tiles: list[Tile], photos: list[str], seed: int, cfg: dict,
                    out_root: Path, cache: dict, counts: dict) -> dict:
    rng = np.random.default_rng([seed, SPLIT_CODE.get(name, 9)])
    sub = [t for t in tiles if t.photo in set(photos)]
    cands = candidates(sub, cfg["zones"], cache)
    zones = select(cands, counts["defect"], counts["normal"], cfg["zones"], rng)
    if "per_condition" in counts:
        plan = {k: {c: counts["per_condition"][k] for c in CONDITIONS} for k in ("defect", "normal")}
    else:
        plan = {"ratio": counts.get("ratio", {c: 1 for c in CONDITIONS})}
    assign_conditions(zones, plan, rng)
    zones = [zones[i] for i in rng.permutation(len(zones))]
    return write_split(name, zones, out_root, seed, cfg, cache)


def build_train(tiles_train: list[Tile], extra: list[Tile], held_out: set[str], seed: int,
                cfg: dict, out_root: Path, cache: dict) -> dict:
    tc = cfg["splits"]["train"]
    seen, pool = set(), []
    for t in list(extra) + list(tiles_train):  # un-augmented copies first
        if t.photo in held_out or t.tile_hash in seen:
            continue
        seen.add(t.tile_hash)
        pool.append(t)
    rng = np.random.default_rng([seed, SPLIT_CODE["train"]])
    cands = candidates(pool, cfg["zones"], cache)
    zones = select(cands, None, None, cfg["zones"], rng)
    d = [z for z in zones if z.kind == "defect"][:tc["max_defect"]]
    n = [z for z in zones if z.kind == "normal"][:tc["max_normal"]]
    zones = d + n
    assign_conditions(zones, {"ratio": tc["condition_ratio"]}, rng)
    zones = [zones[i] for i in rng.permutation(len(zones))]
    return write_split("train", zones, out_root, seed, cfg, cache, with_pairs=False)


def build_invalid(dev_tiles: list[Tile], photos: list[str], seed: int, cfg: dict, out_root: Path,
                  cache: dict) -> dict:
    """Four broken cases, one of each kind, for the validator's failure paths."""
    rng = np.random.default_rng([seed, SPLIT_CODE["invalid"]])
    sub = [t for t in dev_tiles if t.photo in set(photos)]
    zones = select(candidates(sub, cfg["zones"], cache), 2, 2, cfg["zones"], rng)
    zones.sort(key=lambda z: z.kind)  # defect, defect, normal, normal
    sdir = out_root / "invalid_cases"
    res = write_split("invalid", zones, out_root, seed, cfg, cache, with_pairs=True,
                      split_dir="invalid_cases", labels_dir=sdir)
    meta = read_csv(sdir / "metadata.csv")
    # 1) missing image: the normal zone's file is removed but its row stays
    (REPO_ROOT / meta[2]["image_path"]).unlink()
    # 2) bounding box outside the zone
    coco = read_json(sdir / "annotations_invalid.json")
    size = cfg["zones"]["size"]
    a = coco["annotations"][0]
    a["bbox"] = [size - 20, size - 20, 60, 60]
    write_json(sdir / "annotations_invalid.json", coco)
    # 3) unknown condition
    meta[1]["condition"] = "fog"
    # 4) duplicate inspection_id
    dup = dict(meta[3])
    meta.append(dup)
    write_csv(sdir / "metadata.csv", META_COLS, meta)
    (sdir / "reinspection_pairs.csv").unlink(missing_ok=True)
    return res


# ----------------------------------------------------------------------------- manifest
def split_counts(out_root: Path) -> dict:
    out = {}
    for name in ("train", "dev", "eval", "dry_run"):
        mpath = out_root / name / "metadata.csv"
        zpath = out_root / name / "zone_sources.csv"
        if not mpath.exists():
            continue
        rows = [r for r in read_csv(mpath) if r["inspection_round"] == "1"]
        kinds = {r["weld_id"]: r["kind"] for r in read_csv(zpath)}
        c = {"round1": len(rows), "defect": sum(kinds[r["weld_id"]] == "defect" for r in rows),
             "normal": sum(kinds[r["weld_id"]] == "normal" for r in rows)}
        for cond in CONDITIONS:
            c[cond] = sum(r["condition"] == cond for r in rows)
            c[f"{cond}_defect"] = sum(r["condition"] == cond and kinds[r["weld_id"]] == "defect"
                                      for r in rows)
        out[name] = c
    return out


def write_manifest(out_root: Path, cfg: dict) -> None:
    files = {}
    for p in sorted(out_root.rglob("*")):
        rel = p.relative_to(out_root).as_posix()
        if not p.is_file() or rel == "manifest.json" or "peer_challenge" in rel:
            continue
        files[posix(p)] = sha256_file(p)
    write_json(out_root / "manifest.json", {
        "rule_version": cfg["rule_version"],
        "python": platform.python_version(),
        "libraries": {"opencv-python-headless": cv2.__version__, "numpy": np.__version__,
                      "pandas": pandas.__version__, "matplotlib": matplotlib.__version__,
                      "pyyaml": yaml.__version__},
        "seed": cfg["seed"],
        "photo_assignment": cfg.get("_assignment", {}),
        "counts": split_counts(out_root),
        "files": dict(sorted(files.items())),
    })


# ----------------------------------------------------------------------------- entry points
def generate(cfg: dict, splits: list[str], out_root: Path) -> None:
    seed = cfg["seed"]
    test_tiles = load_tiles(REPO_ROOT / cfg["sources"]["eval_dev"])
    assign = photo_assignment(cfg, test_tiles)
    cfg["_assignment"] = assign
    cache: dict = {}
    sp = cfg["splits"]
    for name in splits:
        if name in ("dev", "eval"):
            res = build_eval_like(name, test_tiles, assign[name], seed, cfg, out_root, cache, sp[name])
        elif name == "dry_run":
            res = build_eval_like(name, test_tiles, assign["dev"], seed, cfg, out_root, cache,
                                  sp["dry_run"])
        elif name == "train":
            if not (REPO_ROOT / cfg["sources"]["train"] / "_annotations.coco.json").exists():
                print("[Fail] train: 학습 폴더 원본이 없음 - python -m weld_data.fetch 를 먼저 끝낸다")
                continue
            train_tiles = load_tiles(REPO_ROOT / cfg["sources"]["train"])
            extra = [t for t in test_tiles if t.photo in set(assign["unassigned"])]
            res = build_train(train_tiles, extra, set(assign["dev"]) | set(assign["eval"]), seed,
                              cfg, out_root, cache)
        elif name == "invalid":
            res = build_invalid(test_tiles, assign["dev"], seed, cfg, out_root, cache)
        else:
            raise SystemExit(f"[Fail] unknown split: {name} (peer_challenge is made by weld_eval)")
        print(f"[Pass] generated {name}: zones={res['zones']} defect={res['defect']} normal={res['normal']}")
    write_manifest(out_root, cfg)
    print(f"[Pass] manifest: {posix(out_root / 'manifest.json')}")


def generate_peer_challenge(cfg: dict, seed: int, out_root: Path) -> dict:
    """Re-select eval zones and re-synthesise conditions with another seed (used by weld_eval)."""
    test_tiles = load_tiles(REPO_ROOT / cfg["sources"]["eval_dev"])
    assign = photo_assignment(cfg, test_tiles)  # photo split keeps the base seed
    return build_eval_like("peer_challenge", test_tiles, assign["eval"], seed, cfg, out_root, {},
                           cfg["splits"]["eval"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--splits", nargs="+", default=["train", "dev", "eval", "dry_run", "invalid"])
    ap.add_argument("--output", default="data/weld")
    args = ap.parse_args(argv)
    cfg = load_yaml(args.config)
    generate(cfg, args.splits, (Path.cwd() / args.output).resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
