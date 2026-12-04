# API 설명서 (담당자 웹앱 ↔ GY 서버)

담당자 웹앱·Electron 창이 부르는 HTTP 주소 목록입니다. 서버를 켜면 **http://localhost:8000/docs** 에서 같은 내용을 보고 직접 시험 호출도 할 수 있습니다(이 문서보다 항상 최신).

> ## ⚠️ 샘플 모드 — 웹앱 개발자(LSJ) 필독
> API 키가 없어도 화면을 만들 수 있게 **샘플 모드**를 넣었습니다. `.env`에 `API_MODE=sample`을 넣고 서버를 켜면:
> - **실제 수집·번역·교정·게시를 하지 않고** `contracts/`의 샘플 JSON을 돌려줍니다. (번역 작업은 진짜처럼 몇 초에 걸쳐 진행 상태가 바뀝니다)
> - 지금 어느 모드인지는 **모든 응답의 `X-GY-Mode` 헤더**(`sample`/`live`)와 `GET /health`의 `mode`로 알 수 있습니다. 샘플 모드에서는 `X-GY-Sample-Warning` 헤더도 붙습니다.
> - **시연 영상·제출물은 반드시 `API_MODE=live`로 만드세요.** (기본값이 `live`입니다)
> - 실패 화면을 시험하는 장치: 요청 헤더 `X-Sample-Scenario`
>   - 번역 시작에 `fail` → 번역 작업이 실패 상태가 됨
>   - 게시에 `photo_only_fail` / `unknown` → 해당 실패 응답 (기본은 성공)
> - 샘플 기사: 551975(번역 전), 551959(교정 끝), 551958(게시됨). 초안은 551968이 처음부터 있고(확인 항목 없음), 다른 기사는 번역을 시작하면 생깁니다(확인 항목 있음).
> - 샘플 모드의 `/post-status`는 게시한 글이 모두 남아 있는 것으로 답합니다.

## 서버 켜기

```powershell
python -m api                       # 기본: http://127.0.0.1:8000
```
`.env`로 바꿀 수 있는 값: `API_MODE`(live|sample), `API_HOST`, `API_PORT`, `WATCH_ENABLED`(신규 기사 정기 감시를 서버와 함께 돌릴지), `API_CORS_ORIGINS` — 자세한 설명은 `.env.example`.
웹앱이 `http://localhost:포트`나 Electron(`file://`)에서 열리면 별도 설정 없이 호출할 수 있습니다. 다른 주소에서 호출한다면 `API_CORS_ORIGINS=http://주소`를 추가하세요.

## 공통 규칙

- 주고받는 형식은 JSON입니다. 값이 없으면 `null`입니다. 날짜는 `YYYY-MM-DD`, 시각은 `2026-12-03T10:00:00+09:00`(KST)입니다.
- **오류는 항상 같은 모양**입니다. `message`는 담당자에게 그대로 보여줄 수 있는 설명이고, `kind`는 화면이 분기할 때 쓰는 코드입니다.
  ```json
  {"error": {"kind": "translate_rate_limit", "message": "Claude 사용 한도를 넘었습니다. 잠시 뒤 다시 시도하거나 요금·한도를 확인하세요."}}
  ```
  | kind | 의미 |
  | --- | --- |
  | `validation` | 요청 값이 잘못됨(422). `error.details`에 필드별 문제 |
  | `not_found` | 없는 기사·작업·초안(404) |
  | `config` | `.env`에 키·설정이 비어 있음(503). 메시지에 어떤 항목인지 나옴 |
  | `collect_*` | 서강대 홈페이지 수집 실패: `network`, `blocked`, `http`, `bad_response`, `not_found` |
  | `translate_*` | 번역·교정 실패: `auth`(키 오류), `rate_limit`(한도), `model`(모델 이름), `network`, `too_long`, `bad_output`, `setup` … |
  | `publish_*` | WordPress 오류(주로 게시 결과 안의 `error`로 전달됨) |
  | `glossary` | 용어표 파일 오류(422) |
  | `internal` | 예기치 못한 오류(500). `logs/app.log` 확인 |
