# AI Survey Insight

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://github.com/koul777/AI-Survey-Insight/actions/workflows/test.yml/badge.svg)](https://github.com/koul777/AI-Survey-Insight/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

한국어 설문의 자유응답을 내 컴퓨터에서 주제별로 묶고, 감정을 표시하고, Excel, Word, PowerPoint 보고서로 만드는 도구입니다.

![토픽 권장안 화면. 응답 76건을 7개 토픽으로 나눈 안과 6개, 8개 대안, 감정 분포가 보인다](docs/images/app-recommendation.jpg)

지어낸 샘플 설문을 의미 모델과 함께 분석한 화면입니다. 품질 기준에 못 미치면 화면이 "확정 사용 금지 · 재검토 필요"라고 알립니다.

## 누가 언제 쓰나

직원 의견조사, 교육 만족도 조사처럼 주관식 답이 수십에서 수천 건 쌓인 인사, 교육, 조사 담당자를 위해 만들었습니다.

- 응답을 어떤 주제로 나눌지 초안이 필요할 때
- 부서나 직급마다 어떤 의견이 많은지 볼 때
- 의견을 묶은 표와 보고서 초안이 필요할 때

결과는 담당자가 원문과 함께 읽고 고칠 초안입니다. 채용, 평가, 징계 같은 결정의 근거로 단독 사용하지 마세요.

## 3분 안에 켜 보기

파이썬 3.11 이상이 필요합니다. 저장소를 내려받은 폴더에서 실행합니다. 첫 설치는 내려받는 패키지가 많아 더 걸릴 수 있습니다.

```bash
python -m pip install -e .
python -m uvicorn survey_insight.api:app --host 127.0.0.1 --port 8001
```

1. 브라우저에서 `http://127.0.0.1:8001`을 엽니다.
2. `sample_data/mock_survey_responses.csv`를 고르고 `업로드`를 누릅니다.
3. 자유응답 열이 맞는지 보고 `분석 실행`을 누릅니다.
4. `토픽 권장안`과 `분석 결과` 탭을 읽고, 필요하면 `Excel 생성`을 누릅니다.

윈도우에서는 `start_app.bat`이나 `start_app.ps1`로도 켤 수 있습니다.

### 의미 모델 켜기

낱말이 달라도 뜻이 가까운 응답을 묶으려면 한 번만 내려받습니다(약 490MB). 모델 파일만 받고 설문 응답은 보내지 않습니다. 아래 표에서 보듯 묶는 결과가 나아지므로 켜는 것을 권합니다.

```bash
python -m survey_insight.cli setup-local-model
```

설치 뒤 화면에서 `로컬 의미 모델 함께 비교`를 고릅니다.

## 할 수 있는 일

![분석 결과 화면. 토픽마다 건수, 감정, 해석, 대표 의견이 카드로 나온다](docs/images/app-topics.jpg)

- CSV, Excel, 텍스트, 카카오톡 대화를 읽고 자유응답 열과 집단 열을 찾아 줍니다.
- 토픽 수가 다른 여러 안을 비교해 하나를 권하고 대안을 함께 보여 줍니다.
- 토픽 이름을 바꾸고, 합치고, 잘못 묶인 응답을 옮길 수 있습니다. 고친 기록이 남습니다.
- 응답마다 긍정, 부정, 혼합, 중립, 판단 못함을 표시하고 근거가 된 낱말을 보여 줍니다.
- 부서, 직급별 토픽 건수표를 만듭니다. 5건 미만인 집단은 숨깁니다.

### 예: 샘플 설문 80건

입력은 이런 줄입니다.

```text
R001,개발팀,대리,개발,3-5년,하이브리드,2026-06-01,평가 기준이 더 명확했으면 좋겠습니다 같은 업무를 해도 평가자마다 판단이 달라 불안합니다
R003,운영팀,사원,운영,1-2년,교대,2026-06-01,야근이 특정 인원에게 반복되는 느낌입니다 업무량 배분을 다시 봐야 합니다
```

아래 명령은 `out` 폴더에 Excel, Word, PowerPoint 보고서를 만듭니다. 의미 모델 없이 돌리면 무응답 4건을 뺀 76건이 8개 토픽으로 나뉘고, 가장 큰 토픽은 `문의, 고객, 시스템, 기능`(15건)입니다.

```bash
python -m survey_insight.cli analyze --input sample_data/mock_survey_responses.csv --out out --seed 42
```

내장 예제로 보고서만 먼저 보려면 다음 명령을 씁니다(윈도우 PowerShell).

```powershell
python -m survey_insight.cli demo --out .\out --seed 42
```

`out` 폴더의 `analysis_package.json`에는 응답 원문이 들어 있습니다. 확인 없이 공유하지 마세요.

## 잰 성능

2026-12-25에 맥스튜디오(M5 Max), 파이썬 3.12.16, kiwipiepy 0.24.1, scikit-learn 1.10.0에서 쟀습니다. 고치기 전은 커밋 `1e001b0`입니다. 자료는 모두 지어낸 문장이라 실제 설문의 정확도와 다를 수 있습니다.

토픽은 만든 사람이 붙인 주제와 얼마나 같게 묶였는지(ARI, 1이면 똑같고 0이면 우연 수준)로 봤습니다.

