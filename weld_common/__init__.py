"""Shared helpers: config loading, hashing, CSV/JSON IO, run-args records."""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent

# piped output (logs, CI) is always UTF-8; an interactive console keeps its own encoding
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure") and not _s.isatty():
        _s.reconfigure(encoding="utf-8", errors="replace")

CONDITIONS = ("standard", "low_light", "glare")
CATEGORIES = ("spatter", "slag_inclusion", "undercut")

PASS, FAIL, REVIEW, PENDING = "합격", "불합격", "재검", "검토 대기"
AUTO_PASS = "자동 합격"


def load_yaml(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def posix(path) -> str:
    """Repo-relative forward-slash path (falls back to the path as given)."""
    p = Path(path)
    try:
        return p.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def read_csv(path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, columns, rows) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columns)
        for r in rows:
            vals = [r.get(c, "") if isinstance(r, dict) else r[i] for i, c in enumerate(columns)]
            for v in vals:
                if isinstance(v, str) and ("," in v or "\n" in v):
                    raise ValueError(f"CSV value contains comma/newline: {v!r}")
            w.writerow(vals)


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read_jsonl(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path, rows) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else "uncommitted"
    except Exception:
        return "uncommitted"


class RunLog:
    """Collects the files a command reads and writes for run_args_*.json."""

    def __init__(self, module: str, config_path):
        self.command = "python -m " + module + " " + " ".join(sys.argv[1:])
        self.config = posix(config_path)
        self.inputs: list[str] = []
        self.outputs: list[str] = []

    def read(self, path):
        p = posix(path)
        if p not in self.inputs:
            self.inputs.append(p)
        return path

    def wrote(self, path):
        p = posix(path)
        if p not in self.outputs:
            self.outputs.append(p)
        return path

    def save(self, path, **extra) -> None:
        self.wrote(path)
        body = {"command": self.command.strip(), "config": self.config,
                "inputs": self.inputs, "outputs": self.outputs}
        body.update(extra)
        write_json(path, body)
