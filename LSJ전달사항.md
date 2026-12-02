# LSJ 전달사항 (GY → LSJ)

LSJ가 **가장 먼저 읽는 문서**입니다. 담당자 웹앱·Electron 창을 만들 때 필요한 것만 모았습니다.
파일별 안내는 [문서안내.md](문서안내.md), 개별 결정의 이유와 이력은 [합의사항.md](합의사항.md), 주소 목록은 [docs/api.md](docs/api.md)입니다.
(마지막 갱신: 2026-12-03 GY)

## 0. 5분 만에 시작하기

```powershell
git checkout GY                          # GY 브랜치(서버 코드)를 받는다
pip install -r requirements.txt
copy .env.example .env                   # 그리고 .env에 API_MODE=sample 한 줄 추가
python -m api                            # http://127.0.0.1:8000  (같은 주소의 /docs에서 모든 요청을 시험해 볼 수 있음)
```

- `API_MODE=sample`이면 **API 키 없이** `contracts/`의 샘플 응답으로 화면을 만들 수 있습니다. 번역 진행 상태도 진짜처럼 몇 초에 걸쳐 바뀝니다.
- 샘플 기사: `551975`(번역 전), `551959`(교정 끝), `551958`(게시됨), 초안은 `551968`(확인 항목 없음)이 처음부터 있고 나머지는 번역을 시작하면 생깁니다(확인 항목 있음).
- 실패 화면 시험: 요청 헤더 `X-Sample-Scenario: fail`(번역), `photo_only_fail` / `unknown`(게시).
- ⚠️ **시연 영상·제출물은 반드시 `API_MODE=live`**(기본값)로 만드세요. 모든 응답의 `X-GY-Mode` 헤더로 지금 모드를 알 수 있습니다(→ 아래 필수 기능 12).

## 1. 웹앱에 꼭 필요한 기능 (★ 필수)

서버가 해 주지 **않는** 일이고, 빠지면 평가 조건(AI의 임의 확정 금지, 게시 정확성, 안정성, 담당자 사용성)이나 데이터 안전이 깨지는 것들입니다.

