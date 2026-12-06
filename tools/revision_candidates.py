"""개정 후보를 dev 에서 미리 따져 본다 (outputs/analysis/dev_zone_table.csv 사용, dev 만 읽는다).

PYTHONPATH=. python tools/explore_dev.py   # 표를 먼저 만든다
PYTHONPATH=. python tools/revision_candidates.py
"""
import pandas as pd

from weld_common import REPO_ROOT, load_yaml

d = pd.read_csv(REPO_ROOT / "outputs/analysis/dev_zone_table.csv")
cfg = load_yaml(REPO_ROOT / "configs/dev.yaml")
c, cap = cfg["costs"], cfg["gates"]["reinspections"]["max"]


def sim(p, f, mean_below, sat_above):
    flag = (d["mean"] < mean_below) | (d.saturated_fraction > sat_above)
    conf = d.max_confidence
    review = flag | ((conf >= p) & (conf < f))
    fr = ~review & (conf >= f) & ~d.defect
    miss = ~review & (conf < p) & d.defect
    cost = review.sum() * c["reinspection"] + fr.sum() * c["false_reject"] + miss.sum() * c["missed_defect"]
    return int(review.sum()), int(fr.sum()), int(miss.sum()), int(cost)


CANDIDATES = [
    ("v1 (현재)", 0.52, 0.66, 70, 0.04),
    ("fail 0.68", 0.52, 0.68, 70, 0.04),
    ("fail 0.69 (v2)", 0.52, 0.69, 70, 0.04),
    ("fail 0.70", 0.52, 0.70, 70, 0.04),
    ("fail 0.87 (오불합격 4건 모두 재검)", 0.52, 0.87, 70, 0.04),
    ("low_light 기준 86", 0.52, 0.66, 86, 0.04),
    ("low_light 기준 105", 0.52, 0.66, 105, 0.04),
    ("fail 0.69 + low_light 기준 68 (품질 기준을 낮춤)", 0.52, 0.69, 68, 0.04),
]
print(f"dev 재검 상한 {cap}")
print(f"{'후보':<40} 재검  정상불합격  결함합격  총비용  상한")
for name, *args in CANDIDATES:
    r, fr, miss, cost = sim(*args)
    print(f"{name:<40} {r:>4} {fr:>8} {miss:>8} {cost:>7}  {'통과' if r <= cap else '초과'}")
