# 용접 외관 검사 - 비용 기반 3단계 판정

용접 표면 사진을 256×256 구역으로 잘라 결함 후보를 찾고, 합격 기준을 하나로 두지 않고
**자동 합격 / 불합격 / 재검** 세 갈래로 판정한다. 결함을 합격시키는 비용(100)이 재검 비용(4)보다
훨씬 무거우므로 판단이 서지 않는 구역과 촬영 품질이 나쁜 구역은 합격시키지 않고 사람에게 보낸다.
사람의 재검 결과와 AI 판정이 어긋난 사례는 모아서 판정 설정 파일(`configs/thresholds.yaml`)을 개정한다.

```text
data/raw (원본)  ->  weld_data.generate  ->  data/weld/<split>  (256x256 구역, 조건 합성)
                                                   |
weld_inspection   촬영 품질 확인 -> 후보 검출 -> 1차 판정 (자동 합격 / 불합격 / 재검)
weld_review       재검 큐를 검토 결과로 확정 (검토 입력이 없으면 검토 대기)
weld_eval         재현율 / 정밀도 / 오검출률, 비용, 게이트 5개, 변형 실행
weld_reconcile    AI / 검사자 / 어노테이션 불일치 수집 -> 기준 개정 -> 재판정
```

## 실행

```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cpu

python -m weld_data.fetch    --config configs/weld_data.yaml
python -m weld_data.generate --config configs/weld_data.yaml --splits train dev eval dry_run invalid --output data/weld
python -m weld_data.validate --config configs/weld_data.yaml
python -m weld_data.validate --config configs/weld_data.yaml --input data/weld/invalid_cases   # [Fail] 4줄

python -m weld_inspection.train --config configs/train.yaml      # 검출 모델 미세조정 (CPU 약 14분)
python -m weld_inspection --config configs/dev.yaml --input data/weld/dev --output outputs/dev
python -m weld_review     --config configs/dev.yaml --output outputs/dev
python -m weld_eval       --config configs/dev.yaml --output outputs/dev
# eval, dry_run 도 같은 세 명령 (dev 자리에 분할 이름)

python -m weld_eval --config configs/eval.yaml --output outputs/challenge_seed --challenge seed:20260901
python -m weld_eval --config configs/eval.yaml --output outputs/challenge_cost --challenge cost:miss=120,reject=20,review=6
python -m weld_inspection --config configs/dev.yaml --records data/prior/inspection_records.jsonl --output outputs/prior_records
```

불일치와 개정:

```powershell
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --make-sample
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --label --inspector 이름
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile
# thresholds.yaml 개정 -> dev, eval 재실행 ->
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --record-revision --version v2 --target-type threshold --change "..." --reason "..." --inspector-feedback "..." --feedback-applied 반영
python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile --rejudge
```

## 판정 규칙 (`weld_inspection/decide.py`)

| 조건 | 1차 판정 |
| --- | --- |
| 최대 신뢰도 ≥ `fail_threshold` | 불합격 |
| 촬영 품질 플래그(`low_light`, `glare`)가 있음 | 재검 (저조도 / 강한 반사) |
| `pass_threshold` ≤ 최대 신뢰도 < `fail_threshold` | 재검 (낮은 신뢰도) |
| 최대 신뢰도 < `pass_threshold` 이고 품질 정상 | 자동 합격 |

임계값은 `tools/tune_thresholds.py` 로 dev 에서만 정한다. eval 은 최종 평가에만 쓴다.

## 폴더

| 위치 | 내용 |
| --- | --- |
| `configs/` | 데이터, 분할별 실행, 판정 설정(`thresholds.yaml`), 불일치 설정 |
| `weld_data/` | `fetch`, `generate`, `validate` |
| `weld_inspection/`, `weld_review/`, `weld_eval/`, `weld_reconcile/` | 단계별 명령 |
| `tools/` | dev 탐색과 임계값 탐색 스크립트 |
| `models/` | 미세조정한 모델 파일과 `run_args_train.json` |
| `data/weld/` | 생성한 구역 데이터 (커밋 포함), `data/raw/` 는 제외 |
| `data/DATA_CARD.md`, `docs/REPORT.md` | 데이터 카드, 결과 보고서 |

## 현재 상태와 남은 일

- 판정 설정은 v4 이고 탐지 방법은 미세조정한 검출 모델(`fasterrcnn_mobilenet`, `models/weld_frcnn.pt`)이다.
  dev, eval 모두 게이트 5개를 통과한다(eval 총비용 119, 결함 최종 합격 0). `docs/REPORT.md` 9절.
- 규칙 기반 탐지기(`rule_saliency`)의 설정은 `configs/thresholds_rule.yaml` 에 보존했다.
- 모델이 후보를 내지 못한 결함은 자동 합격된다(dev 1건, seed 변형 3건). 놓침 0 이 보장되지 않는다.
- 검사자 판정(`outputs/reconcile/inspector_labels.csv`)은 사람이 아니라 AI 보조 판정으로 채워져 있다.

데이터: Mendeley Data, DOI 10.17632/f7j76vz53p.1, CC BY 4.0 (`data/DATA_CARD.md`).