- **오래 걸리는 일(번역)은 작업 번호 방식**입니다. 아래 "번역 흐름" 참고.
- 기사 처리 상태(`status`): `collected`(발견) → `detail_fetched`(본문·사진 수집) → `translated`(번역) → `proofread`(교정 끝 = 검토 대기) → `published` / `publish_failed`. `approved`(승인)는 **웹앱이 저장하는 상태**라 GY가 바꾸지 않습니다.

## 번역 흐름

```
POST /articles/551968/translate        → 202 {"job_id": "a1b2c3", "status": "queued", ...}
GET  /jobs/a1b2c3   (1~2초마다 반복)   → {"status": "running", "step": "translate", "message": "번역 중 (Claude)"}
                                         → {"status": "succeeded", "step": "done", ...}   (또는 "failed" + "error")
GET  /articles/551968/draft            → 교정된 초안
```
- `step`: `collect`(기사 가져오는 중) → `translate`(번역 중) → `proofread`(교정 중) → `assemble`(초안 만드는 중) → `done`. 화면의 진행 표시에 쓰세요.
- 같은 기사의 번역이 진행 중에 다시 요청되면 새로 시작하지 않고 진행 중인 작업을 돌려줍니다(`already_running: true`).
- `?force=true`: 저장된 **수집·번역·교정 결과를 모두 버리고** 처음부터 다시(본문을 다시 받아 정제. 사진 파일은 재사용). `?skip_proofread=true`: ChatGPT 교정 없이 번역만(개발용).
- 작업 기록은 **서버를 다시 켜면 사라집니다.** 초안(`/draft`)은 남아 있습니다.
- 번역은 동시에 2건까지 처리하고 나머지는 `queued`로 기다립니다. 여러 건 번역은 기사마다 위 요청을 한 번씩 보냅니다.

```js
// 예: 번역 시작하고 끝날 때까지 기다리기
const BASE = "http://localhost:8000";
async function translate(id, onProgress) {
  let job = await (await fetch(`${BASE}/articles/${id}/translate`, {method: "POST"})).json();
  while (job.status === "queued" || job.status === "running") {
    onProgress(job.message);                       // "번역 중 (Claude)" 같은 문구
    await new Promise(r => setTimeout(r, 1500));
    job = await (await fetch(`${BASE}/jobs/${job.job_id}`)).json();
  }
  if (job.status === "failed") throw new Error(job.error.message);   // 담당자에게 보여줄 문구
  return (await fetch(`${BASE}/articles/${id}/draft`)).json();
}
```

## 주소 목록

### 상태
| 요청 | 설명 |
| --- | --- |
| `GET /health` | 서버 상태, **모드**, 현재 용어표, 키가 입력돼 있는지(`keys`: `translate`·`proofread`·`wordpress`), 단계별 서비스(`providers`)와 모델(`models`) |

### 기사
| 요청 | 설명 |
| --- | --- |
| `GET /articles?from=2026-11-25&to=2026-12-02&board=news&board=people` | 기간(KST, 양끝 포함, 최대 31일)·게시판(news/people/research, 생략하면 전체)으로 기사 목록. 3개 게시판을 조회해 수 초 걸릴 수 있음. 응답 `{"count", "articles": [{article_id, url, board, published_date, title_ko, published_at, status, first_seen_at, **confirm_count**, translate_state, translate_error, publishing, publish}]}` — `confirm_count`는 초안의 담당자 확인 항목 개수(초안이 없으면 `null`), 나머지는 아래 "작업·게시 상태 필드". 형식은 `contracts/article_list.sample.json` |
| `GET /articles/{id}` | 기사 한 건의 상태: `status`, `has_draft`, `confirm_count`(확인 항목 개수), `translate_job`(최근 번역 작업), `last_publish`(최근 게시 결과), `publishing`, `publish`, `republishable` |

