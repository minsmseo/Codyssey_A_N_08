# 용접 외관 검사 결과 보고서

개인 진행. 모든 수치는 이 저장소의 명령을 CPU 환경(Windows 11, Python 3.13.14)에서 실행한 출력이며
명령의 원문 출력은 `outputs/logs/` 에 있다. 표의 값은 `outputs/` 의 JSON, CSV 와 같다.

> **제출 전 확인(제출자가 할 일)**: 4.2, 5(원인 가설), 6.2, 9, 10, 11절의 이유는 초안이다. 과제 제약
> (임계값을 그 값으로 정한 이유, 촬영 품질 판정식의 근거, 불일치 유형 체계, 사례별 신뢰 출처, AI 제안 가운데
> 기각하거나 고친 것은 본인 말로 적는다)에 따라 제출자가 근거 이미지와 표를 직접 보고 자기 말로 고쳐 쓴 뒤
> 이 안내 문단을 지운다.

## 0. 요약

| 항목 | dev | eval (최초 평가) |
| --- | --- | --- |
| 게이트 5개 | 모두 통과 | 모두 통과 |
| 총비용 (3단계 판정) | 224 | 462 |
| 총비용 (고정 임계값 0.5) | 605 | 635 |
| 결함 최종 합격 | 0 | 2 |
| 정상 최종 불합격 | 4 | 6 |
| 재검 | 41 | 43 |

- 탐지는 영상 처리 방법 하나(`rule_saliency`, OpenCV 적분 영상 위의 다중 크기 중심-주변 대비)만 쓴다.
- 판정 설정 `configs/thresholds.yaml`(v1)은 dev 로만 정했고 eval 은 그 값으로 한 번 평가했다.
- eval 에서 결함 2건(eval_w0016, eval_w0031)이 자동 합격됐다. 숨기지 않고 5절에서 분석한다.
- dev 불일치로 개정한 v2 는 dev 재검 상한을 1건 넘겨 채택하지 않았다(10절).

## 1. 데이터 준비 (요구 1)

- 이용 조건은 데이터셋 페이지와 공개 API 에서 CC BY 4.0 임을 확인했다. 6개 항목은 `data/DATA_CARD.md`.
- `python -m weld_data.fetch --config configs/weld_data.yaml` 는 `test/` 와 `train/train_fold_1/` 만 받는다.

| 고려한 점 | 구현 (`weld_data/fetch.py`) |
| --- | --- |
| 목록이 폴더마다 이름 순 1,000건 | 폴더별로 이름 순 정렬 뒤 `max_files_per_folder: 1000` 까지만 계획 |
| 내려받기 주소가 5분쯤 뒤 만료 | 재시도 회차마다 목록을 다시 받아 주소를 갱신 |
| 병렬 내려받기 | `workers: 2` (서버가 502 와 오류 본문을 자주 돌려줘 낮게 둠), 회차가 늘면 줄임 |
| HTTP Range | 끊긴 `.part` 파일은 `Range: bytes=N-` 로 이어 받고, 200 이 오면 처음부터 다시 받음 |
| 잘못된 응답 | 파일마다 API 의 SHA-256 과 대조. 다르면 버리고 재시도 |

## 2. 분할과 검증 (요구 2)

촬영본 단위 분할 기준은 `data/DATA_CARD.md` 5절. 검증 출력(`v.log`):

```text
$ python -m weld_data.validate --config configs/weld_data.yaml --log v.log
[Pass] 이미지 읽힘: 821장 모두 읽힘
[Pass] 바운딩 박스 범위: 429개 모두 구역 범위 안
[Pass] 변형 복제본 합침: 합친 뒤 조각 220개
[Pass] 촬영본 겹침: 분할 사이 겹치는 촬영본 0개
[Pass] 정상 구역 겹침: 결함 바운딩 박스와 겹치는 정상 구역 0개
[Pass] 조건 값: 세 가지 이외의 값 0개
[Pass] inspection_id 고유성: 중복 0개
[Pass] split=train round1=549 defect=249 normal=300 standard=274 standard_defect=124 low_light=137 low_light_defect=62 glare=138 glare_defect=63
[Pass] split=dev round1=78 defect=36 normal=42 standard=26 standard_defect=12 low_light=26 low_light_defect=12 glare=26 glare_defect=12
[Pass] split=eval round1=78 defect=36 normal=42 standard=26 standard_defect=12 low_light=26 low_light_defect=12 glare=26 glare_defect=12
[Pass] split=dry_run round1=8 defect=4 normal=4 standard=4 standard_defect=2 low_light=2 low_light_defect=1 glare=2 glare_defect=1
validate: PASS (0 failed) exit_code=0
```

잘못된 데이터(`[Fail]` 4줄, 종료 코드 1):

```text
$ python -m weld_data.validate --config configs/weld_data.yaml --input data/weld/invalid_cases
[Fail] 이미지 읽힘: 5장 중 1장 읽지 못함 - data/weld/invalid_cases/images/invalid_0003_r1.png (누락 이미지)
[Fail] 바운딩 박스 범위: 범위 밖 바운딩 박스 1개 - data/weld/invalid_cases/images/invalid_0001_r1.png bbox=[236, 236, 60, 60]
[Pass] 변형 복제본 합침: 합친 뒤 조각 4개
[Pass] 촬영본 겹침: 분할 사이 겹치는 촬영본 0개
[Pass] 정상 구역 겹침: 결함 바운딩 박스와 겹치는 정상 구역 0개
[Fail] 조건 값: 세 가지 이외의 값 1개 - 알 수 없는 조건 ['fog']
[Fail] inspection_id 고유성: 중복 1개 - 중복 inspection_id ['invalid_0004_r1']
[Pass] split=invalid_cases round1=5 defect=2 normal=3 standard=4 standard_defect=1 low_light=0 low_light_defect=0 glare=0 glare_defect=0
validate: FAIL (4 failed) exit_code=1
exit code: 1
```

## 3. 구역 생성 (요구 3)

검사 영역 정의, 판단하기 어려운 구역의 제외 기준, 합성 조건이 흉내 내는 것, 알려진 한계는
`data/DATA_CARD.md` 5, 6절에 적었다. `data/weld/manifest.json` 의 파일별 SHA-256 으로 같은 자리에서 다시
생성한 결과를 비교할 수 있다.

```text
$ python -m weld_data.generate --config configs/weld_data.yaml --splits train dev eval dry_run invalid --output data/weld
[Pass] generated train: zones=549 defect=249 normal=300
[Pass] generated dev: zones=78 defect=36 normal=42
[Pass] generated eval: zones=78 defect=36 normal=42
[Pass] generated dry_run: zones=8 defect=4 normal=4
[Pass] generated invalid: zones=4 defect=2 normal=2
[Pass] manifest: data/weld/manifest.json
```

## 4. 검사 (요구 4)

### 4.1 탐지 방법과 점수

