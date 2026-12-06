# 용접 외관 검사 - 비용 기반 3단계 판정

용접 표면 사진을 256×256 구역으로 잘라 결함 후보를 찾고, 합격 기준을 하나로 두지 않고
**자동 합격 / 불합격 / 재검** 세 갈래로 판정한다. 결함을 합격시키는 비용(100)이 재검 비용(4)보다
훨씬 무거우므로 판단이 서지 않는 구역과 촬영 품질이 나쁜 구역은 합격시키지 않고 사람에게 보낸다.
AI 최종 판정과 어노테이션이 어긋난 사례는 모아서 판정 설정 파일을 개정하고 다시 판정한다.

- 개인 진행이다. 모듈별 담당자, 검사자 육안 판정(`inspector_labels.csv`), 검사자 의견은 생략했다.
- 결과와 판단 근거는 `docs/REPORT.md`, 데이터 출처와 가공은 `data/DATA_CARD.md` 에 있다.

```text
data/raw (원본)  ->  weld_data.generate  ->  data/weld/<split>  (256x256 구역, 조건 합성)
                                                   |
weld_inspection   촬영 품질 확인 -> 후보 검출 -> 1차 판정 (자동 합격 / 불합격 / 재검)
weld_review       재검 큐를 검토 결과로 확정 (검토 입력이 없으면 검토 대기)
weld_eval         재현율 / 정밀도 / 오검출률, 비용, 게이트 5개, 변형 실행
weld_reconcile    AI 최종 판정과 어노테이션 불일치 수집 -> 기준 개정 -> 재판정
```

## 환경

Python 3.11 이상(작성 환경은 3.13.14, Windows 11, CPU). 라이브러리 버전은 `requirements.txt` 에 고정했고
`data/weld/manifest.json` 에도 기록된다.

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\pip install opencv-python-headless==4.14.0.94 numpy==2.5.5 pandas==3.1.2 matplotlib==3.11.2 pyyaml==6.0.4
```

```powershell
.venv\Scripts\pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
```

마지막 줄은 보너스 5(검출 모델)에만 필요하다. 아래 명령은 모두 저장소 최상위에서 `.venv` 의 python 으로 실행한다.

## 실행 순서

```powershell
python -m weld_data.fetch    --config configs/weld_data.yaml
python -m weld_data.generate --config configs/weld_data.yaml --splits train dev eval dry_run invalid --output data/weld
python -m weld_data.validate --config configs/weld_data.yaml --log v.log
python -m weld_data.validate --config configs/weld_data.yaml --input data/weld/invalid_cases

python -m weld_inspection --config configs/dev.yaml --input data/weld/dev --output outputs/dev
python -m weld_review     --config configs/dev.yaml --output outputs/dev
python -m weld_eval       --config configs/dev.yaml --output outputs/dev

python -m weld_inspection --config configs/eval.yaml --input data/weld/eval --output outputs/eval
python -m weld_review     --config configs/eval.yaml --output outputs/eval
python -m weld_eval       --config configs/eval.yaml --output outputs/eval

python -m weld_inspection --config configs/dry_run.yaml --input data/weld/dry_run --output outputs/dry_run
python -m weld_review     --config configs/dry_run.yaml --output outputs/dry_run
python -m weld_eval       --config configs/dry_run.yaml --output outputs/dry_run

python -m weld_eval --config configs/eval.yaml --output outputs/challenge_seed --challenge seed:20260901
python -m weld_eval --config configs/eval.yaml --output outputs/challenge_cost --challenge cost:miss=120,reject=20,review=6