| # | 필수 기능 | 서버 호출 | 화면에서 해야 할 일 | 빠지면 |
| --- | --- | --- | --- | --- |
| 1 | **기간·게시판 선택 → 기사 목록** | `GET /articles?from&to&board` | 시작일·종료일(년·월·일, 양끝 포함, **최대 31일**)과 게시판(news/people/research) 선택. 목록 행에 `status`, `confirm_count` 표시 | 시작 자체가 안 됨 |
| 2 | **번역 시작과 진행 표시** | `POST /articles/{id}/translate` → `GET /jobs/{job_id}` (1~2초마다) | `step`(collect→translate→proofread→assemble)과 `message`를 진행 표시에 사용. 사진이 많은 기사는 `collect`가 **수 분**(큰 사진 80초 사례) 걸릴 수 있음. 실패하면 `error.message`를 그대로 표시 | 담당자가 멈춘 줄 알고 중복 요청 |
| 3 | **원문·영문 대조 편집(HTML 보존)** | `GET /articles/{id}/draft` | `body_ko`와 `body_en`을 나란히 표시·편집. **`<figure data-photo-id data-link><img><figcaption>` 구조와 `data-link` 속성, `<mark data-confirm-id>`를 편집기가 지우지 않아야 함**(합의사항 9-10). 원문의 제목·`※` 줄도 숨기지 않음 | 사진·캡션·링크가 게시글에서 사라짐 |
| 4 | **확인 항목 처리(AI 임의 확정 금지)** | 초안의 `confirm_items` | ① `label`을 그대로 표시(**`reason` 코드는 화면에 내지 않음**) ② 본문·**제목**(`title_en`에도 `<mark>`가 들어갈 수 있음, 6-8)의 `<mark data-confirm-id="cN">`와 항목을 연결 ③ `candidates`·`source_url`("출처 보기" 링크) 보여 줌 ④ 담당자가 영문명을 확정하면 **`mark`를 벗기고 목록에서 뺌** ⑤ **모든 항목이 해소되기 전에는 승인 불가** | 확인 안 된 명칭이 게시됨(평가 조건 위반). 서버도 `<mark>`가 남은 승인본은 거부하지만 담당자에게는 원인이 늦게 보임 |
| 5 | **확인한 명칭 저장 요청** | `POST /confirmed-terms` | 담당자가 항목을 확정할 때 `{"term_ko","en","article_id"}`를 보냄. 이후 같은 이름은 다시 묻지 않음 | 같은 이름을 기사마다 다시 확인해야 함(담당자 부담↑) |
| 6 | **교정 실패 안내와 "교정 다시"** | 초안의 `proofread`·`notices`, `POST /articles/{id}/translate?redo_proofread=true` | `proofread == "failed"`이면 `notices`를 초안 **상단에 눈에 띄게** 표시(1차 번역만 반영된 상태)하고 "교정 다시" 버튼을 둠. 누르면 번역 진행 흐름(2번)을 다시 탐 | 교정이 안 된 초안을 교정된 것으로 믿고 승인 |
| 7 | **승인본 저장(웹앱 책임)** | (서버는 보관하지 않음, 8-9) | 담당자가 승인한 제목·본문·사진을 **웹앱이 저장**. 승인할 때마다 `version`을 **올림**. 게시 전에 수정하면 재승인 | 재시도·갱신 때 보낼 승인본이 없음 |
| 8 | **게시와 결과 표시** | `POST /articles/{id}/publish`(승인본 JSON), `GET /articles/{id}/publish-result` | `status`가 `success`(기사 `post_url` 표시) / `failed`(`failed_stage`·`error` 표시 + **"게시 재시도"**) / `unknown`(재시도하면 서버가 글이 있는지 먼저 확인). **실패해도 HTTP 200**이므로 `status`를 봐야 함. 재시도는 **같은 요청을 다시 보내면 됨**. 버튼 **중복 클릭 방지** 권장 | 실패를 성공으로 오인, 글이 두 번 만들어질 위험(서버가 막지만 화면 혼란) |
| 9 | **승인본의 `photos`는 초안 값 그대로** | 승인본의 `photos[].local_path` | 초안이 준 `photos`를 **수정 없이** 승인본에 넣음(보안: `data/` 아래 이미지 외에는 서버가 거부) | `media_upload` 실패 |
| 10 | **용어표 갱신 화면** | `POST /glossary/preview`(xlsx 업로드) → `POST /glossary/apply` → `POST /glossary/rollback`, `GET /glossary`, `GET /glossary/history` | 파일 선택 → **변경 내역(추가·변경·삭제) 미리보기** → 적용. 적용은 이후 번역부터(이미 만든 초안은 그대로). 이력과 되돌리기. `GET /health`의 `glossary.error`가 있으면 안내 | DESIGN.md의 요구 기능 누락 |
| 11 | **확인된 명칭 목록 화면** | `GET /confirmed-terms`, `POST`(수정), `DELETE /confirmed-terms?term_ko=` | 용어표 화면 안에서 조회·수정·삭제(DESIGN.md "확인한 명칭의 재사용") | 잘못 저장된 명칭을 고칠 방법이 없음 |
| 12 | **샘플 모드 경고 표시** | 응답 헤더 `X-GY-Mode`, `GET /health`의 `mode` | `sample`이면 화면 상단에 눈에 띄는 띠를 표시 | 샘플 데이터로 시연 영상을 찍는 사고 |
| 13 | **오류 문구와 서버 연결 안내** | 오류 `{"error": {"kind","message"}}` | `message`를 **그대로** 담당자에게 보여줌(담당자용 문장). 서버가 꺼져 있을 때의 안내("서버를 켜 주세요")도 웹앱이 만듦 | "알 수 없는 오류"로 끝남(안정성·사용성 항목) |
| 14 | **플로팅 창 집계** | `GET /stats/today`, `GET /watch/new` | 오늘 날짜(KST), 새 국문 기사(`new_articles`), 검토 대기(`review_pending`), 오늘 게시 완료(`published_today`), 게시 실패(`publish_failed`)와 "기사 보기"·"검토하기" 링크. 목록·집계의 "확인 필요 (N)"는 `needs_confirmation` | DESIGN.md의 제출 범위 |

### 선택 (있으면 좋음)

- 서버의 확인 항목 개수(`confirm_count`)는 **초안이 만들어질 때의 값**입니다. 담당자가 해결한 항목은 웹앱이 빼고 보여 주세요.
- 목록에서 이미 게시된 기사는 `status: published`로 표시해 다시 번역하지 않도록 안내.
- 감시(`WATCH_ENABLED`)는 서버가 10분마다 자동으로 돌립니다. 지금 확인하는 버튼은 `POST /watch/run`.
- 미리보기는 `body_en`의 `img src`(서강대 주소)로 사진을 볼 수 있고, 게시는 서버가 받아 둔 파일을 올립니다.

## 2. 화면 흐름과 서버 호출 한눈에

```
[목록]  GET /articles ──▶ (기사 선택) ──▶ POST /articles/{id}/translate ──▶ GET /jobs/{id} 반복
                                                                              │ succeeded
[검토]  GET /articles/{id}/draft ◀────────────────────────────────────────────┘
          · notices(교정 실패) → "교정 다시" = POST …/translate?redo_proofread=true
          · confirm_items 확정 → POST /confirmed-terms  (+ mark 제거)
          · 편집 → (웹앱이 저장)
[미리보기] → "승인 및 게시": 웹앱이 승인본(version↑) 저장 ──▶ POST /articles/{id}/publish
[결과]  success: post_url 표시 / failed·unknown: failed_stage·error + "게시 재시도"(같은 요청 다시)
[보조]  용어표 갱신: preview → apply (→ rollback)   ·   플로팅 창: GET /stats/today
```