`rule_saliency` 하나만 쓴다(`weld_inspection/detector.py`). 학습하는 모델은 필수 과제에 없다.

1. 값 250 이상인 포화 픽셀은 나머지 픽셀의 중앙값으로 바꾼다(반사 자체가 후보가 되지 않게).
2. 크기 7가지 창(64×64 ~ 160×128)을 8픽셀 간격으로 옮기며, 창 안과 창 둘레 띠(창 짧은 변의 35%)의
   평균과 표준편차를 `cv2.integral` 적분 영상으로 구한다.
3. 창 점수 `s = (|평균_안 − 평균_둘레| + 0.5·|표준편차_안 − 표준편차_둘레| + 0.3·표준편차_안) / 구역 전체 표준편차`.
   구역 전체 표준편차로 나누므로 밝기를 일정 비율로 낮춘 `low_light` 에서도 점수가 거의 같다.
4. 포화 픽셀이 30% 를 넘는 창은 버리고, 겹치는 창은 IoU 0.3 으로 정리해 5개까지 남긴다.

- `confidence = 1 − exp(−(s − 0.6))` (0 미만은 0). 후보를 줄 세우는 0~1 값이며 **결함 확률이 아니다**.
- `anomaly_score` 는 그 구역 후보의 최대 신뢰도(후보가 없으면 0)다.
- `category` 는 창 모양과 밝기로 정한다(길쭉하면 `undercut`, 둘레보다 어둡고 평탄하면 `slag_inclusion`,
  나머지 `spatter`). 유형 판별 정확도는 평가하지 않았다.

검사 명령은 1차 이미지와 `metadata.csv`, 설정 파일만 읽는다. `outputs/dev/run_args_inspection.json` 의 `inputs` 는
`configs/thresholds.yaml`, `configs/dev.yaml`, `data/weld/dev/metadata.csv`, 1차 이미지 78장이고
`annotations_*.json`, `review_outcomes_*.csv` 는 없다. 같은 명령이 `detections.jsonl`, `first_decisions.csv`,
`review_queue.csv` 를 함께 쓴다.

### 4.2 촬영 품질 판정식

구역 이미지의 자체 지표 두 개만 쓴다(라벨과 `metadata.csv` 의 `condition` 열은 읽지 않는다).

| 플래그 | 판정식 | 값 (`configs/thresholds.yaml`) |
| --- | --- | --- |
| `low_light` | 구역 평균 밝기 < `mean_below` | 70 |
| `glare` | 값 250 이상 픽셀 비율 > `saturated_fraction_above` | 0.04 |

기준은 dev 에서 결함이 보이는지(후보 5개 안에 어노테이션과 IoU 0.3 이상인 후보가 있는지)로 봤다
(`outputs/logs/explore_dev.log`).

```text
== 결함 구역: 포화 픽셀 비율 구간별 위치 일치 후보가 있는 비율 ==
              count  sum  mean
(-1.0, 0.01]     19   17  0.89
(0.01, 0.02]      5    5  1.00
(0.02, 0.04]      5    4  0.80
(0.04, 0.1]       6    3  0.50
(0.1, 1.0]        1    1  1.00

== 결함 구역: 평균 밝기 구간별 위치 일치 후보가 있는 비율 (후보 5개 안, IoU 0.3) ==
            count  sum  mean
(0, 70]         1    1  1.00
(70, 80]        2    2  1.00
(80, 90]        3    3  1.00
(90, 100]       3    3  1.00
(100, 120]      5    4  0.80
(120, 256]     22   17  0.77
```

- `glare`: 포화 비율이 0.04 를 넘으면 결함 위치를 찾는 비율이 0.8 이상에서 0.5 안팎으로 떨어진다. 타원이 결함을
  덮거나 결함 옆의 대비를 지우기 때문이다. 그래서 0.04 를 넘는 구역은 자동 판정을 믿지 않고 재검으로 보낸다.
- `low_light`: 이 탐지기는 점수를 구역 표준편차로 나누므로 dev 에서는 어두워져도 위치를 찾는 비율이 떨어지지
  않았다. 다만 정상 구역의 최대 신뢰도 평균이 standard 0.52 에서 low_light 0.62 로 올라가 자동 불합격이 덜 믿을 만하다.
  기준 70 은 dev 에서 가장 어두운 층(q 가 가장 낮은 구역)만 잡는 값이다. 기준을 86, 105 로 올리면 dev 재검이
  46, 53건으로 상한 44 를 넘는다(`outputs/logs/revision_candidates.log`). 상한을 맞추려고 기준을 낮춘 것은
  아니며, 70 보다 낮은 값은 후보에 넣지 않았다(0 은 기준을 끄는 값이라 선택 규칙에서 제외).

dev 에서 합성 조건과 플래그가 얼마나 겹치는지(`outputs/analysis/flag_vs_condition_dev.csv`):

| 합성 조건 (`metadata.csv`) | 플래그 없음 | `glare` | `low_light` |
| --- | --- | --- | --- |
| `standard` | 24 | 2 | 0 |
| `low_light` | 23 | 0 | 3 |
| `glare` | 14 | 12 | 0 |

합성 조건 52구역 가운데 15구역에만 플래그가 붙는다. 플래그는 "합성했는가"가 아니라 "이 이미지에서 자동 판정을
믿기 어려운가"를 본다. standard 2구역은 원 촬영에 이미 밝게 날아간 부분이 있는 구역이다.
`detections.jsonl` 의 `condition` 은 명세대로 플래그에서 만든 값이고, 조건별 지표는 `metadata.csv` 의 합성 조건으로 센다.

## 5. 성능과 실패 분석 (요구 5)

![조건별 성능](figures/condition_metrics.png)

dev (`outputs/dev/eval_metrics.json`):

| 촬영 조건 | 결함 재현율 | 정밀도 | 이미지 단위 오검출률 |
| --- | --- | --- | --- |
| `standard` | 0.833 (10/12) | 0.378 (14/37) | 0.429 (6/14) |
| `low_light` | 0.917 (11/12) | 0.267 (16/60) | 0.714 (10/14) |
| `glare` | 0.333 (4/12) | 0.158 (6/38) | 0.643 (9/14) |
| 전체 | 0.694 (25/36) | 0.267 (36/135) | 0.595 (25/42) |

eval (`outputs/eval/eval_metrics.json`):

| 촬영 조건 | 결함 재현율 | 정밀도 | 이미지 단위 오검출률 |
| --- | --- | --- | --- |
| `standard` | 0.667 (8/12) | 0.293 (12/41) | 0.714 (10/14) |
| `low_light` | 0.833 (10/12) | 0.258 (16/62) | 0.571 (8/14) |
| `glare` | 0.750 (9/12) | 0.279 (12/43) | 0.714 (10/14) |
| 전체 | 0.750 (27/36) | 0.274 (40/146) | 0.667 (28/42) |