**작업·게시 상태 필드**
- `translate_state`: `queued` / `running` / `failed` / `null`. 실패하면 `translate_error`에 담당자용 안내(서버를 다시 켜도 남음)
- `publishing`: 서버가 지금 이 기사의 게시 요청을 처리 중인지
- `publish`: 마지막 게시 시도 `{"version", "status"}` 또는 `null`
- `republishable`: 마지막 게시 시도의 승인본이 서버에 있어 `/republish`를 쓸 수 있는지

### 번역
| 요청 | 설명 |
| --- | --- |
| `POST /articles/{id}/translate` | 번역 시작(수집 → 번역 → 교정). 202와 작업 번호 |
| `GET /jobs/{job_id}` | 작업 진행 상태(`queued`/`running`/`succeeded`/`failed`) |
| `GET /articles/{id}/draft` | 교정된 영문 초안. 형식은 `contracts/draft.sample.json`, 확인 항목은 `contracts/draft.confirm_example.json`. 초안이 없으면 404 |

사진이 링크로 감싸져 있던 경우(예: 기부 배너) `photos[].link`에 주소가 있고 본문 `<figure data-photo-id="p7" data-link="주소">`로 표시됩니다. 편집기가 `data-link`를 보존하면 게시 때 사진이 그 주소로 연결됩니다(합의사항 9-10).

**확인 필요 표시는 두 단계로 보여 주길 권합니다**: ① 기사 목록·상단에는 "확인 필요 (N)" = **확인할 항목이 있는 기사 수**(`GET /stats/today`의 `needs_confirmation`), 각 기사 행에는 항목 수(`confirm_count`) ② 기사에 들어가면 항목 하나하나(`confirm_items`)와 본문의 표시. 서버의 개수는 **초안이 만들어질 때의 값**이므로, 담당자가 해결한 항목은 웹앱이 빼고 보여 주세요.

초안의 `confirm_items`는 **담당자가 확인해야 하는 명칭**이고 항목마다 `label`(담당자에게 그대로 보여 줄 문장)이 있습니다. `reason`(`not_in_glossary` 등)은 화면 분기용 코드이니 **화면에 그대로 내지 마세요.** 공식 영문명의 근거가 있으면(예: 서강대 건물) `source_url`에 출처 주소가 있으니 "출처 보기" 링크로 보여 주세요. 담당자가 확정하면 아래 `POST /confirmed-terms`로 저장해 다음 기사부터 다시 묻지 않게 하세요. 본문(`body_en`)·제목(`title_en`)에서는 `<mark data-confirm-id="c1">…</mark>`로 표시됩니다. 확정하면 `mark`만 벗기고 목록에서 뺍니다. ([합의사항.md](collaboration/합의사항.md) 2-7, 6-8)

초안을 내줄 때 직제기구표에 있는 이름의 확인 항목에는 `official_en`(공식 영문명)이 붙고, 아니면 `null`입니다. 이 이름은 `POST /confirmed-terms`에 저장할 수 없으니 그 기사에서만 확정하게 하세요.

### 게시
| 요청 | 설명 |
| --- | --- |
| `POST /articles/{id}/publish` | 본문에 승인본(`contracts/approved.sample.json` 형식)을 보내면 사진을 올리고 글을 만든 뒤 결과를 돌려줍니다 |
| `GET /articles/{id}/publish-result?version=1` | 가장 최근(또는 해당 버전) 게시 결과 |
| `POST /articles/{id}/republish` | 서버에 저장된 승인본(마지막 게시 시도의 버전)을 그대로 다시 게시. 본문 없음, 응답은 게시 결과. 저장된 승인본이 없으면 404 |
| `GET /post-status?article_id=551968&article_id=551959` | 게시한 글이 홈페이지에 남아 있는지 확인(최대 500건, WordPress 요청은 100건당 1번). 응답 `{"statuses": {"551968": {"state", "post_status", "version", "republishable"}}}`. 게시에 성공한 기록이 없거나 게시 중인 기사는 빠짐 |

