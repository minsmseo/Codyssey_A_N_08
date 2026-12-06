"""Validate generated weld data (8 checks of weld_spec.md section 2).

python -m weld_data.validate --config configs/weld_data.yaml [--input data/weld/invalid_cases]
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from weld_common import CONDITIONS, REPO_ROOT, load_yaml, read_csv, read_gray, read_json
from weld_data.generate import load_tiles, split_name

SPLITS = ("train", "dev", "eval", "dry_run")


class Report:
    def __init__(self):
        self.failed = 0
        self.lines: list[str] = []

    def line(self, ok: bool, msg: str):
        if not ok:
            self.failed += 1
        self.lines.append(f"[{'Pass' if ok else 'Fail'}] {msg}")
        print(self.lines[-1])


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
    for name in SPLITS:
        if (root / name / "metadata.csv").exists():
            out[name] = _load_split(root / name, root / "labels", name)
    return out


def validate(root: Path, cfg: dict, log_path: Path | None = None) -> int:
    rep = Report()
    code = _validate(root, cfg, rep)
    tail = f"validate: {'PASS' if not code else 'FAIL'} ({rep.failed} failed) exit_code={code}"
    print(tail)
    if log_path:
        log_path.write_text("\n".join(rep.lines + [tail]) + "\n", encoding="utf-8", newline="\n")
    return code


def _validate(root: Path, cfg: dict, rep: Report) -> int:
    splits = discover(root)
    if not splits:
        rep.line(False, f"metadata.csv 없음: {root}")
        return 1
    size = cfg["zones"]["size"]

    # 1. images readable
    bad = []
    for name, s in splits.items():
        for r in s["meta"]:
            try:
                im = read_gray(REPO_ROOT / r["image_path"])
                if im.shape != (size, size) or im.dtype != "uint8":
                    bad.append(f"{r['image_path']} {im.shape}")
            except Exception:
                bad.append(f"{r['image_path']} (누락 이미지)")
    n_img = sum(len(s["meta"]) for s in splits.values())
    rep.line(not bad, f"이미지 읽힘: {n_img}장 모두 읽힘" if not bad else
             f"이미지 읽힘: {n_img}장 중 {len(bad)}장 읽지 못함 - " + "; ".join(bad[:3]))

    # 2. boxes inside the zone
    bad = []
    for name, s in splits.items():
        dims = {i["id"]: (i["width"], i["height"], i["file_name"]) for i in s["coco"]["images"]}
        for a in s["coco"]["annotations"]:
            x, y, w, h = a["bbox"]
            W, H, fn = dims[a["image_id"]]
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > W or y + h > H:
                bad.append(f"{fn} bbox={a['bbox']}")
    n_box = sum(len(s["coco"]["annotations"]) for s in splits.values())
    rep.line(not bad, f"바운딩 박스 범위: {n_box}개 모두 구역 범위 안" if not bad else
             f"바운딩 박스 범위: 범위 밖 바운딩 박스 {len(bad)}개 - " + "; ".join(bad[:3]))

    # 3. variant copies of the same tile merged (one file per tile hash)
    files_by_hash: dict[str, set] = {}
    for s in splits.values():
        for z in s["zones"]:
            files_by_hash.setdefault(z["tile_hash"], set()).add(z["tile_file"])
            if split_name(z["tile_file"])[1] != z["tile_hash"]:
                files_by_hash[z["tile_hash"]].add("해시 불일치 " + z["tile_file"])
    dup = {h: f for h, f in files_by_hash.items() if len(f) > 1}
    rep.line(not dup, f"변형 복제본 합침: 합친 뒤 조각 {len(files_by_hash)}개" if not dup else
             f"변형 복제본 합침: 합쳐지지 않은 조각 {len(dup)}개")

    # 4. no shared source photo between train / dev / eval
    photos = {n: {r["source_photo"] for r in s["meta"]} for n, s in splits.items()}
    pairs = [("train", "dev"), ("train", "eval"), ("dev", "eval")]
    overlap = sum(len(photos[a] & photos[b]) for a, b in pairs if a in photos and b in photos)
    stray = len(photos["dry_run"] - photos["dev"]) if "dry_run" in photos and "dev" in photos else 0
    rep.line(overlap == 0 and stray == 0, f"촬영본 겹침: 분할 사이 겹치는 촬영본 {overlap}개"
             + (f" (dev 밖 dry_run 촬영본 {stray}개)" if stray else ""))

    # 5. normal zones never overlap a defect box (checked against the raw annotations when present)
    raw_boxes = {}
    for key in ("eval_dev", "train"):
        src = REPO_ROOT / cfg["sources"][key]
        if (src / "_annotations.coco.json").exists():
            for t in load_tiles(src):
                raw_boxes.setdefault(t.name, t.boxes)
    bad = []
    for name, s in splits.items():
        ann_imgs = {a["image_id"] for a in s["coco"]["annotations"]}
        labelled = {i.get("weld_id") for i in s["coco"]["images"] if i["id"] in ann_imgs}
        for z in s["zones"]:
            if z["kind"] != "normal":
                continue
            if z["weld_id"] in labelled:
                bad.append(z["weld_id"])
                continue
            x0, y0 = int(z["x0"]), int(z["y0"])
            for _, bx, by, bw, bh in raw_boxes.get(z["tile_file"], []):
                if bx < x0 + size and bx + bw > x0 and by < y0 + size and by + bh > y0:
                    bad.append(z["weld_id"])
                    break
    rep.line(not bad, f"정상 구역 겹침: 결함 바운딩 박스와 겹치는 정상 구역 {len(bad)}개")

    # 6. condition values
    bad = [r["condition"] for s in splits.values() for r in s["meta"]
           if r["condition"] not in CONDITIONS]
    rep.line(not bad, f"조건 값: 세 가지 이외의 값 {len(bad)}개"
             + (f" - 알 수 없는 조건 {sorted(set(bad))}" if bad else ""))

    # 7. inspection_id unique
    c = Counter(r["inspection_id"] for s in splits.values() for r in s["meta"])
    dups = sorted(k for k, v in c.items() if v > 1)
    rep.line(not dups, f"inspection_id 고유성: 중복 {len(dups)}개"
             + (f" - 중복 inspection_id {dups[:3]}" if dups else ""))

    # 8. quantities per split (train and other folders are printed without an expected count)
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
        e = expect.get(name) if name in ("dev", "eval", "dry_run") else None
        good = True
        if e is not None:
            good = nd == e["defect"] and len(rows) - nd == e["normal"]
            if "per_condition" in e:
                pc = e["per_condition"]
                good = good and all(per[c] == (pc["defect"] + pc["normal"], pc["defect"])
                                    for c in CONDITIONS)
        rep.line(good, " ".join(parts))
    return 1 if rep.failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--input", default=None)
    ap.add_argument("--log", default=None, help="출력을 저장할 파일 (예: v.log)")
    args = ap.parse_args(argv)
    cfg = load_yaml(args.config)
    root = (Path.cwd() / (args.input or cfg.get("output", "data/weld"))).resolve()
    return validate(root, cfg, Path(args.log) if args.log else None)


if __name__ == "__main__":
    raise SystemExit(main())
