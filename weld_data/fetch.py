"""Download only the test folder and the configured train fold(s) into data/raw/.

python -m weld_data.fetch --config configs/weld_data.yaml
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from weld_common import REPO_ROOT, load_yaml, sha256_file

UA = {"User-Agent": "weld-data-fetch/1.0", "Accept": "application/json"}


def _get(url: str, tries: int = 8) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read()
        except Exception as e:  # 502s are frequent on this API
            last = e
            time.sleep(min(2 ** i, 20))
    raise RuntimeError(f"download failed: {url}: {last}")


def _folder_paths(folders: list[dict]) -> dict[str, str]:
    by = {f["id"]: f for f in folders}
    out = {}
    for fid in by:
        parts, cur = [], fid
        while cur in by:
            parts.append(by[cur]["name"])
            cur = by[cur].get("parent_id")
        out[fid] = "/".join(reversed(parts))
    return out


def plan(cfg: dict) -> list[dict]:
    ds, fc = cfg["dataset"], cfg["fetch"]
    base = f"{ds['api_base']}/datasets/{ds['id']}"
    meta = json.loads(_get(base))
    paths = _folder_paths(json.loads(_get(base + "/folders/" + str(ds["version"]))))
    wanted = list(fc["folders"])
    per_folder: dict[str, list[dict]] = {}
    for f in meta["files"]:
        folder = paths.get(f.get("folder_id"), "")
        if any(folder == w or folder.startswith(w + "/") for w in wanted):
            per_folder.setdefault(folder, []).append(f)
    items = []
    limit = int(fc.get("max_files_per_folder") or 0)
    for folder in sorted(per_folder):
        files = sorted(per_folder[folder], key=lambda f: f["filename"])
        if limit:
            files = files[:limit]  # same view as the public listing (name order)
        for f in files:
            items.append({"rel": f"{folder}/{f['filename']}",
                          "url": f["content_details"]["download_url"],
                          "sha256": f["content_details"].get("sha256_hash"),
                          "size": f["size"]})
    return items


def _get_range(url: str, tmp: Path, size: int) -> None:
    """Download into tmp, resuming a partial file with an HTTP Range request when possible."""
    have = tmp.stat().st_size if tmp.exists() else 0
    if size and have >= size:
        have = 0
    headers = dict(UA, Accept="*/*")
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=90) as r:
        resumed = have and r.status == 206      # 200 = the server ignored Range: start over
        with open(tmp, "ab" if resumed else "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)


def _download(item: dict, raw: Path) -> str:
    """Returns kept / downloaded / failed. The server sometimes answers 200 with a
    JSON error body instead of the file, so every file is checked against its SHA-256."""
    dest = raw / item["rel"]
    if dest.exists() and (not item["sha256"] or sha256_file(dest) == item["sha256"]):
        return "kept"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(4):
        time.sleep(attempt * 2)
        try:
            _get_range(item["url"], tmp, item["size"])
        except Exception:
            continue  # a cut connection keeps the .part file for the Range resume
        if not item["sha256"] or sha256_file(tmp) == item["sha256"]:
            tmp.replace(dest)
            return "downloaded"
        tmp.unlink()  # wrong content (error body): never resume from it
    return "failed"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args(argv)
    cfg = load_yaml(args.config)
    raw = REPO_ROOT / cfg["fetch"]["raw_dir"]
    items = plan(cfg)
    total = sum(i["size"] for i in items)
    print(f"fetch: {len(items)} files, {total / 1e6:.1f} MB -> {raw}")
    counts = {"kept": 0, "downloaded": 0}
    todo = items
    for rnd in range(1, 9):  # failed files are retried in later, slower rounds
        workers = max(1, int(cfg["fetch"].get("workers", 4)) // rnd)
        if rnd > 1:  # download URLs expire after about five minutes: list the files again
            fresh = {i["rel"]: i["url"] for i in plan(cfg)}
            for i in todo:
                i["url"] = fresh.get(i["rel"], i["url"])
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(lambda i: _download(i, raw), todo))
        for res in results:
            if res != "failed":
                counts[res] += 1
        todo = [i for i, res in zip(todo, results) if res == "failed"]
        print(f"  round {rnd}: remaining {len(todo)}")
        if not todo:
            break
        time.sleep(10 * rnd)
    if todo:
        for i in todo:
            print(f"[Fail] not downloaded: {i['rel']}")
        return 1
    print(f"[Pass] fetch done: downloaded={counts['downloaded']} kept={counts['kept']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