- **게시가 실패해도 HTTP 200**이고 응답의 `status`가 `failed`/`unknown`입니다. 단계는 `failed_stage`, 설명은 `error`입니다. 형식은 `contracts/publish_result.*.json`.
  - `failed_stage`: `validate`(승인본 문제·확인 표시 남음), `connect`(WordPress 연결·로그인), `media_upload`, `category`, `find_post`, `create_post`
  - `unknown`: 글이 만들어졌는지 확인하지 못함. 재시도하면 글이 있는지 먼저 확인합니다.
- **재시도는 같은 요청을 다시 보내면 됩니다.** 같은 `(article_id, version)`은 새 글을 만들지 않고, 이미 올린 사진은 다시 올리지 않습니다. 승인본을 고치고 `version`을 올려 다시 보내면 **같은 글이 갱신**됩니다.
- **게시 상태 확인**(`/post-status`)의 `state`: `published`(공개 중) / `missing`(삭제·휴지통·비공개·임시글. `post_status`에 `trash`·`private`·`draft` 등, 글이 없으면 `null`) / `unknown`(WordPress에 확인 불가. 삭제로 보면 안 됨). 화면을 열 때 한 번만 부르고 목록을 먼저 보여 주세요.
- **다시 게시**는 휴지통·비공개·임시글이면 새 글을 만들지 않고 **그 글을 다시 공개**합니다. 영구 삭제됐으면 새 글을 만들고, 사진은 남아 있으면 다시 올리지 않습니다.
- 주소의 기사 번호와 본문의 `article_id`가 다르면 422입니다.
- **더 최신 승인본(`version`)이 이미 게시되어 있으면 옛 버전은 게시하지 않습니다**(`failed_stage: validate`, 메시지에 최신 버전 번호). 최신 승인본을 보내세요.
- **같은 기사를 동시에 게시하면** 한 번에 하나씩 처리됩니다. 더블클릭해도 글이 두 번 만들어지지 않습니다.
- **본문 HTML은 게시 직전에 한 번 더 걸러집니다**: `<script>`, `<style>`, `on…` 속성, `javascript:` 주소, 허용되지 않은 `<iframe>`(YouTube·Vimeo만 허용)은 제거됩니다. 편집기가 이런 요소를 만들어도 WordPress에는 저장되지 않습니다.
- **사진은 서버가 내려받은 파일만 올릴 수 있습니다**: `photos[].local_path`는 초안이 돌려준 값(`data/` 아래 이미지)이어야 하고, 그 밖의 경로나 이미지가 아닌 파일은 `failed_stage: media_upload`로 거부됩니다.
- 사진은 `photos[].local_path`의 파일을 올립니다. 번역을 시작할 때 서버가 받아 둔 경로를 초안의 `photos`에서 그대로 승인본에 넣으면 됩니다.

### 현재 진행상황
| 요청 | 설명 |
| --- | --- |
| `GET /progress` | 번역을 시작한 모든 기사(날짜 제한 없음). 응답 `{"count", "articles": [{article_id, url, board, published_date, title_ko, started_at, state, message, confirm_count, post_url, publish_id, post, publishing, publish}]}`. 게시 완료 기사는 WordPress에 남아 있는지 확인해 `post`(`/post-status`와 같은 형식, 확인하지 못했으면 `null`)를 붙이고, 사라졌으면 `state`를 `missing`으로 바꿈. 확인 결과는 같은 게시 기록에 한해 1분 동안 다시 씀. 웹앱 진행상황과 플로팅 창은 이 `state`로 단계별 건수를 셈 |
| `POST /progress/{id}/acknowledge` | `{"publish_id": 12}` 게시 완료를 확인해 진행상황에서 숨김. 그사이 다시 게시됐거나 게시 완료가 아니면 422. 초안·게시 이력은 지우지 않음 |