- 오검출률이 0.6 안팎으로 높다. 중심-주변 대비는 비드 가장자리나 밝은 띠에도 반응해서 정상 구역 대부분에
  `pass_threshold` 이상 후보가 생긴다. 그래서 이 탐지기 혼자 합격/불합격을 가르지 못하고 재검이 절반을 넘는다.
- 조건마다 결함이 12개라 1건이 재현율 0.083 이다. dev 의 glare 0.333 과 eval 의 glare 0.750 차이는 표본이 작아
  생기는 폭 안에 있을 수 있다.

### 실패 사례

탐지 누락은 "신뢰도 `pass_threshold` 이상이면서 어노테이션과 IoU 0.3 이상인 후보가 하나도 없는 결함 구역"이다.
비용 표의 결함 최종 합격(`missed_defects`)과 다른 값이다(dev 탐지 누락 11건 가운데 결함 최종 합격은 0건,
eval 탐지 누락 9건 가운데 2건). 전체 목록은 `outputs/analysis/failure_cases_<split>.csv`.

탐지 누락 (재현율이 가장 낮은 조건: dev 는 glare, eval 은 standard):

| 구역 / 이미지 | 조건 | 어노테이션 상자 (가로×세로, 비) | 최대 신뢰도, 가장 겹친 후보의 IoU | 최종 | 원인 가설 |
| --- | --- | --- | --- | --- | --- |
| dev_w0008 `data/weld/dev/images/dev_0008_r1.png` | glare | 182×186, 0.98 (구역의 52%) | 0.62, 0.12 | 재검 → 불합격 | 상자가 가장 큰 창(160×128)보다 커서 후보가 결함의 일부만 덮는다 |
| dev_w0018 `data/weld/dev/images/dev_0018_r1.png` | glare | 38×38, 1.00 | 0.57, 0.00 | 재검 → 불합격 | 결함이 가장 작은 창(64×64)보다 작고, 옆의 밝은 띠가 더 높은 점수를 받는다 |
| dev_w0032 `data/weld/dev/images/dev_0032_r1.png` | glare | 75×71, 1.06 | 0.48, 0.39 | 재검 → 불합격 | 합성 타원이 결함 한가운데를 덮었다. 위치는 맞았지만 신뢰도 0.35 로 기준 아래 |
| eval_w0005 `data/weld/eval/images/eval_0005_r1.png` | standard | 56×56, 1.00 | 0.53, 0.44 | 재검 → 불합격 | 결함이 하얗게 포화된 덩어리라 포화 픽셀을 중앙값으로 바꾸는 단계에서 대비가 지워진다 |
| eval_w0030 `data/weld/eval/images/eval_0030_r1.png` | standard | 143×104, 1.38 | 0.48, 0.28 | 재검 → 불합격 | 넓고 대비가 약한 영역이라 후보 신뢰도가 0.40 에 그친다 |
| eval_w0031 `data/weld/eval/images/eval_0031_r1.png` | standard | 142×188, 0.76 (구역의 41%) | 0.48, 0.23 | **자동 합격 → 합격 (결함 최종 합격)** | 상자가 창보다 커서 부분 후보만 생기고 모두 0.52 아래. 품질 플래그도 없어 자동 합격됨 |

| dev_w0008 | dev_w0018 | dev_w0032 |
| --- | --- | --- |
| ![](figures/miss_dev_w0008.png) | ![](figures/miss_dev_w0018.png) | ![](figures/miss_dev_w0032.png) |

| eval_w0005 | eval_w0030 | eval_w0031 |
| --- | --- | --- |
| ![](figures/miss_eval_w0005.png) | ![](figures/miss_eval_w0030.png) | ![](figures/miss_eval_w0031.png) |

eval 의 다른 결함 최종 합격 1건은 eval_w0016(glare, 상자 63×50, 최대 신뢰도 0.519)이다. `pass_threshold` 0.52 에
0.001 모자라 자동 합격됐고 포화 비율이 0.04 이하여서 플래그도 없었다.

정상 구역 오검출 (신뢰도가 높은 순):

| 구역 / 이미지 | 조건 | 후보 상자 (가로×세로, 비) | 신뢰도 | 최종 | 원인 가설 |
| --- | --- | --- | --- | --- | --- |
| dev_w0020 `data/weld/dev/images/dev_0020_r1.png` | low_light | 64×96, 0.67 | 0.86 | 불합격 | 구역 왼쪽 위 경계에 걸린 밝고 거친 띠 |
| dev_w0015 `data/weld/dev/images/dev_0015_r1.png` | low_light | 96×96, 1.00 | 0.84 | 불합격 | 구역 모서리에서 잘린 밝은 면. 둘레 띠가 한쪽만 남아 대비가 크게 계산됨 |
| dev_w0021 `data/weld/dev/images/dev_0021_r1.png` | glare | 96×64, 1.50 | 0.76 | 불합격 | 어노테이션에는 없지만 슬래그가 보임. 오검출이 아니라 어노테이션 누락으로 봄(9절) |
| eval_w0022 `data/weld/eval/images/eval_0022_r1.png` | glare | 64×96, 0.67 | 0.81 | 불합격 | 미확인 (제출자가 `docs/figures/false_alarm_eval_w0022.png` 를 보고 적는다) |
| eval_w0026 `data/weld/eval/images/eval_0026_r1.png` | standard | 64×64, 1.00 | 0.80 | 불합격 | 미확인 (`docs/figures/false_alarm_eval_w0026.png`) |
| eval_w0057 `data/weld/eval/images/eval_0057_r1.png` | low_light | 64×64, 1.00 | 0.78 | 불합격 | 미확인 (`docs/figures/false_alarm_eval_w0057.png`) |

| dev_w0020 | dev_w0015 | dev_w0021 |
| --- | --- | --- |
| ![](figures/false_alarm_dev_w0020.png) | ![](figures/false_alarm_dev_w0015.png) | ![](figures/false_alarm_dev_w0021.png) |

공통점: 누락은 창 크기 범위(64~160)를 벗어난 결함과 포화된 결함에서, 오검출은 구역 경계에 걸린 밝은 구조에서 난다.

## 6. 비용 기반 3단계 판정 (요구 6)

### 6.1 판정 표

비용은 설정 파일(`configs/<split>.yaml` 의 `costs`)에 있다: 결함 최종 합격 100, 정상 최종 불합격 15, 재검 4.

| 촬영 품질 | 최대 신뢰도 | 1차 판정 | `review_reason` |
| --- | --- | --- | --- |
| 플래그 있음 | 관계없음 | 재검 | `저조도` / `강한 반사` (두 임계값 사이면 `낮은 신뢰도` 도 함께) |
| 정상 | < `pass_threshold` (0.52) | 자동 합격 | |
| 정상 | 0.52 이상 0.66 미만 | 재검 | `낮은 신뢰도` |
| 정상 | ≥ `fail_threshold` (0.66) | 불합격 | |