python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile
```

- `fetch` 는 시험 폴더와 `train/train_fold_1` 만 `data/raw/` 에 받는다. 파일마다 SHA-256 을 확인하고, 실패한 파일은
  목록을 다시 받아(내려받기 주소가 5분쯤 뒤 만료됨) 재시도하며 끊긴 파일은 HTTP Range 로 이어 받는다.
- `validate` 는 8개 항목을 `[Pass]` / `[Fail]` 줄로 출력하고 모두 통과하면 종료 코드 0 이다. `--log v.log` 로
  같은 출력과 종료 코드를 `v.log` 에 저장한다. `invalid_cases` 를 주면 `[Fail]` 4줄과 종료 코드 1 이 나온다.
- 검사 명령은 1차 이미지와 `metadata.csv`, 설정 파일만 읽는다(`run_args_inspection.json` 의 `inputs`).
- 검토 결과를 직접 주려면 `python -m weld_review ... --outcomes 파일.csv`, 검토 입력 없이 실행하려면
  `--no-outcomes`(재검 구역은 `검토 대기`로 남음).
- eval 은 최종 평가에만 쓴다. `outputs/eval/` 은 처음 평가한 결과이며 다시 덮어쓰지 않는다.

보너스:

```powershell
python -m weld_inspection --config configs/dev.yaml --records data/prior/inspection_records.jsonl --output outputs/prior_records
python -m weld_inspection.train --config configs/train.yaml
python -m weld_inspection --config configs/dev_model.yaml --input data/weld/dev --output outputs/model_dev
python -m weld_review     --config configs/dev_model.yaml --output outputs/model_dev
python -m weld_eval       --config configs/dev_model.yaml --output outputs/model_dev
```

`eval_model.yaml` 도 같은 세 명령이다(`outputs/model_eval`). 탐색과 그림은 아래 스크립트가 만든다(Git Bash 기준,
PowerShell 에서는 `$env:PYTHONPATH="."` 를 먼저 설정).

```text
PYTHONPATH=. python tools/explore_dev.py        # dev 품질 지표와 탐지 성공률 표
PYTHONPATH=. python tools/tune_thresholds.py    # dev 에서 임계값 고르기
PYTHONPATH=. python tools/report_assets.py --model   # docs/figures, outputs/analysis
```

## 판정 규칙 (`weld_inspection/decide.py`, 값은 `configs/thresholds.yaml`)

| 조건 | 1차 판정 |
| --- | --- |
| 촬영 품질 플래그(`low_light`, `glare`)가 있음 | 재검 (신뢰도와 관계없음) |
| 품질 정상, 최대 신뢰도 ≥ `fail_threshold` | 불합격 |
| 품질 정상, `pass_threshold` ≤ 최대 신뢰도 < `fail_threshold` | 재검 (낮은 신뢰도) |
| 품질 정상, 최대 신뢰도 < `pass_threshold` | 자동 합격 |

## 폴더

| 위치 | 내용 |
| --- | --- |
| `weld_data/` | `fetch`, `generate`, `validate` |
| `weld_inspection/`, `weld_review/`, `weld_eval/`, `weld_reconcile/` | 단계별 명령 |
| `weld_common/` | 공용 입출력(이미지, CSV, JSON), 실행 기록 |
| `configs/` | 데이터(`weld_data.yaml`), 분할별 실행(`dev`, `eval`, `dry_run`), 판정 설정(`thresholds.yaml` 원본, `thresholds_v2.yaml` 개정본), 불일치(`reconcile.yaml`), 보너스 5(`train.yaml`, `thresholds_model.yaml`, `dev_model.yaml`, `eval_model.yaml`) |
| `data/weld/` | 생성한 구역 데이터(커밋 포함). `data/raw/` 는 제외 |
| `data/DATA_CARD.md`, `docs/REPORT.md`, `docs/figures/` | 데이터 카드, 결과 보고서, 그림 |
| `outputs/` | 명령별 산출물과 `run_args_*.json`, `eval_run.json`. `outputs/logs/` 는 명령의 원문 출력 |
| `outputs/history/eval_first_1d6542d/` | 판정 규칙을 고치기 전의 첫 eval 결과(기록용, `docs/REPORT.md` 8절) |
| `models/` | 미세조정한 모델 파일과 `run_args_train.json` |
| `notebooks/weld_results.ipynb` | 결과를 표와 그림으로 살펴보는 노트북 |
| `tools/` | dev 탐색, 임계값 탐색, 보고서용 표와 그림 |
| `v.log` | `weld_data.validate` 출력과 종료 코드 |

## 데이터 출처

Mendeley Data, "Annotated Image Dataset for Shielded Metal Arc Welding (SMAW) Surface Defect Detection",
DOI 10.17632/f7j76vz53p.1, CC BY 4.0. 가공 내용과 한계는 `data/DATA_CARD.md`.