`state`: `queued` · `running` · `translate_failed` · `interrupted`(서버 재시작으로 번역 중단) · `review`(승인 대기) · `publishing` · `publish_failed` · `publish_unknown` · `published`. 다시 게시하면 확인 완료했던 기사도 다시 나타납니다.

### 정기 감시와 집계(플로팅 창)
| 요청 | 설명 |
| --- | --- |
| `GET /stats/today` | `{"date", "new_articles", "review_pending", "needs_confirmation", "confirm_items_total", "published_today", "publish_failed"}` |
| `GET /watch/new?limit=50` | 감시가 새로 발견했고 아직 번역 대상으로 선택되지 않은 기사 목록(`status: collected`). `today=true`를 추가하면 최초 발견 시각이 KST 오늘인 기사만 조회. 응답 `{"count", "articles", "seen_at", "has_unseen"}`: `has_unseen`은 신규 기사 화면을 마지막으로 본 시각(`seen_at`) 뒤에 발견한 기사가 목록에 있는지(본 적이 없으면 목록이 비어 있지 않은지) |
| `POST /watch/seen` | 신규 기사 화면을 봤다고 기록. 응답 `{"seen_at"}`. 웹앱이 신규 기사 화면을 열 때 보내며, 플로팅 창의 신규 기사 NEW 배지가 사라짐. 실제 모드는 서버를 다시 켜도 유지 |
| `GET /watch/status` | 게시판별 감시 시작 시각·마지막 확인·마지막 오류 |
| `POST /watch/run` | 지금 한 번 확인 |

집계의 정의([합의사항.md](collaboration/합의사항.md) 8-6): `new_articles` = 감시가 발견했고 아직 번역을 시작하지 않은 기사 수 · `review_pending` = 이전 날짜 포함 게시를 시도하지 않은 초안 수(교정에 실패한 1차 번역 포함, `GET /progress`의 `review`와 같음) · `needs_confirmation` = 그중 **담당자 확인 항목이 있는 기사 수**, `confirm_items_total` = 그 항목의 총 개수 · `published_today` = KST 오늘 게시에 성공한 **고유 기사 수** · `publish_failed` = 현재 게시 실패 상태인 기사 수. 웹앱이 승인 상태까지 포함해 직접 계산하려면 이 값은 참고만 하세요.
서버를 켜면 `WATCH_ENABLED=true`(기본)일 때 10분마다 자동으로 확인합니다.

### 교정 실패와 "교정 다시"
- 초안(`GET /articles/{id}/draft`)에 `proofread`(`done` | `failed` | `skipped`)와 `notices`(담당자 안내 문구 목록)가 있습니다.
- 교정 단계가 3번 시도해도 검사를 통과하지 못하면 **1차 번역으로 초안을 만들고** `proofread: "failed"`, `notices`에 안내를 담습니다. 이때는 안내를 눈에 띄게 보여 주고 "교정 다시" 버튼을 두세요.
- "교정 다시" = `POST /articles/{id}/translate?redo_proofread=true`: 1차 번역은 그대로 두고 교정만 다시 합니다(비용·시간 절약). 처음부터 다시는 `?force=true`.
- 키·한도·네트워크 문제는 대체하지 않고 작업 실패(`error`)로 알립니다. 설정을 고쳐야 하기 때문입니다.

### 확인된 명칭 (담당자가 확인한 명칭을 저장해 다음 기사에 재사용)
| 요청 | 설명 |
| --- | --- |
| `GET /confirmed-terms` | 저장된 명칭 목록 `{"count", "terms": [{term_ko, en, article_id, note, confirmed_at, updated_at}]}` |
| `POST /confirmed-terms` | `{"term_ko": "한국법학교수회", "en": "Korean Association of Law Professors", "article_id": "551968"}` 저장. 같은 이름이면 영문명이 바뀌고 `previous_en`을 돌려줌 |
| `DELETE /confirmed-terms?term_ko=...` | 저장된 명칭 지우기(없으면 404) |