`0 <= pass_threshold < fail_threshold <= 1` 이 아니면 검사 명령이 `[Fail]` 로 멈춘다.

### 6.2 임계값을 정한 방법 (dev 만 사용)

신뢰도가 확률이 아니어서 비용 비율에서 임계값을 직접 계산하지 않고, 후보 설정마다 dev 판정을 모의 실행했다
(`tools/tune_thresholds.py`). 선택 규칙은 실행 전에 정했다: **dev 게이트 5개를 모두 통과하고 두 품질 기준이 모두
켜진 설정 가운데 총비용 최저, 동률이면 `pass_threshold` 가 낮은 쪽, 그다음 포화 기준이 엄한 쪽.**

```text
$ PYTHONPATH=. python tools/tune_thresholds.py --top 8
feasible settings: 6481
cost= 221 pass=0.52 fail=0.70 mean_below=0 sat_above=0.04 missed=0 false_rejects=3 reinspections=44 detected=25 worst_cond=4
cost= 221 pass=0.52 fail=0.70 mean_below=0 sat_above=0.05 missed=0 false_rejects=3 reinspections=44 detected=25 worst_cond=4
cost= 221 pass=0.54 fail=0.70 mean_below=0 sat_above=0.04 missed=0 false_rejects=3 reinspections=44 detected=25 worst_cond=4
cost= 221 pass=0.54 fail=0.70 mean_below=0 sat_above=0.05 missed=0 false_rejects=3 reinspections=44 detected=25 worst_cond=4
cost= 224 pass=0.52 fail=0.66 mean_below=70 sat_above=0.04 missed=0 false_rejects=4 reinspections=41 detected=25 worst_cond=4
cost= 224 pass=0.52 fail=0.66 mean_below=70 sat_above=0.05 missed=0 false_rejects=4 reinspections=41 detected=25 worst_cond=4
cost= 224 pass=0.54 fail=0.66 mean_below=70 sat_above=0.04 missed=0 false_rejects=4 reinspections=41 detected=25 worst_cond=4
cost= 224 pass=0.54 fail=0.66 mean_below=70 sat_above=0.05 missed=0 false_rejects=4 reinspections=41 detected=25 worst_cond=4
selected: pass=0.52 fail=0.66 mean_below=70 sat_above=0.04 cost=224 reinspections=41
```

- 비용 221 인 설정은 `mean_below=0`, 곧 저조도 기준을 끈 설정이라 고르지 않았다(품질 판정식을 없애 재검 수를 맞추는 셈).
- `pass_threshold` 0.52: dev 에서 품질 플래그가 없는 결함 구역의 최대 신뢰도는 0.542 가 가장 낮았다. 0.52 는 그
  아래라 dev 에서 결함을 자동 합격시키지 않는다. 0.54 와 결과가 같아 놓침이 더 무거운 쪽(낮은 값)을 골랐다.
- `fail_threshold` 0.66: 이보다 낮추면 0.60~0.66 의 정상 구역이 자동 불합격되고, 높이면 재검이 늘어 상한 44 에 닿는다.

### 6.3 고정 임계값 0.5 와 비교

![비용 구성](figures/cost_comparison.png)

| 분할 | 판정 방식 | 총비용 | 결함 최종 합격 수 | 정상 최종 불합격 수 | 재검 수 |
| --- | --- | --- | --- | --- | --- |
| dev | 비용 기반 3단계 판정 | 224 | 0 | 4 | 41 |
| dev | 베이스라인(고정 임계값 0.5) | 605 | 2 | 27 | 0 |
| eval | 비용 기반 3단계 판정 | 462 | 2 | 6 | 43 |
| eval | 베이스라인(고정 임계값 0.5) | 635 | 2 | 29 | 0 |

베이스라인은 같은 신뢰도에 0.5 하나만 적용하고 재검이 없다(`baseline_cost_summary.json`). 3단계 판정은 정상 구역의
자동 불합격을 재검으로 돌려 비용을 줄였다. eval 에서 결함 최종 합격 수는 두 방식이 2건으로 같다.

## 7. 검토 (요구 7)

```text
$ python -m weld_inspection --config configs/dev.yaml --input data/weld/dev --output outputs/dev
[Pass] inspection: 78건 자동 합격=15 불합격=22 재검=41 -> outputs\dev
exit code: 0
$ python -m weld_review --config configs/dev.yaml --output outputs/dev
[Pass] review: 재검 41건 -> 합격=38 불합격=40 검토 대기=0 -> outputs\dev
exit code: 0
```

- `weld_review` 는 `review_queue.csv` 에 있는 `weld_id` 의 검토 결과 행만 쓰고, 큐의 `second_image` 를 근거로 연다
  (`run_args_review.json` 의 `inputs` 에 2차 이미지가 한 장씩 기록됨).
- 검토 입력을 읽기 전에 `review_queue.csv` 와 `first_decisions.csv` 의 SHA-256 을 `queue_sha256` 에 기록한다.
- 검토 입력이 없으면(`--no-outcomes`) 재검 구역은 `검토 대기` 로 남고 자동 합격으로 바뀌지 않는다.
  `--outcomes 파일.csv` 로 다른 검토 결과를 줄 수 있다.
- `decision_history.csv` 는 덧붙이기만 한다. 판정이 정해지거나 바뀔 때만 행을 추가하고 앞 행은 고치지 않는다.
  같은 결과로 다시 실행하면 행이 늘지 않는다(dev 119행에서 재실행 뒤에도 119행).
- dev 재검 41건의 사유: `낮은 신뢰도` 24, `낮은 신뢰도;강한 반사` 9, `강한 반사` 5, `저조도` 3.
- dry_run 은 `cost_summary.json` 만 만든다: 총비용 35 (결함 최종 합격 0, 정상 최종 불합격 1, 재검 5).

## 8. 평가와 게이트 (요구 8)

### 8.1 eval 최초 평가

eval 전에 코드와 설정을 커밋했고(`48ba0c4`), `eval_run.json` 을 어노테이션을 읽기 전에 썼다.

```text
$ python -m weld_inspection --config configs/eval.yaml --input data/weld/eval --output outputs/eval
[Pass] inspection: 78건 자동 합격=14 불합격=21 재검=43 -> outputs\eval
exit code: 0
$ python -m weld_review --config configs/eval.yaml --output outputs/eval
[Pass] review: 재검 43건 -> 합격=38 불합격=40 검토 대기=0 -> outputs\eval
exit code: 0
$ python -m weld_eval --config configs/eval.yaml --output outputs/eval
[Pass] gate defect_detection: value=27 threshold=14
[Pass] gate defect_detection_by_condition: value=8 threshold=2
[Pass] gate normal_final_reject: value=6 threshold=24
[Pass] gate reinspections: value=43 threshold=50
[Pass] gate total_cost: value=462 threshold=900
[Pass] eval eval: total_cost=462 missed=2 false_rejects=6 reinspections=43 (baseline@0.5: 635) -> outputs\eval
exit code: 0
```