| 자료 | 의미 모델 | 고치기 전 | 지금 |
| --- | --- | ---: | ---: |
| 채용 절차 의견 62문장, 새로 지음 | 끔 | 0.226 | 0.226 |
| 채용 절차 의견 62문장, 새로 지음 | 켬 | 0.226 | 0.384 |
| 사무 행정 의견 54문장, 새로 지음 | 끔 | 0.388 | 0.388 |
| 사무 행정 의견 54문장, 새로 지음 | 켬 | 0.388 | 0.542 |
| 낱말이 잘 안 겹치는 24문장, 개발에 씀 | 끔 | -0.032 | 0.012 |
| 낱말이 잘 안 겹치는 24문장, 개발에 씀 | 켬 | 0.504 | 1.000 |

감정은 다른 AI가 짓고 답을 붙인 100문장에서 맞힌 수로 봤습니다. 고치는 동안 문장은 열지 않았지만 맞힌 수는 라운드마다 봤습니다.

| 문장 | 고치기 전 | 지금 |
| --- | ---: | ---: |
| 전체 100 | 30 | 49 |
| 긍정 25 | 6 | 13 |
| 부정 40 | 3 | 13 |
| 혼합 15 | 1 | 4 |
| 중립 20 | 20 | 19 |

부정 응답의 3분의 2를 놓칩니다. 감정 표시는 먼저 읽을 응답을 고르는 데만 쓰고, 불만 건수로 세지 마세요. 샘플 80건을 의미 모델 없이 분석하고 보고서까지 만드는 시간은 9~12초에서 8~10초로, 차이라고 하기 어렵습니다.

```bash
python scripts/benchmark_topic_diagnostics.py --local-embeddings
python -m survey_insight.cli evaluate-sentiment --input tests/fixtures/sentiment_unseen.csv --text-column text --label-column label --out out_benchmark/sentiment.json
```

형태소 분석기 버전에 따라 값이 조금 달라집니다. 앞선 버전의 기록은 [버전별 검증 기록](docs/VALIDATION_HISTORY.md)에 있습니다.

## 자료와 개인정보

- 기본 분석은 응답을 밖으로 보내지 않습니다. OpenAI, Gemini, Claude 같은 외부 AI를 직접 고를 때만 가린 응답이 그 회사로 갑니다. 보내기 전에 화면이 확인을 받습니다.
- 올린 원본과 분석 결과는 내 컴퓨터의 `out/app.db`에 저장됩니다. `분석 이력` 탭에서 지울 수 있고, 내려받은 보고서는 따로 지워야 합니다.
- 이메일, 전화번호, 주민등록번호, 계좌번호, 사번 등은 정해 둔 모양에 맞으면 가립니다. **사람 이름은 가리지 않습니다.**
- API 키는 저장하지 않습니다.

자세한 내용은 [사용 안내](docs/GUIDE.md#개인정보데이터-저장-정책)와 [SECURITY.md](SECURITY.md)에 있습니다.

## 알려진 한계

- 의미 모델 없이는 문장이 자연스러울수록 주제가 섞입니다. 켜도 잘못 묶인 응답이 남으니 응답 목록을 보고 옮기세요.
- 권장 토픽 수는 정답이 아니라 여러 점수를 합친 추천입니다.
- 응답이 수십 건이면 몇 건만 바뀌어도 묶음이 달라집니다.
- 카카오톡 대화는 사람 수가 아니라 대화 구간 수로 셉니다.
- 감정 낱말이 없는 응답은 `판단 못함`으로 나옵니다. 불만이 없다는 뜻이 아닙니다.

## 시험 돌리기

```bash
python -m pip install -e ".[test]"
python -m unittest discover -s tests -v
python -m compileall survey_insight tests
```

외부 AI를 부르지 않습니다. GitHub Actions에서도 파이썬 3.11과 3.12로 같은 시험을 돌립니다.

## 더 볼 것

- [사용 안내](docs/GUIDE.md): 기능 전체, 설정, 외부 AI, API, 프로젝트 구조
- [분석 방법론](docs/METHODOLOGY.md), [평가 문서](docs/EVALUATION.md), [판정 추적 예시](docs/TRACEABLE_EXAMPLES.md)
- [책임 있는 AI 운영 점검표](docs/RESPONSIBLE_AI_CHECKLIST.md)
- [변경 기록](CHANGELOG.md), [0.2.1 변경과 검증 범위](docs/RELEASE_0.2.1.md), [v0.2.1 내려받기](https://github.com/koul777/AI-Survey-Insight/releases/tag/v0.2.1)
- [업데이트 방향](docs/ROADMAP.md), [기여 안내](CONTRIBUTING.md)

v0.2.1 내려받기 파일에는 위 표의 "지금" 수정이 들어 있지 않습니다. 소스로 설치하면 쓸 수 있습니다.

## 라이선스

소스 코드는 [MIT License](LICENSE)로 배포합니다. 외부 라이브러리와 사용자가 선택한 AI provider에는 각각의 라이선스·약관이 적용됩니다.

이 프로젝트는 HR 의사결정을 자동화하거나 법률·노무·보안 자문을 제공하지 않습니다. 채용, 평가, 보상, 징계, 구조조정 등 개인에게 중대한 영향을 주는 결정의 단독 근거로 사용하지 마세요. 토픽 라벨, 대표 의견, 감정 신호, 그룹 차이는 편향·표본 크기·문맥 손실의 영향을 받으므로 원자료와 조직 맥락을 아는 사람이 검토하고 이의를 제기하거나 수정할 절차를 마련해야 합니다.