## 3. LSJ가 먼저 답해 줄 항목

답이 없으면 **GY 임시 결정**대로 진행합니다. 번호는 [합의사항.md](합의사항.md)의 항목 번호입니다.

| # | 질문 | GY 임시 결정 | 답에 따라 달라지는 것 |
| --- | --- | --- | --- |
| 9-4 (2-14) | 확인 표시를 어디까지 할까? | 서강대 조직·외부 기관 모두 **공식 영문명이 불확실한 것만**. 사람 이름·학위·직책·장소는 제외(사용자 결정, LSJ와 상의 필요) | 확인 항목 수 = 담당자 부담 |
| 6-8 | 제목 입력창이 HTML(`<mark>`)을 다룰 수 있나? | `title_en`에 확인 표시가 있을 때만 `<mark>`가 든 HTML 문자열 | 제목 확정 때 `mark` 제거 방식 |
| 7-4 | 승인본을 고쳐 다시 게시하면? | **같은 글을 갱신**(새 글 아님) | 게시 결과 문구 |
| 8-5 (2-6) | 처리 상태 이름이 웹앱 쪽과 겹치나? | GY는 `collected…proofread, published/publish_failed`만 바꾸고 `approved`는 웹앱 상태 | 상태 표시·집계 |
| 8-6 | 오늘 집계를 서버 값(`/stats/today`)으로 쓸까, 웹앱이 승인 상태까지 포함해 계산할까? | 서버가 계산해 제공(참고만 해도 됨) | 플로팅 창 숫자 |
| 8-9 | 승인본을 웹앱이 저장하고 게시·재시도마다 보내는 방식으로 괜찮나? | 서버는 보관하지 않음(DESIGN.md 역할 분담과 일치) | 재시도 구현 |
| 10-2 | `version`을 승인할 때마다 올리나? | 더 최신 `version`이 게시돼 있으면 옛 버전은 거부(`failed_stage: validate`) | 재시도는 **최신 승인본**을 보내야 함 |
| 9-10 | 편집기가 `figure`의 `data-link`를 보존하나? | 보존해야 링크 사진(기부 배너)이 게시 때 링크로 연결 | 사진 링크 유지 |
| 9-25 | 숫자 `1`을 `a`/`an`으로 번역해도 허용 | 허용(외국인 친구 의견, 확신은 아님) | 숫자 오역 메모 민감도 |

발전홍보팀과 **상의 필요**: 사람 이름 표기 관례(한국식 순서가 맞는지, 교수 등 인사의 기준 표기, 6-1·9-22), `세익스피어스` 같은 모임·행사의 공식 영문명.

## 4. 최근 계약(데이터 형식) 변경

`contracts/`의 샘플과 `common/models.py`를 기준으로 합니다. 모두 **선택 필드를 추가한 것**이라 기존 화면이 깨지지는 않습니다.

| 날짜 | 변경 | 영향 |
| --- | --- | --- |
| 12-03 | `Photo.link`, 본문 `<figure data-link="주소">` (9-10) | 편집기가 `data-link`를 보존해야 함 |
| 12-03 | `ConfirmItem.label`, `ConfirmItem.source_url` (9-14, 9-18) | `label`을 표시, `source_url`은 "출처 보기" 링크 |
| 12-03 | 기사 목록·상태에 `status`, `confirm_count` / `/stats/today`에 `needs_confirmation`, `confirm_items_total` (9-13) | "확인 필요 (N)" 표시 |
| 12-03 | 새 주소 `/confirmed-terms` (GET·POST·DELETE) (9-17) | 필수 기능 5·11 |
| 12-03 | `Draft.proofread`, `Draft.notices`, `translate?redo_proofread=true` (9-24) | 필수 기능 6 |
| 12-03 | 영문 인명이 한국식 순서(`Lim Ji-bong`)로 변경 (9-22) | 샘플 JSON의 예시도 같이 바꿈 |

## 5. GY가 LSJ에게 필요한 것

- 웹앱을 열 주소와 포트(`localhost` 외 주소면 `API_CORS_ORIGINS`에 추가해야 함, `.env.example` 참고).
- 승인본을 어디에 저장하는지(웹앱 쪽 저장소)와 `version` 규칙.
- Electron 시연 운영체제, LSJ 쪽 키·환경 변수(있으면 `.env.example`에 이름만 추가).
- 통합 테스트 일정: 샘플 모드로 화면 완성 → 실제(`live`) 연결 → 기사 1건의 전체 흐름(수집→번역→검토→승인→게시)을 함께 확인.