`outputs/eval/eval_run.json`:

```json
{
  "code_commit": "48ba0c4709cc43ab07667a04bc0a9b70155b626b",
  "config_sha256": "6a3486df54de1e522e12e51b363f876ffd49e2e117d9cf719f829708620b3eab",
  "thresholds_sha256": "3b585d95500eb10af0f661a0d891a770bb46e0ff524fe5e52880fa9ee82e0ffc",
  "recorded_at": "2026-12-06T07:54:23.787333Z"
}
```

| 게이트 | dev 값 (기준) | eval 값 (기준) |
| --- | --- | --- |
| 결함 탐지 | 25 (16 이상) 통과 | 27 (14 이상) 통과 |
| 조건별 결함 탐지 | 4 (3 이상) 통과 | 8 (2 이상) 통과 |
| 정상 최종 불합격 | 4 (18 이하) 통과 | 6 (24 이하) 통과 |
| 재검 수 | 41 (44 이하) 통과 | 43 (50 이하) 통과 |
| 총비용 | 224 (840 이하) 통과 | 462 (900 이하) 통과 |

`outputs/eval/` 은 이 결과 그대로 두고 다시 쓰지 않는다. 이후의 변경(10절의 v2, 12절의 모델)은 다른 폴더에 쓴 새 실험이다.

### 8.2 이 평가 이전에 eval 을 본 이력 (숨기지 않고 적는다)

과제 본문을 다 읽기 전에 만든 앞선 판에서 eval 을 이미 실행한 적이 있다. 그 결과를
`outputs/history/eval_first_1d6542d/` 에 보존했다.

| 시점 | 판정 규칙 | 설정 | eval 총비용 | 결함 최종 합격 | 게이트 |
| --- | --- | --- | --- | --- | --- |
| 앞선 판 (커밋 `1d6542d`) | 신뢰도가 `fail_threshold` 이상이면 품질 플래그가 있어도 불합격 | pass 0.48, fail 0.66, 평균 밝기 75, 포화 0.05 | 288 | 0 | 5개 통과 |
| 현재 판 (커밋 `48ba0c4`, 8.1) | 품질 플래그가 있으면 신뢰도와 관계없이 재검 (요구 6) | pass 0.52, fail 0.66, 평균 밝기 70, 포화 0.04 | 462 | 2 | 5개 통과 |

- 앞선 판의 판정 규칙이 요구 6("촬영 품질이 나쁜 구역은 신뢰도와 관계없이 재검")과 달라 규칙을 고쳤고, 고친 규칙으로
  dev 에서 임계값을 다시 정한 뒤 eval 을 한 번 실행한 것이 8.1 이다. 구역 이미지의 픽셀은 앞선 판과 같다
  (이미지 입출력만 Pillow 에서 OpenCV 로 바꿈).
- 현재 판의 임계값은 6.2 의 규칙대로 dev 출력만으로 골랐고 eval 결과를 보고 값을 바꾸지 않았다. 그래도 eval 구역을
  한 번 본 뒤의 평가라는 점은 한계로 남는다. 현재 판의 eval 총비용(462)은 앞선 판(288)보다 나쁘며 그대로 보고한다.
- 앞선 판에서는 dev 불일치로 임계값을 고친 개정이 dev 는 좋아지고 eval 은 288 → 466 으로 나빠져 되돌린 일도 있었다
  (커밋 `2d93838`, `14a1766`).

### 8.3 변형 실행

```text
$ python -m weld_eval --config configs/eval.yaml --output outputs/challenge_seed --challenge seed:20260901
[Pass] gate defect_detection: value=26 threshold=14
[Pass] gate defect_detection_by_condition: value=8 threshold=2
[Pass] gate normal_final_reject: value=8 threshold=24
[Pass] gate reinspections: value=44 threshold=50
[Pass] gate total_cost: value=496 threshold=900
[Pass] eval peer_challenge: total_cost=496 missed=2 false_rejects=8 reinspections=44 (baseline@0.5: 750)
[Pass] peer challenge seed:20260901 -> outputs/challenge_seed/peer_challenge_run.json
exit code: 0
$ python -m weld_eval --config configs/eval.yaml --output outputs/challenge_cost --challenge cost:miss=120,reject=20,review=6
[Pass] gate total_cost: value=618 threshold=900
[Pass] peer challenge cost:miss=120,reject=20,review=6 -> outputs/challenge_cost/peer_challenge_run.json
exit code: 0
```

(출력 일부만 옮겼다. 전체는 `outputs/logs/challenge_seed.log`, `outputs/logs/challenge_cost.log`.)

| 변형 | `code_changed` | `inspection_labels_exposed` | 게이트 | 기준 실행 대비 변화 (`gate_deltas`) |
| --- | --- | --- | --- | --- |
| `seed:20260901` | false | false | 5개 통과 | 결함 탐지 −1, 정상 최종 불합격 +2, 재검 +1, 총비용 +34 |
| `cost:miss=120,reject=20,review=6` | false | false | 5개 통과 | 총비용 +156 (판정은 같고 단가만 바뀜) |

seed 변형에서도 결함 2건이 자동 합격됐다. 다른 seed 로 구역을 다시 골라도 놓침이 0 이 되지 않는다.

## 9. 불일치 수집 (요구 9, 개인 진행)

개인 진행이라 검사자 육안 판정과 `inspector_labels.csv` 는 없다. 불일치는 **AI 최종 판정과 어노테이션이 다른 구역**이다.

- 표본 규칙(`configs/reconcile.yaml`): dev 1차 검사 구역을 `weld_id` 해시(seed 20260824) 순으로 줄 세워 뽑는다.
  사람이 판정할 일이 없어 크기를 78(dev 전체)로 두었고 재검 41, 자동 판정 37 구역이 들어 있다. 표본은
  `outputs/reconcile/sample.csv` 에 고정되어 개정 뒤 재판정에도 같은 표본을 쓴다.
- 모의 검토가 어노테이션에서 나오므로 재검을 거친 구역은 어긋나지 않는다. 불일치는 자동 판정에서만 생긴다.

### 9.1 유형 체계

어긋난 방향과 1차 이미지의 상태(자체 지표)로 나눈다. 조치가 달라지는 지점에서 나누려는 것이다.

| `disagreement_type` | 정의 | dev 건수 |
| --- | --- | --- |
| `miss_auto_pass` | 어노테이션은 결함, AI 는 자동 합격 | 0 |
| `false_reject_dark` | 어노테이션은 정상, AI 는 자동 불합격. 품질 플래그는 없지만 평균 밝기가 110 미만(dev standard 구역 가운데 가장 어두운 110.9 보다 어두움) | 4 |
| `false_reject_bright_spot` | 어노테이션은 정상, AI 는 자동 불합격. 밝기는 110 이상이고 포화 픽셀이 1% 초과(플래그 기준 4% 이하) | 0 |
| `false_reject_clear` | 어노테이션은 정상, AI 는 자동 불합격. 밝기와 포화 모두 정상 | 0 |
| `pending_review` | AI 최종 판정이 `검토 대기` | 0 |

