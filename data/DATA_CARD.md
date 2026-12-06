# 데이터 카드

## 1. 출처 URL

| 항목 | 값 |
| --- | --- |
| 데이터셋 | Annotated Image Dataset for Shielded Metal Arc Welding (SMAW) Surface Defect Detection |
| 페이지 | https://data.mendeley.com/datasets/f7j76vz53p/1 |
| DOI | `10.17632/f7j76vz53p.1` (Version 1, 2026-08-19 게시) |
| 기여자(페이지 표기) | Mubessirul Ummah |
| 받는 방법 | `python -m weld_data.fetch --config configs/weld_data.yaml` (공개 API `https://data.mendeley.com/public-api/datasets/f7j76vz53p`) |

## 2. 라이선스와 인용

- 라이선스: **CC BY 4.0** (https://creativecommons.org/licenses/by/4.0/). 데이터셋 페이지의 `Licence` 칸에
  `CC BY 4.0` 로 적혀 있고 공개 API 응답에도 같은 값이 있다(2026-12-06 확인).
- 인용(저작자 표시): Mubessirul Ummah, "Annotated Image Dataset for Shielded Metal Arc Welding (SMAW) Surface
  Defect Detection", Mendeley Data, V1, 2026, doi: 10.17632/f7j76vz53p.1, CC BY 4.0.
- 관련 논문: Mustajib et al., "Deep learning-based detection transformer (DETR) for defect identification in
  shielded metal arc welding plate joints," Welding International, 2026, doi: 10.1080/09507116.2026.2708882.
- 변경 표시: 이 저장소의 `data/weld/` 는 원본을 4절대로 가공한 2차 자료다. 원 저작자는 이 가공과 결과를
  보증하지 않는다.
- 원본 사진(`data/raw/`)은 저장소에 넣지 않는다(`.gitignore`).

### 학습 사용에 대한 기록 (보너스 5)

train 분할의 구역 이미지를 검출 모델(`models/weld_frcnn.pt`) 미세조정에 사용했다. 데이터셋 페이지에는 아래 두
문구가 함께 있다.

- 데이터셋 페이지의 라이선스 표기: `Licence: CC BY 4.0`
- 페이지 맨 아래 문구: "All content on this site: Copyright © 2026 Elsevier inc, its licensors, and
  contributors. All rights are reserved, including those for text and data mining, AI training and similar
  technologies. For all open access content, the Creative Commons licensing terms apply."

맨 아래 문구는 사이트 콘텐츠 전반에 AI 학습 권리를 유보하지만, 마지막 문장이 오픈 액세스 콘텐츠에는
Creative Commons 조건이 적용된다고 밝히고 있고 이 데이터셋은 CC BY 4.0 으로 게시되어 있다. 이 저장소는 그 조건
(저작자 표시, 변경 표시)에 따라 사용했다. 이 해석은 제출자가 직접 페이지에서 다시 확인해야 한다.

## 3. 내려받은 날짜

2026-12-04 (`data/raw/`, 파일마다 API 가 주는 SHA-256 과 대조해 확인).

## 4. 사용한 파일과 건수

| 원본 폴더 | 사용 | 받은 파일 | 비고 |
| --- | --- | --- | --- |
| `test/` | 사용 | 이미지 90장 + `_annotations.coco.json` | 증강 없음. dev, eval, dry_run, invalid 의 원천. 남은 촬영본은 train |
| `train/train_fold_1/` | 사용 | 파일 이름 순 1,000건 (공개 목록이 보여 주는 범위) | train 의 원천. 변형본 위주 |
| `val/` | 사용 안 함 | 0 | 같은 조각의 변형본이 학습 폴더와 겹침 |

결함 유형은 `slag_inclusion`, `spatter`, `undercut` 세 가지다(원본 이름의 공백을 `_` 로 바꿈).

| 분할 | 촬영본 | 1차 검사 구역 | 결함 | 정상 | 조건 |
| --- | --- | --- | --- | --- | --- |
| dev | 20 (시험 폴더) | 78 | 36 | 42 | 조건마다 26 (결함 12, 정상 14) |
| eval | 20 (시험 폴더) | 78 | 36 | 42 | 조건마다 26 (결함 12, 정상 14) |
| dry_run | dev 촬영본에서 선택 | 8 | 4 | 4 | standard 4, low_light 2, glare 2 |
| train | 31 (dev, eval 촬영본 제외) | 549 | 249 | 300 | standard 274, low_light 137, glare 138 |
| invalid | dev 촬영본 | 누락 이미지, 범위 밖 바운딩 박스, 알 수 없는 조건, 중복 `inspection_id` 각 1건 | | | |

- 이미지 파일은 2차(재검) 이미지를 포함해 dev 130, eval 130, dry_run 12, train 549, invalid 3장이다.
- train 은 CPU 에서 16 에폭 학습이 20분 안팎에 끝나는 규모로 정했다(상한 결함 400, 정상 300).
  train 은 조건을 standard 2 : low_light 1 : glare 1 로 합성하고 재검 짝은 만들지 않는다.
  학습 명령이 train 촬영본의 15%(5개, 79구역)를 검증 데이터로 떼어 쓴다(`configs/train.yaml`).
- `data/prior/inspection_records.jsonl` 은 **제공 자료 견본**이다(앞선 미션의 팀 기록이 아님, 보너스 4).

## 5. 원본 대비 변경

| 변경 | 내용 |
| --- | --- |
| 그레이스케일 변환 | 640×640 컬러 조각을 8비트 그레이스케일로 변환. `(19595·R + 38470·G + 7471·B + 32768) >> 16` (ITU-R 601 가중) |
| 구역 자르기 | 조각에서 256×256 창을 32픽셀 간격으로 옮겨 후보를 만들고 seed 로 선택. 좌표는 조각 좌표에서 구역 왼쪽 위 좌표를 빼고 구역 안으로 자름 |
| 촬영 조건 합성 `low_light` | 모든 픽셀에 `(v*q+127)//255`, q 는 140~191 정수 |
| 촬영 조건 합성 `glare` | 구역 중앙부 타원(중심 x 96~160, y 104~152, 반경 24~48 × 8~20) 픽셀을 255 로 설정 |
| `standard` | 원 촬영 그대로 (그레이스케일과 자르기만) |
| 촬영본 단위 분할 | `.rf.` 앞 이름(증강 접두어 제거)이 같은 조각은 같은 촬영본으로 보고 분할 사이에 겹치지 않게 배정 |
| 변형 복제본 합침 | `.rf.` 뒤 해시가 같은 파일은 한 조각으로 보고 하나만 사용(증강 접두어 없는 파일 우선) |

### 분할 기준

- seed 는 20260824. 시험 폴더 촬영본 47개를 seed 로 섞어 dev 20, eval 20 으로 나누고 남은 7개는 train 에 넣는다.
- train 은 학습 폴더 조각 가운데 dev, eval 촬영본이 아닌 것만 쓴다. dry_run 은 dev 촬영본에서 고른다.
- 검증 명령의 `촬영본 겹침` 항목이 분할 사이 겹치는 촬영본 0개를 확인한다.

### 검사 영역과 구역 규칙 (`configs/weld_data.yaml` 의 `zones`)

검사 영역은 **용접부와 그 인접 표면이 보이는 곳**이다. 원본 조각에는 모재 바깥 배경만 찍힌 부분도 있어서,
정상 구역은 밝기 변화가 있는 창(표준편차 12 이상, 평균 기울기 6 이상)에서만 고른다. 이 두 값은 dev 촬영본에서
배경만 보이는 창을 눈으로 확인해 정한 값이며 용접부를 직접 찾아낸 것은 아니다.

| 규칙 | 값 | 이유 |
| --- | --- | --- |
| 결함 구역 | 넓이의 60% 이상이 구역 안에 있는 결함 상자가 하나 이상 | 결함이 거의 잘려 나간 구역을 결함으로 세지 않음 |
| 라벨에 넣는 상자 | 잘린 뒤 한 변 8픽셀 이상, 원래 넓이의 25% 이상 | 아주 작게 남은 조각은 위치 일치(IoU 0.3)를 판단할 수 없음 |
| 판단하기 어려워 제외하는 구역 | 결함 상자와 겹치지만 위 결함 조건에 못 미치는 구역 | 정상도 결함도 아닌 구역은 어느 쪽에도 넣지 않음 |
| 정상 구역 | 모든 결함 상자에서 8픽셀 이상 떨어짐 | 상자 경계 오차 여유 |
| 검사 영역 밖 제외 | 밝기 표준편차 12 미만 또는 평균 기울기 6 미만인 창 | 배경만 보이는 평평한 창 제외 |
| 조각당 구역 수 | 결함, 정상 각각 최대 3, 같은 조각 구역끼리 IoU 0.2 이하 | 한 조각에 표본이 몰리지 않게 함 |

구역마다 조각 파일 이름, 조각 안 좌표, q, 타원 값을 `data/weld/<split>/zone_sources.csv` 에 남긴다.
`data/weld/manifest.json` 에 규칙 버전, Python 과 라이브러리 버전, seed, 분할별 수량, 파일별 SHA-256 이 있어
같은 자리에서 다시 생성해 비교할 수 있다.

### 합성 조건이 흉내 내는 것

| 조건 | 흉내 내는 상황 | 흉내 내지 못하는 것 |
| --- | --- | --- |
| `low_light` | 조명이 약하거나 노출이 부족해 전체가 어둡고 대비가 줄어든 촬영 | 센서 노이즈 증가, 그림자처럼 부분만 어두운 경우 |
| `glare` | 금속 표면 정반사로 일부가 하얗게 날아간 촬영 | 번짐, 실제 반사의 불규칙한 모양과 위치(합성은 항상 구역 중앙부 타원) |

## 6. 알려진 한계

- **어노테이션과 겹치지 않는다는 조건은 정상을 보증하지 않는다.** 원본에 표시가 빠진 결함이 정상 구역에 들어
  있을 수 있다. dev 불일치 4건 가운데 2건(dev_w0021, dev_w0068)은 사진에서 슬래그가 보여 어노테이션 누락으로
  판단했다(`outputs/reconcile/trusted_source_decisions.csv`). 이 비율이면 dev, eval 의 정상 구역에도 누락이 더 있을 수 있다.
- 정상 구역의 검사 영역 판단은 밝기 통계에 의존한다. 용접부가 아닌 무늬 있는 모재가 정상 구역에 들어갈 수 있다.
- 합성 결과는 합성 조명 변화에 대한 민감도를 보는 것이며 현장 조명의 재현이 아니다.
- 원본은 균일 조명, 고정 거리(15cm)의 스마트폰 촬영 한 종류다. 다른 카메라, 거리, 강종에는 그대로 적용할 수 없다.
- 구역 수가 분할마다 78개(조건마다 결함 12개)라 지표 한 건의 차이가 재현율 0.083 에 해당한다.
- train 은 공개 목록의 앞 1,000건(변형본 위주)에서 만들어 촬영본 31개에 치우쳐 있다.
- 모의 검토 결과(`review_outcomes_<split>.csv`)는 어노테이션에서 구한 값이라 사람 검토의 오류를 담지 않는다.
- IoU 0.3 은 교육용 위치 일치 기준이며 산업 결함 허용 기준이 아니다.