- **담당자가 확인 항목을 확정할 때 호출**하세요. 저장된 명칭은 다음 번역부터 용어표처럼 모델에 알려 주고, 같은 이름을 다시 확인 항목으로 올리지 않습니다. 번역이 저장된 영문명을 쓰지 않으면 `model_generated` 확인 항목이 됩니다.
- 직제기구표에 공식 영문명이 있는 이름은 저장할 수 없습니다(422, 메시지에 공식 영문명). 영문명이 둘 이상인 `대학원`은 담당자가 정할 수 있습니다. 직제기구표를 갱신해도 이 목록은 바뀌지 않습니다.
- 서강대 **건물**(마태오관 등)은 서강대 공식 홈페이지의 캠퍼스 안내에서 짝지은 목록(`glossary/buildings.json`)을 서버가 이미 적용합니다. 우선순위는 직제기구표 > 확인된 명칭 > 건물 목록입니다.

### 용어표
| 요청 | 설명 |
| --- | --- |
| `GET /glossary` | 현재 용어표(파일명, 갱신 시각, 항목 수, 영문명이 확정되지 않은 항목) |
| `POST /glossary/preview` | **직제기구표 .xlsx 업로드**(multipart, 필드 이름 `file`). 아무것도 바꾸지 않고 추가·변경·삭제 내역과 `upload_id`를 돌려줌. 형식 `contracts/glossary_update.sample.json` |
| `POST /glossary/apply` | `{"upload_id": "..."}` 미리본 파일을 적용. 이전 용어표는 자동 보관, **이후 번역부터** 반영(이미 만든 초안은 그대로) |
| `GET /glossary/history` | 이전 용어표 이력 |
| `POST /glossary/rollback` | `{"history_id": "..."}` 이전 용어표로 되돌리기(되돌리기 전 상태도 이력에 남음) |

잘못된 파일(엑셀이 아님, `조직도` 시트 없음, 항목이 너무 적음)은 422 `glossary` 오류와 이유를 돌려줍니다. 업로드 파일은 보관되어 `apply`에서 같은 파일을 씁니다.

### 인명 표기표

| 요청 | 설명 |
| --- | --- |
| `GET /people` | 현재 인명 표기표 `{"source_file", "applied_at", "entries", "items": [{ko, en, title, source_url}]}`. 업로드 전에는 기본 표기표를 반환하며 `source_file`과 `applied_at`은 `null` |
| `POST /people/preview` | `.xlsx` 업로드(multipart의 `file`). 응답은 `{"upload_id", "filename", "entries", "added", "removed", "changed": [{before, after}]}`. 같은 한글명과 직함을 한 항목으로 비교 |
| `POST /people/apply` | `{"upload_id": "..."}`로 마지막 미리보기를 적용. 인명 표기표 전체를 교체하고 `GET /people`과 같은 형식으로 응답 |

첫 번째 시트의 첫 행은 `한글명`, `영문명`, `구분용 직함`, `출처 URL` 순서입니다. 네 칸을 모두 텍스트로 입력합니다. 잘못된 입력이나 만료된 미리보기는 422 `glossary` 오류입니다. 적용한 표기표는 `DATA_DIR/people/people.json`에 남아 재시작 후에도 사용하며, 이후 번역에서 이름 옆 직함을 확인해 공식 표기를 적용합니다. 샘플 모드의 적용본은 `DATA_DIR/sample-people/people.json`에 별도로 저장됩니다.

## 웹앱이 맡는 것 / 서버가 맡는 것
- **서버(GY)**: 수집, 번역·교정, 용어표, WordPress 게시와 그 상태·결과, 신규 기사 감시.
- **웹앱(LSJ)**: 담당자의 수정·승인, 미리보기, 화면에 보이는 처리 상태, Electron 창. 편집 내용과 승인본은 브라우저에 저장하고, 서버도 `publish`로 받은 승인본을 `(article_id, version)`별로 보관해 `/republish`에 씁니다. 승인본이 없는 서버(이 기능 전에 게시한 기사)라면 웹앱이 보관한 승인본을 `publish`로 다시 보냅니다.