### 9.2 사례와 신뢰 출처

```text
$ python -m weld_reconcile --config configs/reconcile.yaml --output outputs/reconcile
[Pass] sample: 78구역 (재검 41, 자동 판정 37)
[Pass] disagreements: 4건 {'false_reject_dark': 4} -> outputs/reconcile/disagreements.csv
[Pass] 유형 대표 근거 이미지: docs/figures/disagreement_false_reject_dark.png (dev_w0015)
```

| 구역 | AI 최종 | 어노테이션 | 유형 | `trusted_source` | 이유 (`outputs/reconcile/trusted_source_decisions.csv`) |
| --- | --- | --- | --- | --- | --- |
| dev_w0015 | 불합격 | 합격 | `false_reject_dark` | annotation | 후보 0.84 는 왼쪽 위 모서리의 밝은 면이다. 구역 경계에서 잘린 넓은 면이고 덩어리나 홈 모양이 아니다 |
| dev_w0020 | 불합격 | 합격 | `false_reject_dark` | annotation | 왼쪽 위의 밝은 띠에 슬래그로 볼 덩어리가 없다. 결함으로 보지 않는다 |
| dev_w0021 | 불합격 | 합격 | `false_reject_dark` | ai | 방울 형태가 없어 스패터는 아니지만 슬래그가 심하게 보인다. 어노테이션 누락으로 본다 |
| dev_w0068 | 불합격 | 합격 | `false_reject_dark` | ai | 슬래그가 심하게 보인다. 어노테이션 누락으로 본다 |

네 건 가운데 두 건(dev_w0021, dev_w0068)은 사진에서 슬래그가 보여 AI 의 불합격이 맞다고 봤다. 조치는 라벨 정정 요청이고
설정은 바꾸지 않는다. 어노테이션이 맞다고 본 오불합격은 두 건(dev_w0015, dev_w0020)이다. 후보 상자에 적힌 유형 이름은
창 모양과 밝기로 붙인 것이라 실제 유형과 다를 수 있다(dev_w0021 의 `spatter`).

유형 대표 근거 이미지(빨강 = AI 후보와 신뢰도, 초록 = 어노테이션 상자. 정상 구역이라 초록 상자가 없다):

![false_reject_dark 대표 사례 dev_w0015](figures/disagreement_false_reject_dark.png)

사례별 근거 이미지는 `outputs/reconcile/evidence/<weld_id>.png`. dev 에서 나오지 않은 유형은 대표 이미지가 없다.

## 10. 기준 개정과 재판정 (요구 10)

### 10.1 유형별 조치 기준

| 유형 | 신뢰 출처 | 조치 |
| --- | --- | --- |
| `miss_auto_pass` | annotation | 임계값 조정: 그 사례의 최대 신뢰도 아래로 `pass_threshold` 를 낮춘다(놓침 100 이 재검 4 보다 무겁다) |
| `miss_auto_pass` | ai | 라벨 정정 요청(사진에서 결함이 보이지 않을 때) |
| `false_reject_dark` | annotation | 촬영 품질 판정식 변경(저조도 기준 상향) 또는 임계값 조정(`fail_threshold` 상향). dev 재검 상한 안에서만 |
| `false_reject_bright_spot` | annotation | 촬영 품질 판정식 변경(포화 기준 하향) |
| `false_reject_clear` | annotation | 임계값 조정(`fail_threshold` 상향) |
| `false_reject_*` | ai | 라벨 정정 요청(어노테이션 누락) |
| 모든 유형 | undecided | 판정 유지. 원본 조각 전체를 보고 다시 정할 때까지 설정을 바꾸지 않는다 |
| `pending_review` | | 검토 입력을 채운다(설정 변경 아님) |

### 10.2 개정 v2

dev 사례만 보고 정했다. 후보를 dev 에서 먼저 따져 봤다(`outputs/logs/revision_candidates.log`).

```text
$ PYTHONPATH=. python tools/revision_candidates.py
dev 재검 상한 44
후보                                       재검  정상불합격  결함합격  총비용  상한
v1 (현재)                                    41        4        0     224  통과
fail 0.68                                  44        4        0     236  통과
fail 0.69 (v2)                             45        3        0     225  초과
fail 0.70                                  46        3        0     229  초과
fail 0.87 (오불합격 4건 모두 재검)                  61        0        0     244  초과
low_light 기준 86                            46        3        0     229  초과
low_light 기준 105                           53        0        0     212  초과
fail 0.69 + low_light 기준 68 (품질 기준을 낮춤)    44        3        0     221  통과
```

- 오불합격을 재검으로 돌리는 개정은 모두 dev 재검 상한(44)에 막힌다. v1 이 이미 상한 안의 최저 비용이기 때문이다.
- 상한 안에서 비용이 줄어드는 유일한 후보(마지막 줄)는 저조도 기준을 70 에서 68 로 **낮춰** 재검 자리를 만드는
  것이라 쓰지 않았다(재검 상한을 맞추려고 품질 기준을 낮추지 않는다).
- 그래서 가장 작은 변경인 `fail_threshold 0.66 → 0.69`(기준 바로 위의 dev_w0068 을 재검으로 돌림)를 v2 로 기록하고
  실제로 재판정해 결과를 확인했다. 원본 `configs/thresholds.yaml` 은 그대로 두고 `configs/thresholds_v2.yaml` 을
  따로 만들었으며 `configs/reconcile.yaml` 의 `revised_thresholds` 가 이 파일을 가리킨다.

`outputs/reconcile/criteria_revisions.csv` (덧붙이기만 함, 검사자 의견 두 열은 개인 진행이라 비움):

```text
version,changed_at,target_type,change,reason,inspector_feedback,feedback_applied,code_commit
v2,2026-12-06T08:01:09.648702Z,임계값 조정,fail_threshold 0.66 -> 0.69,dev 불일치 4건이 모두 정상 구역 자동 불합격(false_reject_dark)이고 그중 dev_w0068 은 신뢰도 0.6845 로 불합격 기준 바로 위였다. 기준 근처의 자동 불합격을 재검으로 돌리려는 개정이다,,,48ba0c4709cc43ab07667a04bc0a9b70155b626b
```

### 10.3 재판정 결과 (`outputs/reconcile/rejudge_summary.json`)

같은 명령이 dev 를 v2 로 다시 판정하고(`outputs/reconcile/dev_rejudge/`) eval 을 한 번 다시 측정한다
(`outputs/reconcile/eval_rejudge/`, 같은 개정 설정으로는 다시 측정하지 않음).

