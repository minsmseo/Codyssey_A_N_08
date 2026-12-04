"""Validate generated weld data (8 checks of weld_spec.md section 2).

python -m weld_data.validate --config configs/weld_data.yaml [--input data/weld/invalid_cases]
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from PIL import Image

from weld_common import CONDITIONS, REPO_ROOT, load_yaml, read_csv, read_json
from weld_data.generate import load_tiles, split_name

SPLITS = ("train", "dev", "eval", "dry_run")


class Report:
    def __init__(self):
        self.failed = 0

    def ok(self, msg):
        print(f"[Pass] {msg}")

    def fail(self, msg):
        self.failed += 1
        print(f"[Fail] {msg}")

    def check(self, cond, name, detail_ok="", detail_fail=""):
        (self.ok if cond else self.fail)(f"{name}{': ' if (detail_ok if cond else detail_fail) else ''}"
                                          f"{detail_ok if cond else detail_fail}")


def _load_split(sdir: Path, labels_dir: Path, label_name: str) -> dict:
    meta = read_csv(sdir / "metadata.csv")
    ann_path = labels_dir / f"annotations_{label_name}.json"
    coco = read_json(ann_path) if ann_path.exists() else {"images": [], "annotations": []}
    zs = sdir / "zone_sources.csv"
    return {"dir": sdir, "meta": meta, "coco": coco, "zones": read_csv(zs) if zs.exists() else []}


def discover(root: Path) -> dict[str, dict]:
    if (root / "metadata.csv").exists():  # a single folder such as invalid_cases
        names = sorted(p.name for p in root.glob("annotations_*.json"))
        label = names[0][len("annotations_"):-len(".json")] if names else root.name
        return {root.name: _load_split(root, root, label)}
    out = {}
    for name in SPLITS + ("peer_challenge",):
        if (root / name / "metadata.csv").exists():
            out[name] = _load_split(root / name, root / "labels", name)
    return out


def validate(root: Path, cfg: dict) -> int:
    rep = Report()
    splits = discover(root)
    if not splits:
        rep.fail(f"no metadata.csv under {root}")
        return 1
    size = cfg["zones"]["size"]

    # 1. images readable
    bad = []
    for name, s in splits.items():
        for r in s["meta"]:
            try:
                with Image.open(REPO_ROOT / r["image_path"]) as im:
                    im.load()
                    if im.size != (size, size) or im.mode != "L":
                        bad.append(f"{r['image_path']} ({im.size} {im.mode})")
            except Exception:
                bad.append(f"{r['image_path']} (누락 이미지)")
    rep.check(not bad, "1 이미지 읽힘", f"{sum(len(s['meta']) for s in splits.values())}장",
              f"{len(bad)}건 " + "; ".join(bad[:3]))

    # 2. boxes inside the zone
    bad = []
    for name, s in splits.items():
        dims = {i["id"]: (i["width"], i["height"], i["file_name"]) for i in s["coco"]["images"]}
        for a in s["coco"]["annotations"]:
            x, y, w, h = a["bbox"]
            W, H, fn = dims[a["image_id"]]
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > W or y + h > H:
                bad.append(f"{fn} bbox={a['bbox']}")
    rep.check(not bad, "2 결함 바운딩 박스 구역 범위",
              f"{sum(len(s['coco']['annotations']) for s in splits.values())}개",
              f"범위 밖 바운딩 박스 {len(bad)}건 " + "; ".join(bad[:3]))

    # 3. variant copies of the same tile merged (one file per tile hash)
    files_by_hash: dict[str, set] = {}
    for s in splits.values():
        for z in s["zones"]:
            files_by_hash.setdefault(z["tile_hash"], set()).add(z["tile_file"])
    dup = {h: f for h, f in files_by_hash.items() if len(f) > 1}
    wrong = [f for fs in files_by_hash.values() for f in fs
             if split_name(f)[1] not in files_by_hash]
    rep.check(not dup and not wrong, "3 같은 조각의 변형 복제본 합침",
              f"조각 {len(files_by_hash)}개 모두 파일 1개", f"합쳐지지 않은 조각 {len(dup)}개")

    # 4. no shared source photo between train / dev / eval
    photos = {n: {r["source_photo"] for r in s["meta"]} for n, s in splits.items()}
    pairs = [("train", "dev"), ("train", "eval"), ("dev", "eval")]
    overlap = {f"{a}-{b}": len(photos[a] & photos[b]) for a, b in pairs
               if a in photos and b in photos}
    extra_ok = True
    if "dry_run" in photos and "dev" in photos:
        extra_ok = photos["dry_run"] <= photos["dev"]
    rep.check(not any(overlap.values()) and extra_ok, "4 train dev eval 촬영본 겹침 0",
              " ".join(f"{k}=0" for k in overlap) or "해당 분할 없음",
              " ".join(f"{k}={v}" for k, v in overlap.items()) + ("" if extra_ok else " dry_run⊄dev"))

    # 5. normal zones never overlap a defect box
    raw_boxes = {}
    for key in ("eval_dev", "train"):
        src = REPO_ROOT / cfg["sources"][key]
        if (src / "_annotations.coco.json").exists():
            for t in load_tiles(src):
                raw_boxes.setdefault(t.name, t.boxes)
    bad, checked_raw = [], 0
    for name, s in splits.items():
        labelled = {i["weld_id"] for i in s["coco"]["images"]
                    if any(a["image_id"] == i["id"] for a in s["coco"]["annotations"])} \
            if s["coco"]["images"] and "weld_id" in s["coco"]["images"][0] else set()
        for z in s["zones"]:
            if z["kind"] != "normal":
                continue
            if z["weld_id"] in labelled:
                bad.append(z["weld_id"])
                continue
            boxes = raw_boxes.get(z["tile_file"])
            if boxes is None:
                continue
            checked_raw += 1
            x0, y0 = int(z["x0"]), int(z["y0"])
            for _, bx, by, bw, bh in boxes:
                if bx < x0 + size and bx + bw > x0 and by < y0 + size and by + bh > y0:
                    bad.append(z["weld_id"])
                    break
    rep.check(not bad, "5 정상 구역과 결함 바운딩 박스 겹침 0",
              f"원본 어노테이션 대조 {checked_raw}구역", f"{len(bad)}건 {bad[:3]}")

    # 6. condition values
    bad = sorted({r["condition"] for s in splits.values() for r in s["meta"]} - set(CONDITIONS))
    rep.check(not bad, "6 조건 값", "standard low_light glare", f"알 수 없는 조건 {bad}")

    # 7. inspection_id unique
    c = Counter(r["inspection_id"] for s in splits.values() for r in s["meta"])
    dups = sorted(k for k, v in c.items() if v > 1)
    rep.check(not dups, "7 inspection_id 고유성", f"{len(c)}개", f"중복 inspection_id {dups[:3]}")

    # 8. quantities per split
    expect = cfg["splits"]
    for name, s in splits.items():
        rows = [r for r in s["meta"] if str(r["inspection_round"]) == "1"]
        if s["zones"]:
            defect_ids = {z["weld_id"] for z in s["zones"] if z["kind"] == "defect"}
        else:
            ann_imgs = {a["image_id"] for a in s["coco"]["annotations"]}
            defect_ids = {i.get("weld_id") for i in s["coco"]["images"] if i["id"] in ann_imgs}
        nd = sum(r["weld_id"] in defect_ids for r in rows)
        parts = [f"split={name}", f"round1={len(rows)}", f"defect={nd}", f"normal={len(rows) - nd}"]
        per = {}
        for cond in CONDITIONS:
            n = sum(r["condition"] == cond for r in rows)
            d = sum(r["condition"] == cond and r["weld_id"] in defect_ids for r in rows)
            per[cond] = (n, d)
            parts += [f"{cond}={n}", f"{cond}_defect={d}"]
        line = "8 분할별 수량 " + " ".join(parts)
        e = expect.get(name) if name in ("dev", "eval", "dry_run") else None
        if e is None:
            print(f"[Info] {line}")
            continue
        good = nd == e["defect"] and len(rows) - nd == e["normal"]
        if "per_condition" in e:
            pc = e["per_condition"]
            good = good and all(per[c] == (pc["defect"] + pc["normal"], pc["defect"])
                                for c in CONDITIONS)
        rep.check(good, line)

    print(f"validate: {'PASS' if not rep.failed else 'FAIL'} ({rep.failed} failed)")
    return 1 if rep.failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--input", default=None)
    args = ap.parse_args(argv)
    cfg = load_yaml(args.config)
    root = (Path.cwd() / (args.input or cfg.get("output", "data/weld"))).resolve()
    return validate(root, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
