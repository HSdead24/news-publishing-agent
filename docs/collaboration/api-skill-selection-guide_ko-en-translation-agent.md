# API·스킬 선택 가이드: 한→영 교내 기사 번역 에이전트 (1차 초안 / 2차 검수)

> 작성일: 2026-12-03
> 대상: 한국어 대학 교내 기사를 영어로 번역하는 2단계 에이전트 (1차 초안 작성 → 2차 검수/베타리딩)
> 전제: 대학생 팀이라 예산이 제한적이므로, 가격 차이가 크면 테스트용과 최종 발표용 모델을 나눈다.
> **적용 환율: 1달러 = 1,326.2원** (2026-12-02 서울 외환시장 종가). 문서의 원화 금액은 모두 이 환율로 계산한 추정치다.

---

## 1. 결론 요약

| 단계 | 테스트용 | 최종 발표용 | 스킬 |
|---|---|---|---|
| 1차: 영어 초안 | GPT-6 Luna | GPT-6 Luna (그대로 유지) | `campus-news-ko-en-translation` |
| 2차: 검수(베타리딩) | Claude Haiku 5.5 | Claude Fable 5.2 (예산이 빠듯하면 Claude Opus 5.5) | `campus-news-beta-reading` |
| 기사 1건당 예상 비용 | 약 $0.005 (약 7원) | 약 $0.25 (약 337원) / Opus 사용 시 약 $0.13 (약 170원) | |

- **검수 모델은 테스트용과 최종용을 나누는 것이 맞다.** 기사 1건당 비용 차이가 약 50배다.
- 다만 절대 금액이 작아서, 최종 발표 때 최상위 모델(Fable 5.2)을 써도 부담이 크지 않다. 발표용 기사 30편 기준 약 $7.6(약 10,100원)이다.

### 비용 계산 가정 (기사 1편 기준)

| 호출 | 입력 토큰 | 출력 토큰 | 입력 구성 |
|---|---|---|---|
| 1차 초안 | 약 5,500 | 약 3,000 (추론 포함) | 스킬 + 용어집 + 원문 |
| 2차 검수 | 약 6,500 | 약 5,000 (추론 포함) | 스킬 + 용어집 + 원문 + 초안 |

기사 길이와 용어집 크기에 따라 실제 비용은 달라진다.

### 모델별 가격 (100만 토큰당, 표준 요금)

| 모델 | 입력 | 출력 | 기사 1건당 (해당 단계) |
|---|---|---|---|
| GPT-6 Luna | $0.10 (약 133원) | $0.50 (약 663원) | 초안 약 $0.002 (약 3원) |
| GPT-6.2 Sol | $2 (약 2,652원) | $10 (약 13,262원) | 초안 약 $0.041 (약 54원) |
| Claude Sonnet 5.5 | $2 (약 2,652원) | $10 (약 13,262원) | 초안 약 $0.041 (약 54원) / 검수 약 $0.063 (약 84원) |
| Claude Haiku 5.5 | $0.10 (약 133원) | $0.50 (약 663원) | 검수 약 $0.003 (약 4원) |
| Claude Opus 5.5 | $4 (약 5,305원) | $20 (약 26,524원) | 검수 약 $0.126 (약 167원) |
| Claude Fable 5.2 | $8 (약 10,610원) | $40 (약 53,048원) | 검수 약 $0.252 (약 334원) |
| Gemini 4 Neon | $3 (약 3,979원) | $15 (약 19,893원) | 검수 약 $0.095 (약 125원) |

※ Claude Haiku 5.5는 프롬프트 10만 토큰 이하 기준 가격이다. 그보다 길면 $0.50 / $2.50(약 663원 / 3,316원)으로 오른다.
※ 해외 결제 시 카드사 수수료(보통 1~2% 안팎)가 붙고, 실제 청구 환율은 결제일 기준이라 원화 금액은 조금 달라질 수 있다.

---

## 2. 1차 API (초안): GPT-6 Luna

