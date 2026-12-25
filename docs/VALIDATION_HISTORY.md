# 버전별 검증 기록

각 버전에서 잰 값을 그대로 보존합니다. 지금 버전의 값은 [README](../README.md#잰-성능)에 있습니다.

## 0.2.0 회귀 검증

```powershell
python scripts/benchmark_analysis.py --out out_benchmark/regression.json
python scripts/benchmark_analysis.py --stress-rows 6000 --out out_benchmark/stress.json
```

2026-10-13에 추가한 [한국어 자체 회귀 예제](../tests/fixtures/korean_analysis.json)에서 감정 분류는 수정 전 12/32에서 수정 후 32/32로 개선되었습니다. 교육·급여·시설의 세 주제에 긍정과 부정 표현을 섞은 24개 응답은 ARI 1.0으로 분리되며, 같은 코퍼스를 3회 반복해도 세 주제를 유지하고 건수는 복원합니다. **개발에 사용한 자체 예제이므로 외부 정확도나 일반화 성능을 의미하지 않습니다.** 별도의 실제 설문 라벨 자료는 `evaluate-sentiment`로 검증하세요.

문맥이 섞인 대화는 자동 분석이 완료되어도 품질 기준을 통과하지 못할 수 있습니다. 낮은 분리도나 재표본 안정성은 화면에서 검토 필요로 표시하며, 모델 이름만으로 분석 성공을 판정하지 않습니다. 최신 기능·검증 범위는 [0.2.1 변경 기록](RELEASE_0.2.1.md)에 정리합니다.

## 0.2.1 추가 문맥·무결성 검증

별도로 작성한 감정 문맥 40개는 19/40에서 40/40으로 개선했습니다. 인용·가정 등 8개 사례의 검토 표시도 2/8에서 8/8로 보완했습니다. 모두 개발에 사용한 회귀 사례이며 외부 정확도가 아닙니다.

반복 어휘가 적은 [24문장 토픽 진단 자료](../tests/fixtures/topic_paraphrases.json)에서는 로컬 E5를 사용해도 분석자가 붙인 넓은 주제와의 ARI가 약 0.504였습니다. 단어 기반 결과는 더 낮았습니다. 이 결과도 공개하여 쉬운 예제의 ARI 1.0을 일반 성능으로 오해하지 않도록 합니다.

```powershell
python scripts/benchmark_topic_diagnostics.py --local-embeddings --out out_benchmark/topic_diagnostics.json
python -m unittest discover -s tests -v
```

로컬 서버는 이 PC의 주소(`127.0.0.1`, `localhost`)로 온 요청만 받습니다. 다른 이름으로 접속해야 하면 `SURVEY_INSIGHT_ALLOWED_HOSTS`에 쉼표로 적습니다.

내려받는 보고서의 파일 이름은 프로젝트 이름과 분석한 날입니다. 보고서는 소수 집단 셀의 건수·비율·감정값을 함께 숨기고, 토픽 합계에서 빼면 숨긴 건수를 알 수 있는 줄은 다음으로 작은 집단도 숨깁니다. 감정 건수에 5건 미만인 칸이 있는 줄은 부정 의견의 대략 비중만 적습니다. 사용자 입력을 Excel 수식으로 실행하지 않습니다. 대표 의견과 편집 이력에도 개인정보 패턴 마스킹을 적용합니다. 감정 검토 건수·사유를 보고서에 보존하고, 문맥 검토가 필요한 토픽은 자동 대응 권고보다 원문 확인을 먼저 안내합니다. 기존 결과는 열 수 있지만 새 규칙의 감정·토픽 값을 얻으려면 다시 분석해야 합니다.

## 이전 버전의 샘플 점검 기록

아래 값은 0.1.0 당시 `sample_data/mock_survey_responses.csv`의 **구조적 smoke evaluation 기록**입니다. 0.2.0의 현재 실행값이 아닙니다. 2026-08-09에 Python 3.12, scikit-learn 1.9, seed 42와 외부 네트워크 비활성 조건으로 실행한 기록을 보존합니다.

```powershell
$env:SURVEY_INSIGHT_DISABLE_NETWORK='1'
python -m survey_insight.cli analyze `
  --input .\sample_data\mock_survey_responses.csv `
  --out .\out_evaluation `
  --seed 42
```

| 확인 항목 | 재현 결과 | 해석 범위 |
|---|---:|---|
| 입력 / 유효 자유응답 | 80 / 76 | 무응답 4건 제외 |
| 허용 토픽 수 | 4–10 | 표준 모드의 제품 정책 범위 |
| 생성 후보 | 31개 | KMeans 7, 계층 7, Frobenius NMF 5, KL-NMF 7, LDA 5 |
| 권장 후보 | Frobenius NMF, 5개 토픽 | 현재 후보군과 휴리스틱에서의 권장안 |
| 복합 평가값 | 0.584 | 같은 코퍼스 후보 사이의 비교값 |
| 가중치 시나리오 선정률 | 0.742 ± 0.0193 MCSE | 선언된 가중치 범위의 선택 민감도이며 정확도 확률이 아님 |
| Bootstrap 구조 관문 통과율 | 0.850 | 현재 배정에 조건부인 표본 구성 진단 |
| 80% 부분표본 재적합 ARI | 평균 0.243, 10–90백분위 0.146–0.370 | 현재 경고 기준 0.60보다 낮아 구조 검토 필요 |

KL-NMF 후보도 4–10개 토픽 범위에서 실제로 비교했지만 이 샘플에서는 선택되지 않았습니다. 이는 특정 엔진을 항상 “최고 모델”로 고정하지 않고 입력별로 후보를 비교한다는 뜻입니다. 반면 낮은 부분표본 ARI는 문서 일부가 달라지면 분할도 달라질 수 있음을 보여 줍니다. 따라서 NMF 5개 결과를 정답으로 간주하지 말고 더 단순한 후보, 키워드, 대표 응답을 함께 읽어 사람이 승인해야 합니다.

샘플은 합성 데이터이며 정답 토픽 라벨이 없습니다. 위 수치는 모델 정확도, 통계적 유의성 또는 다른 설문에서의 성능을 입증하지 않으며 라이브러리 버전·전처리·입력 변화에 따라 달라질 수 있습니다. 더 자세한 후보별 근거와 판정 순서는 [재현 가능한 판정 추적 예시](TRACEABLE_EXAMPLES.md)에 기록합니다.

## 0.1.x 화면

아래 이미지는 0.1.x에서 `sample_data/mock_survey_responses.csv`를 분석한 예시입니다. 0.2.0의 감정 분포와 응답별 근거 조회는 추가된 화면이므로 이 이미지에 포함되지 않습니다. 권장 토픽 수와 점수는 버전에 따라 바뀔 수 있습니다.

<table>
  <tr>
    <td width="50%"><img src="images/readme-01-app-column-profile.jpg" alt="컬럼 프로파일 화면" width="100%" /><br /><strong>컬럼 프로파일</strong><br />행·컬럼 수와 자유응답 후보를 확인합니다.</td>
    <td width="50%"><img src="images/readme-04-topic-recommendation.jpg" alt="토픽 권장안 화면" width="100%" /><br /><strong>토픽 권장안</strong><br />권장 토픽 수, 대안, 구조 관문과 휴리스틱 점수를 검토합니다.</td>
  </tr>
  <tr>
    <td width="50%"><img src="images/readme-05-priority-topics.jpg" alt="먼저 검토할 토픽 화면" width="100%" /><br /><strong>먼저 검토할 토픽</strong><br />비중·부정 표현·검토 우선도 신호를 함께 봅니다.</td>
    <td width="50%"><img src="images/readme-06-topic-table.jpg" alt="전체 토픽 표" width="100%" /><br /><strong>전체 토픽</strong><br />키워드, 감정 분포와 대표 의견을 비교합니다.</td>
  </tr>
</table>