```text
[Fail] gate reinspections: value=45 threshold=44
[Fail] eval dev: total_cost=225 missed=0 false_rejects=3 reinspections=45 (baseline@0.5: 605) -> ...\outputs\reconcile\dev_rejudge
[Pass] eval eval: total_cost=448 missed=2 false_rejects=4 reinspections=47 (baseline@0.5: 635) -> ...\outputs\reconcile\eval_rejudge
[Pass] rejudge v2: 불일치 4 -> 3 / dev 재검 41 -> 45 / dev 총비용 224 -> 225 / eval 게이트 통과 True -> True
```

(출력 일부만 옮겼다. 전체는 `outputs/logs/reconcile.log`.)

| 항목 | before (v1) | after (v2) |
| --- | --- | --- |
| 불일치 (표본) | 4 | 3 |
| 유형별 (표본) | `false_reject_dark` 4 | `false_reject_dark` 3 |
| dev 재검 | 41 | 45 (**dev 상한 44 초과**) |
| dev 총비용 | 224 | 225 |
| eval 게이트 5개 | 통과 (27, 8, 6, 43, 462) | 통과 (27, 8, 4, 47, 448) |

**결론: v2 는 채택하지 않는다.** v2 가 재검으로 돌리려던 dev_w0068 은 9.2 에서 AI 의 불합격이 맞다고 본 사례라 개정의 근거도 약해졌다. 불일치는 1건 줄었지만 dev 재검이 상한을 1건 넘고 dev 총비용도 1 늘었다. eval 재측정
총비용은 462 에서 448 로 줄었으나 이 값은 미션 통과 판정에 쓰지 않으며, eval 결과를 보고 설정을 고르지도 않는다.
`configs/thresholds.yaml`, `configs/eval.yaml`, `outputs/eval/` 은 최초 평가 때의 값 그대로다.

이 탐지기와 재검 상한 아래에서는 임계값이나 품질 기준을 움직여 오불합격을 줄일 여지가 거의 없다. 남은 방법은
탐지 자체를 바꾸는 것이고 그 한 가지가 12절의 모델이다.

## 11. AI 가 제안했으나 기각하거나 고친 것 (요구 8)

코드와 설정 초안에 AI 도구(Claude)를 썼다. 실행 결과를 보고 기각하거나 고친 제안은 아래와 같다.

| AI 제안 | 처리 | 근거 출력 |
| --- | --- | --- |
| 신뢰도가 `fail_threshold` 이상이면 품질 플래그가 있어도 바로 불합격 | 기각. 요구 6 과 어긋나 "품질 플래그가 있으면 항상 재검"으로 고침 | 8.2 표 (`outputs/history/eval_first_1d6542d/`) |
| 탐지 점수의 질감 항(`contrast_weight`)을 0.3 에서 0.15 또는 0 으로 낮춰 밝은 띠 오검출을 줄이자 | 기각. dev 에서 고른 설정의 비용이 224 에서 266, 281 로 나빠짐 | 아래 출력 (`outputs/logs/rejected_contrast_weight.log`) |
| 저조도 기준을 86 또는 105 로 올려 어두운 구역의 오불합격을 재검으로 | 기각. dev 재검 46, 53건으로 상한 44 초과 | 10.2 출력 |
| 저조도 기준을 68 로 낮추고 `fail_threshold` 를 0.69 로 올리면 dev 비용 221 | 기각. 재검 상한을 맞추려고 품질 기준을 낮추는 것 | 10.2 출력 |
| 개정 v2 (`fail_threshold` 0.69) | 실행해 보고 미채택 | 10.3 |
| 이미지 입출력에 Pillow 사용 | 고침. 과제 환경(OpenCV, numpy, pandas, matplotlib, pyyaml)에 맞춰 OpenCV 로 교체. 픽셀이 바뀌지 않도록 그레이스케일 식을 명시 | `data/weld/manifest.json` 의 `libraries` |
| 검출 모델을 마지막 에폭 가중치로 저장 | 고침. train 촬영본 일부를 검증용으로 떼어 검증 손실이 가장 낮은 에폭(2)을 저장 | 12절, `models/run_args_train.json` |
| 검사자 육안 판정을 AI 가 대신 채움 | 기각. 사람이 아닌 판정이라 지우고 개인 진행 방식(AI 최종 판정과 어노테이션 비교)으로 바꿈 | 9절 |

```text
== detector.contrast_weight 0.15 (현재 0.3)
feasible settings: 6472
cost= 262 pass=0.42 fail=0.56 mean_below=95 sat_above=1.0 missed=0 false_rejects=6 reinspections=43 detected=26 worst_cond=6
cost= 266 pass=0.40 fail=0.56 mean_below=90 sat_above=0.05 missed=0 false_rejects=6 reinspections=44 detected=27 worst_cond=7
selected: pass=0.40 fail=0.56 mean_below=90 sat_above=0.05 cost=266 reinspections=44
== detector.contrast_weight 0.0 (현재 0.3)
feasible settings: 7163
cost= 266 pass=0.26 fail=0.54 mean_below=0 sat_above=1.0 missed=0 false_rejects=6 reinspections=44 detected=25 worst_cond=7
cost= 277 pass=0.26 fail=0.52 mean_below=0 sat_above=1.0 missed=0 false_rejects=7 reinspections=43 detected=25 worst_cond=7
selected: pass=0.26 fail=0.48 mean_below=90 sat_above=0.05 cost=281 reinspections=44
```

## 12. 보너스

### 보너스 1. 품질이 나쁜 원인과 재촬영 안내

검사 명령이 플래그가 붙은 구역마다 측정값, 원인, 재촬영 안내를 `outputs/<split>/retake_guidance.csv` 에 쓴다.

```text
weld_id,inspection_id,quality_flags,mean_brightness,saturated_fraction,cause,retake_guidance
dev_w0001,dev_0001_r1,glare,158.3,0.0557,포화 픽셀 비율 0.056 > 기준 0.04,조명 각도를 바꾸거나 확산판·편광 필터로 정반사를 줄여 재촬영 (포화 픽셀 비율 0.04 이하)
```

저조도 구역에는 "평균 밝기 N < 기준 70"과 필요한 밝기 배율을 적는다. dev 는 17구역, eval 은 18구역에 안내가 붙었다.

### 보너스 2. 결함 누락 비용 민감도 (dev)

누락 비용만 바꿔 6.2 의 선택 규칙으로 임계값을 다시 골랐다(품질 기준은 고정, `outputs/analysis/miss_cost_sensitivity.csv`).

![누락 비용 민감도](figures/miss_cost_sensitivity.png)

| 누락 비용 | `pass_threshold` | `fail_threshold` | 재검률 | 결함 최종 합격 | 총비용 |
| --- | --- | --- | --- | --- | --- |
| 5 | 0.62 | 0.66 | 0.359 | 5 | 197 |
| 10 | 0.62 | 0.66 | 0.359 | 5 | 222 |
| 20, 40, 80, 100, 140, 200 | 0.52 | 0.66 | 0.526 | 0 | 224 |