### 추천 이유
- **한국어 원문 번역 성능 1위.** 한국어 대화를 영어·일본어·중국어로 옮기는 GEMBA-MQM 기반 벤치마크에서 GPT-6 Luna가 22개 시스템 중 1위였다(페널티 0.218, 낮을수록 좋음). 같은 벤치마크에서 Papago는 2.844, DeepL API는 3.974였다.
- **가격이 최저 수준이다.** 입력 $0.10(약 133원), 출력 $0.50(약 663원)(100만 토큰당)이다. 같은 OpenAI의 GPT-6.2 Sol($2/$10, 약 2,652원/13,262원)보다 20배 저렴하다.

### 최종 발표 때도 바꾸지 않는 이유
- 번역 품질에서 이미 1위인 모델이라, 상위 모델로 바꿔도 얻는 효과가 작다.
- 초안 모델이 바뀌면 검수 단계에 들어가는 입력의 성격도 바뀐다. 그러면 테스트 단계에서 얻은 결과를 신뢰하기 어려워진다.

### 주의할 점
- 위 벤치마크는 **뉴스 기사가 아니라 대화 문장**으로 측정했다.
- 기사 10편 정도로 **GPT-6 Luna와 Claude Sonnet 5.5**를 직접 비교해 보는 것을 권장한다. 영어 기사 문체(리드 구성, 헤드라인)에서 차이가 크면 Sonnet 5.5로 교체를 고려한다.

---

## 3. 2차 API (검수): 테스트 Haiku 5.5 → 최종 Fable 5.2

### 초안과 다른 회사 모델을 쓰는 이유
- LLM은 같은 계열 모델이 쓴 글을 후하게 평가하는 경향(self-preference bias)이 있다.
- **OpenAI 모델(Luna)이 쓴 초안을 Anthropic 모델(Claude)이 검수**하도록 교차 배치해서 이 편향을 피한다.

### 테스트용: Claude Haiku 5.5
- 가격이 Luna와 같은 수준($0.10 / $0.50, 약 133원 / 663원)이다. 프롬프트를 수백 번 고쳐 돌려도 몇 달러(수천 원)면 충분하다. 예: 500회 실행 시 약 $2.6(약 3,400원).
- 최종 모델과 같은 Claude 계열이라 테스트 때 다듬은 검수 프롬프트가 최종 모델에서도 비교적 비슷하게 동작한다.

### 최종 발표용: Claude Fable 5.2
- Artificial Analysis 종합 지능 지표에서 1위다 (Fable 5.2 65, GPT-6.2 Astra 62, Gemini 4 Neon 61).
- 검수는 원문과 대조해서 미묘한 오역과 누락을 찾아내는 **판단 작업**이다. 상위 모델을 쓴 효과가 가장 크게 나는 단계다.

### 예산 대안: Claude Opus 5.5
- 가격이 Fable 5.2의 절반($4 / $20, 약 5,305원 / 26,524원)이다.
- 발표용 기사 30편 기준: Fable 약 $7.6(약 10,100원), Opus 약 $3.8(약 5,100원).

---

## 4. 단계별 스킬 추천

### 1차: `campus-news-ko-en-translation`
- 교내 기사에서 자주 틀리는 부분을 규칙으로 고정한다.
  - 인명·직함 표기 (성-이름 순, 첫 등장 후에는 성만 표기)
  - 상대 날짜 변환 ("지난 3일" → 기사 작성일 기준 "on Dec. 3")
  - 만/억 단위 재계산
  - 학교 공식 영문 명칭 (용어집 우선, 없으면 추측하지 않고 표시)
  - 영어 기사 문체 (리드 구성, 과거 시제, 인용 동사 `said`)
- 확신이 없는 지점은 `translator_notes`에 기록해 2차로 넘긴다.
- **추천 이유**: 값싼 모델이 모르는 것을 추측으로 채우지 않고 표시만 하도록 만든다. 어려운 판단은 2차의 상위 모델에게 맡기는 역할 분담 구조다.

### 2차: `campus-news-beta-reading`
- 원문과 번역을 1:1로 대조해 오류를 MQM 방식으로 분류한다.
  - 유형: accuracy / terminology / fluency / style / locale
  - 심각도: critical / major / minor
- 결과로 `publish / revise / needs_human` 판정과 수정본(`revised_text`)을 JSON으로 낸다.
- 문제가 없는 문장을 취향에 따라 고치지 못하게 막는 규칙이 들어 있다.
- **추천 이유**
  - 수정본까지 함께 내므로 **API 2번 호출만으로 번역 → 검수 → 수정이 끝난다.**
  - 결과가 JSON이라 "critical 오류 개수", "verdict 분포" 같은 지표를 **발표 자료에 바로 쓸 수 있다.**

