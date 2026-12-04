# 데이터 카드

## 출처와 라이선스

| 항목 | 값 |
| --- | --- |
| 데이터셋 | Annotated Image Dataset for Shielded Metal Arc Welding (SMAW) Surface Defect Detection |
| 배포처 | Mendeley Data, DOI `10.17632/f7j76vz53p.1` (version 1) |
| 라이선스 | CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/) |
| 관련 논문 | Mustajib et al., "Deep learning-based detection transformer (DETR) for defect identification in shielded metal arc welding plate joints," Welding International, 2026, doi: 10.1080/09507116.2026.2708882 |

- 인용: 위 데이터셋 이름, 저작자(Mendeley Data 게시 기여자), DOI, 라이선스를 함께 적는다.
- 변경 표시: 이 저장소의 `data/weld/` 는 원본을 아래 '원본 대비 변경'대로 가공한 2차 자료이며
  원 저작자가 이 가공이나 결과를 보증하지 않는다.
- 원본 사진(`data/raw/`)은 저장소에 넣지 않는다. `python -m weld_data.fetch --config configs/weld_data.yaml` 로 받는다.

## 사용 범위

| 폴더 | 사용 | 비고 |
| --- | --- | --- |
| `test/` | 사용 (90장, 증강 없음) | dev, eval, dry_run, invalid 의 원천. 남은 촬영본은 train |
| `train/train_fold_1/` | 사용 (파일 이름 순 1,000건 범위) | train 의 원천. 변형본 위주 |
| `val/` | 사용 안 함 | 같은 조각의 변형본이 학습 폴더와 겹침 |

결함 유형은 `slag_inclusion`, `spatter`, `undercut` 세 가지다(원본 이름의 공백을 `_` 로 바꿈).

## 원본 대비 변경

| 변경 | 내용 |
| --- | --- |
| 그레이스케일 변환 | 640×640 RGB 조각을 8비트 그레이스케일(L)로 변환 |
| 구역 자르기 | 조각에서 256×256 창을 32픽셀 간격으로 옮겨 후보를 만들고 seed 로 선택. 좌표는 조각 좌표에서 구역 왼쪽 위 좌표를 빼고 구역 안으로 자름 |
| 촬영 조건 합성 `low_light` | 모든 픽셀에 `(v*q+127)//255`, q 는 140~191 정수. 밝기와 대비가 낮아진 상태를 시뮬레이션 |
| 촬영 조건 합성 `glare` | 구역 중앙부 타원(중심 x 96~160, y 104~152, 반경 24~48 × 8~20) 픽셀을 255 로 설정. 국소 포화를 시뮬레이션 |
| `standard` | 원 촬영 그대로 (그레이스케일과 자르기만) |
| 촬영본 단위 분할 | `.rf.` 앞 이름(증강 접두어 제거)이 같은 조각은 같은 촬영본으로 보고 분할 사이에 겹치지 않게 배정 |
| 변형 복제본 합침 | `.rf.` 뒤 해시가 같은 파일은 한 조각으로 보고 하나만 사용(증강 접두어 없는 파일 우선) |

- 합성 결과는 합성 조명 변화에 대한 민감도를 보는 것이며 현장 조명의 재현이 아니다.
- 원본은 균일 조명, 고정 거리의 스마트폰 촬영이라 흐림과 거리 변화는 합성하지 않았다.
- q, 타원 값, 구역 위치는 `data/weld/<split>/zone_sources.csv` 에 구역마다 기록한다.

## 구역 규칙 (`configs/weld_data.yaml` 의 `zones`)

| 규칙 | 값 | 이유 |
| --- | --- | --- |
| 결함 구역 | 넓이의 60% 이상이 구역 안에 있는 결함 상자가 하나 이상 | 결함이 거의 잘려 나간 구역을 결함으로 세지 않음 |
| 라벨에 넣는 상자 | 잘린 뒤 한 변 8픽셀 이상, 원래 넓이의 25% 이상 | 아주 작게 남은 조각은 위치 일치(IoU 0.3)를 판단할 수 없음 |
| 제외 구역 | 결함 상자와 겹치지만 위 결함 조건에 못 미치는 구역 | 정상도 결함도 아닌 애매한 구역은 어느 쪽에도 넣지 않음 |
| 정상 구역 | 모든 결함 상자에서 8픽셀 이상 떨어짐 | 상자 경계 오차 여유 |
| 정상 구역 제외 | 밝기 표준편차 12 미만 또는 평균 기울기 6 미만 | 배경만 보이는 평평한 창 제외 |
| 조각당 구역 수 | 결함, 정상 각각 최대 3, 같은 조각 구역끼리 IoU 0.2 이하 | 한 조각에 표본이 몰리지 않게 함 |

결함 어노테이션과 겹치지 않는다는 조건은 정상을 보증하지 않는다. 어노테이션 누락이 의심되는 구역은
불일치 수집(`weld_reconcile`)에서 `annotation_possibly_missing` 유형으로 드러난다.

## 분할

| 분할 | 촬영본 | 1차 검사 구역 | 결함 | 정상 | 조건 |
| --- | --- | --- | --- | --- | --- |
| dev | 20 (시험 폴더) | 78 | 36 | 42 | 조건마다 26 (결함 12, 정상 14) |
| eval | 20 (시험 폴더) | 78 | 36 | 42 | 조건마다 26 (결함 12, 정상 14) |
| dry_run | dev 촬영본에서 선택 | 8 | 4 | 4 | standard 4, low_light 2, glare 2 |
| train | 18 (dev, eval 촬영본 제외) | 262 | 99 | 163 | standard 130, low_light 66, glare 66 |
| invalid | dev 촬영본 | 누락 이미지, 범위 밖 바운딩 박스, 알 수 없는 조건, 중복 `inspection_id` 각 1건 | | | |

- seed 는 20260824. 시험 폴더 촬영본 47개를 seed 로 섞어 dev 20, eval 20 으로 나누고 남은 7개는 train 에 넣는다.
- train 수량은 이 저장소를 만들 때 내려받은 학습 폴더 파일(일부)에서 나온 값이다. 학습 폴더를 다 받고
  다시 생성하면 늘어나며(상한 결함 400, 정상 300), 그때 이 표와 `manifest.json` 을 갱신한다.
- train 은 조건을 standard 2 : low_light 1 : glare 1 로 합성하고 재검 짝은 만들지 않는다.
- `low_light`, `glare` 구역은 같은 구역의 `standard` 이미지를 2차(재검) 이미지로 짝짓는다.
- 모의 검토 결과(`review_outcomes_<split>.csv`)는 어노테이션에서 구한 값이다.

## 보너스 과제 4 기록

`data/prior/inspection_records.jsonl` 은 **제공 자료 견본**이다(앞선 미션의 팀 기록이 아님).