누락 비용이 재검 비용(4)의 몇 배 수준으로 낮을 때만 `pass_threshold` 가 0.62 로 올라가 재검을 줄이고 결함 5건을
놓치는 쪽이 싸진다. 20 이상에서는 선택이 바뀌지 않는다. 명세의 변형 범위(80~140)에서는 임계값이 누락 비용에 민감하지 않다.

### 보너스 3. 검사자 두 명의 일치율

개인 진행이라 하지 않았다.

### 보너스 4. 앞선 미션 기록 판정

```text
$ python -m weld_inspection --config configs/dev.yaml --records data/prior/inspection_records.jsonl --output outputs/prior_records
[Pass] inspection: 24건 자동 합격=4 불합격=2 재검=18 -> outputs\prior_records
exit code: 0
```

| `method` | 자동 합격 | 불합격 | 재검 |
| --- | --- | --- | --- |
| `anomaly` | 1 | 2 | 9 |
| `supervised` | 3 | 0 | 9 |

- 기록은 제공 자료 견본이다(`data/DATA_CARD.md`). 탐지를 건너뛰고 `quality_flags`, `detections`, `anomaly_score` 만으로 판정했다.
- 두 방법 모두 12건 가운데 9건이 품질 플래그(`glare` 6, `low_light` 3)라서 신뢰도와 관계없이 재검이다.
- 한계: 임계값 0.52 / 0.66 은 이 저장소의 `rule_saliency` 신뢰도에 맞춘 값이다. 다른 방법의 점수는 눈금이 달라
  같은 임계값으로 낸 판정 수를 방법의 우열로 읽을 수 없다. 정답이 없어 비용도 계산하지 않았다.

### 보너스 5. 검출 모델 미세조정

- 모델: torchvision `fasterrcnn_mobilenet_v3_large_fpn` (COCO 사전학습 가중치), 입력 320, CPU 학습.
- `python -m weld_inspection.train --config configs/train.yaml` 이 `data/weld/train` 과 `annotations_train.json` 만 읽고,
  COCO 라벨을 모델 입력 형식으로 바꾸는 일도 이 명령 안에서 한다. train 촬영본 31개 가운데 5개(79구역)를 검증
  데이터로 떼고 나머지 470구역으로 16 에폭 학습했다(약 18분). 검증 손실이 가장 낮은 에폭 2 의 가중치를 저장했다.

```text
$ python -m weld_inspection.train --config configs/train.yaml
train: 470 zones (defect 212, normal 258), validation: 79 zones from 5 of 31 photos, classes ['slag_inclusion', 'spatter', 'undercut']
epoch 1/16 loss=1.1238 val_loss=1.5234 elapsed=123s
epoch 2/16 loss=1.0473 val_loss=0.8792 elapsed=197s
...
epoch 16/16 loss=0.5223 val_loss=1.2443 elapsed=1072s
best epoch by validation loss: 2 (val_loss=0.8792)
[Pass] model saved: ...\models\weld_frcnn.pt (38.1 MB)
```

(가운데 에폭은 줄였다. 전체는 `outputs/logs/train.log`.)

- 판정 구조는 필수 과제와 같고(품질 플래그 → 재검, 두 임계값), 값만 같은 선택 규칙으로 dev 에서 다시 골랐다
  (`configs/thresholds_model.yaml`: pass 0.04, fail 0.42, 평균 밝기 70, 포화 0.1). 순서도 같다: dev 로 정함 → 커밋
  (`b743916`) → eval 한 번. 결과는 `outputs/model_dev/`, `outputs/model_eval/` 에 따로 있고 `eval_run.json` 에
  `model_sha256` 이 기록된다.
- 학습에 사진을 사용한 사실과 데이터셋 페이지의 CC BY 4.0 표기, 맨 아래 권리 유보 문구는 `data/DATA_CARD.md` 2절에 적었다.

![모델 조건별 성능](figures/condition_metrics_model.png)

규칙 기반(OpenCV)과 모델 비교 (`outputs/analysis/method_comparison.csv`):

| 분할 | 방법 | 재현율 standard / low_light / glare | 전체 재현율 | 정밀도 | 오검출률 | 자동 합격 / 불합격 / 재검 | 총비용 | 결함 최종 합격 | 정상 최종 불합격 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| dev | `rule_saliency` | 0.833 / 0.917 / 0.333 | 0.694 | 0.267 | 0.595 | 15 / 22 / 41 | 224 | 0 | 4 |
| dev | `fasterrcnn_mobilenet` | 0.833 / 1.000 / 0.917 | 0.917 | 0.444 | 0.643 | 13 / 22 / 43 | 172 | 0 | 0 |
| eval | `rule_saliency` | 0.667 / 0.833 / 0.750 | 0.750 | 0.274 | 0.667 | 14 / 21 / 43 | 462 | 2 | 6 |
| eval | `fasterrcnn_mobilenet` | 0.917 / 0.917 / 1.000 | 0.944 | 0.494 | 0.452 | 22 / 16 / 40 | 175 | 0 | 1 |

- 모델은 eval 에서 결함을 자동 합격시키지 않았고 총비용이 462 에서 175 로 낮다. 재검 수는 비슷하다(43 과 40). 비용 차이는
  결함 최종 합격 2건(200)과 정상 최종 불합격 5건(75)에서 난다.
- 모델의 `pass_threshold` 는 0.04 로 매우 낮다. 모델이 후보를 아예 내지 않은 결함 구역은 자동 합격되므로 놓침 0 이
  보장되는 것은 아니다. 검증 손실이 에폭 2 이후 오르내려(0.88 ~ 1.61) 검증 구역 79개로는 에폭 선택이 불안정하다.
- 모델 eval 도 앞선 판에서 다른 가중치로 한 번 실행한 적이 있다(커밋 `469d227`, 총비용 119). 8.2 와 같은 한계다.
- 미션 통과 판정은 필수 과제(규칙 기반)의 eval 최초 평가(8.1)로만 본다.

## 13. 한계

- eval 에서 결함 2건이 자동 합격됐다. 창보다 큰 결함과 `pass_threshold` 바로 아래의 결함이다. dev 에는 이런 사례가
  없어 dev 만으로는 막을 수 없었다. 현장에 쓰려면 창 크기 범위를 넓히거나 자동 합격 조건을 더 엄하게 해야 한다.
- 재검이 구역의 절반을 넘는다(dev 53%, eval 55%). 재검 비용이 싸다는 가정(4) 위에서만 성립하는 운영이다.
- 모의 검토는 어노테이션과 항상 일치한다. 사람 검토의 오류와 어노테이션 누락은 비용에 반영되지 않는다.
- 합성 조건은 현장 조명의 재현이 아니고, IoU 0.3 은 교육용 기준이다. 데이터의 한계는 `data/DATA_CARD.md` 6절.