### 공통: 용어집(glossary)
- 두 스킬 모두 용어집을 입력으로 받는다.
- **품질에 가장 크게 영향을 주는 것은 모델보다 용어집이다.** 학과, 단과대, 건물, 부서, 행사의 공식 영문 명칭과 자주 나오는 인물의 영문 표기를 학교 영문 홈페이지 기준으로 정리해 두자.
- 매체 스타일 가이드(학생 소개 방식, `Professor`와 `Prof.` 구분 등)가 있다면 `style_notes`에 넣는다.

### API 적용 방법
- 각 스킬 본문 → 해당 호출의 **system prompt**
- 원문, 기사 작성일, 용어집(+ 2차는 초안) → **user message**

---

## 5. 비용을 더 줄이는 방법

1. **프롬프트 캐싱**: 스킬과 용어집은 매 호출마다 같은 내용이므로 캐시한다. Fable 5.2의 캐시 적중 가격은 100만 토큰당 $0.20(약 265원)으로, 기본 입력가 $8(약 10,610원)의 2.5% 수준이다.
2. **배치 처리**: 실시간 응답이 필요 없는 테스트는 배치로 돌린다.
   - OpenAI 백그라운드 요청: 2시간 완료 기준 30%, 8시간 완료 기준 40% 할인
   - Claude Batch API: 요금 50% 할인
3. **모델 전환 시점**: **발표 1~2주 전**에 최종 조합(Luna + Fable 5.2)으로 바꾸고 기사 10~20편으로 재검증한다. Haiku에서 다듬은 프롬프트가 Fable에서는 더 엄격하게(지적이 많게) 동작할 수 있어서, verdict 기준을 한 번 조정해야 할 수 있다.

---

## 6. 권장 진행 순서

1. 학교 공식 영문 명칭으로 용어집 작성
2. 실제 교내 기사 50~100문장(10편 내외)으로 평가 세트 구성
3. 테스트 조합(Luna + Haiku 5.5)으로 두 스킬 프롬프트 반복 개선
4. (선택) 초안 모델 비교: Luna vs Sonnet 5.5
5. 발표 1~2주 전 최종 조합(Luna + Fable 5.2 또는 Opus 5.5)으로 전환 후 재검증
6. 검수 JSON 결과로 오류 통계를 만들어 발표 자료에 활용

---

## 참고 자료

- 원/달러 환율 1,326.2원 (2026-12-02 종가): https://www.mt.co.kr/economy/2026/12/02/2026120215362150011

- Korean Multi-turn Context Translation Benchmark (GPT-6 Luna 1위): https://github.com/kapitalismho/korean-llm-context-translation-benchmark
- Intento, 영→한 번역 평가 (번역 + LQA + 수정 3단계 구조): https://inten.to/state-of-translation-automation/languages/english-to-korean-translation.html
- GPT-6 Sol / Luna 가격: https://www.requesty.ai/blog/gpt-6-sol-luna-pricing-release-api
- GPT-6.2 Sol 가격: https://www.aipricing.guru/models/gpt-6-2-sol/
- OpenAI 백그라운드 요청 할인: https://developers.openai.com/api/docs/pricing
- Claude Haiku 5.5 가격: https://techenclave.com/news/items/claude-haiku-5-5-launches-with-0-10-input-pricing-for-shorter-prompts
- Claude 모델 가격 (Fable 5.2, Opus 5.5, Sonnet 5.5): https://poyo.ai/hub/claude-api-pricing-2026
- Claude 캐시 가격: https://platform.claude.com/docs/en/about-claude/pricing
- Claude Sonnet 5.5 Batch 가격: https://apidog.com/blog/claude-sonnet-5-5-pricing/
- Gemini 4 Neon 가격: https://www.atlascloud.ai/blog/tips/best-ai-model-for-coding
- Artificial Analysis 지능 지표 비교 (Fable 5.2 / GPT-6.2 Astra / Gemini 4 Neon): https://spinflow.ai/blog/gpt-6-2-astra-vs-gemini-4-neon-vs-claude-fable-5-2
