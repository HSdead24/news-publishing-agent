# GY 구현 현황 (수집·번역·외부 연동)

LSJ가 확인하는 문서입니다. 작성: GY, 2026-12-03 오전. 같이 보면 좋은 문서: [합의사항.md](합의사항.md)(GY가 임의로 정한 사항과 LSJ에게 묻는 항목), [DESIGN.md](DESIGN.md), `contracts/`(데이터 예시).

GY 담당 부분은 대부분 구현되었습니다. 아직 못 해 본 것은 유료 API 키가 필요한 **실제 번역·교정**뿐입니다. 담당자 웹앱이 호출할 HTTP 서버 `api/`도 만들었습니다(2026-12-03 오전).

> ## ⚠️ LSJ 필독
> 1. **API 샘플 모드**: `.env`에 `API_MODE=sample`을 넣고 `python -m api`를 켜면, 키 없이도 **샘플 응답으로 화면 전체를 만들 수 있습니다.** 이때는 실제 수집·번역·게시를 하지 않으며, 모든 응답의 `X-GY-Mode` 헤더로 모드를 알 수 있습니다. **시연 영상·제출물은 `API_MODE=live`로 만드세요.** 사용법은 [docs/api.md](docs/api.md).
> 2. 먼저 답해 줄 항목: [합의사항.md](합의사항.md)의 **2-14, 6-8, 7-4, 8-6, 8-9**.

## 한눈에 보기

| 단계 | 상태 | 어떻게 확인했나 |
| --- | --- | --- |
| 기사 수집 `collector/` | 완료 | 실제 서강대 서버 |
| 정기 감시 | 완료 | 실제 서버(1회 실행) + 가짜 서버(여러 시나리오) |
| 용어표 변환·매칭 `glossary/` | 완료 | 실제 직제기구표와 실제 기사 |
| 번역·교정 `translation/` | **코드 완료, 실제 호출 미검증** | 가짜 Claude/OpenAI만 |
| WordPress 환경 `wordpress/` | 완료 | WSL Docker로 실제 구동 |
| 게시 `publisher/` | 완료 | 실제 WordPress |
| LSJ 연동 API `api/` | **완료**(샘플 모드 포함) | 가짜 외부 서버로 전체 흐름 + 서버를 실제로 띄워 확인 |
| 용어표 화면 갱신 API | **완료**(미리보기·적용·이력·되돌리기) | 실제 직제기구표로 변경 내역·적용·되돌리기 검증 |
| 문서·제출물 | **초안만** | – |

자동 테스트 128개가 모두 통과합니다(`python -m pytest`).

## 단계별 자세히

### ① 수집 (`collector/`)
- 서강 뉴스·서강 피플·연구 성과의 목록과 상세를 가져옵니다. 사이트가 HTML에 목록을 담지 않고 API로 채우는 구조라서 그 API를 직접 부릅니다.
- 기간 검색은 시작일~종료일(최대 31일, 양끝 포함)이고, 게시판별로 조회해서 합칩니다. 서버가 게시판 ID를 여러 개 받으면 첫 번째만 돌려주는 걸 발견하고 이렇게 바꿨습니다.
- 본문은 정제된 HTML로 바꾸고, 사진은 `figure`+`figcaption`으로 묶고, 사진은 `data/images/`에 내려받습니다. 제목 문단과 `※ 문의처`는 원문대로 둡니다. 표·영상 같은 예외 요소는 지우지 않고 변환합니다.
- 실패 처리: HTTP 200인데 오류 화면이 오는 경우, 삭제된 기사, 본문이 빈 경우를 실패로 잡습니다. 일시적 오류는 3회 재시도하고, 이미 받은 사진은 건너뛰어 이어받습니다.
- 서강대 서버의 인증서 체인 문제로 Python이 연결하지 못하던 것을 중간 인증서를 포함해 해결했습니다(검증은 끄지 않았습니다).
- 실행: `python -m collector search --from 2026-11-25 --to 2026-12-02` / `python -m collector fetch 551968` / `python -m collector watch --once`

### ② 정기 감시
- 게시판별로 10분마다 조회하고, 최초 실행 시각 이후에 올라온 글만 신규로 셉니다. 기간 검색으로 이미 발견한 기사는 중복 집계하지 않습니다. 멈췄다 재시작해도 놓친 구간부터 이어서 보고, 한 게시판이 실패해도 나머지는 계속됩니다.
- 실행: `python -m collector watch`(계속 실행) 또는 `--once`(한 번만)

### ③ 용어표 (`glossary/`)
- 직제기구표 xlsx의 `조직도` 시트에서 한글·영문 쌍 257개를 뽑았고, 갱신 시 추가·변경·삭제를 보여 주는 변환기가 있습니다. (`python -m glossary.build`, `--dry-run`)
- 본문에서 기관명을 찾는 매칭은 긴 이름 우선, 조사 인식, 다른 단어 속 일부 제외(`서울대학교`의 `대학` 등)를 지킵니다. 영문명이 둘 이상인 `대학원`은 확정하지 않고 표시합니다.
- 용어표 파일이 바뀌면 다음 번역부터 자동으로 반영됩니다.

### ④ 번역·교정 (`translation/`)
- 본문을 문단 단위로 잘라 Claude Sonnet 5.5에 번역시키고, ChatGPT가 원문·용어표와 대조해 교정합니다. 사진·링크 구조는 코드가 지킵니다.
- 모델의 응답이 형식 검사(문단 누락, 링크 주소 변경, 빈 번역)를 통과하지 못하면 이유를 알려 주고 다시 요청합니다. 단계별로 결과를 저장해서 실패한 단계부터 이어갑니다.
- 용어표에 없는 교내 조직명, 영문명이 둘 이상인 용어, 공식 영문명을 지키지 않은 번역을 **담당자 확인 항목**(`confirm_items`)으로 올리고 본문에 `<mark data-confirm-id>`로 표시합니다. 형식은 `contracts/draft.confirm_example.json` 참고.
- **한계**: 진짜 모델에 한 번도 보내 보지 않았습니다. 프롬프트의 품질, 모델의 조직명 구분 정확도, 비용이 모두 미확인입니다.
- 실행(키 입력 후): `python -m translation run 551959 [--skip-proofread] [--force]`

### ⑤ WordPress와 게시 (`wordpress/`, `publisher/`)
- Docker로 WordPress를 띄우고(이 PC는 WSL의 Docker), 게시 전용 계정과 카테고리까지 한 번에 설정합니다. (`wordpress/README.md`)
- 같은 기사는 항상 같은 글(`sogang-{기사ID}`)이고, 재시도·수정본 재게시는 새 글이 아니라 같은 글을 갱신합니다. 사진은 다시 올리지 않습니다.
- 응답이 유실되면 글이 만들어졌는지 조회해서 복구하고, 글·사진을 만드는 요청은 자동으로 다시 보내지 않습니다. 확인 표시가 남은 승인본은 게시하지 않고, 게시 후에는 승인본과 대조합니다.
- 결과는 `success` / `failed` / `unknown`이고, 사진만 올라가고 실패해도 `media_ids`를 돌려줍니다. 형식은 `contracts/publish_result.*.json` 참고.
- 실서버에서 게시, 중복 방지, 수정본 갱신, WordPress 중지 후 복구까지 확인했습니다.
- 실행: `python -m publisher check` / `python -m publisher publish contracts/approved.sample.json`

### ⑥ API 서버 (`api/`) — 담당자 웹앱이 부르는 창구
- FastAPI. `python -m api`로 켜면 `http://localhost:8000/docs`에 요청 목록과 시험 호출이 자동으로 생깁니다. 자세한 설명과 JS 예제는 [docs/api.md](docs/api.md).
- 주요 주소: 기간 검색 `GET /articles`, 번역 시작 `POST /articles/{id}/translate`(작업 번호) → `GET /jobs/{번호}`(진행 상태) → `GET /articles/{id}/draft`, 게시 `POST /articles/{id}/publish`(재시도는 같은 요청), 플로팅 창 집계 `GET /stats/today`, 신규 기사 `GET /watch/new`, 용어표 `/glossary/*`.
- 오류는 항상 `{"error": {"kind", "message"}}` 형식이고 `message`는 담당자에게 그대로 보여줄 수 있는 설명입니다.
- **샘플 모드**(`API_MODE=sample`)에서는 실제 동작 없이 `contracts/` 샘플을 돌려주고 번역 진행 상태도 진짜처럼 바뀝니다. 실패 화면은 요청 헤더 `X-Sample-Scenario`로 시험합니다.
- 서버를 켜면 신규 기사 정기 감시(10분)도 같이 돕니다(`WATCH_ENABLED`).
- **승인본의 저장은 웹앱 책임**입니다. 서버는 `publish`로 받은 승인본을 따로 보관하지 않습니다.

## LSJ가 알아두면 좋은 것

- **데이터 형식**은 `contracts/` 샘플과 `common/models.py`입니다. 접점마다 한 개 이상의 샘플이 있고 모두 모델로 검증됩니다.
  - 기사 목록 `article_list.sample.json`, 교정 초안 `draft.sample.json`, 확인 항목 예시 `draft.confirm_example.json`, 승인본 `approved.sample.json`, 게시 결과 `publish_result.success.json` / `photo_only_fail.json` / `unknown.json`
- **값 없음은 `null`** 입니다. 본문은 정제된 HTML이고, 사진·캡션은 본문 안 `figure`/`figcaption`이 기준입니다. (합의사항 2-1, 2-10, 2-11)
- **GY 쪽 상태**는 SQLite(`data/app.db`)에 있습니다. 승인본과 화면 상태의 저장은 웹앱(LSJ) 쪽 책임입니다.
- **설정 방법**은 `.env.example`에 항목별로 적어 두었습니다. 수집은 키 없이 돌아갑니다.
- **WordPress를 띄우려면** WSL의 Docker가 필요하고(이 PC 기준), `.\wordpress\wp.ps1 up`이 설치부터 설정까지 합니다. PC를 다시 켠 뒤에는 `.\wordpress\wp.ps1 start`입니다.

## 확인·결정이 필요한 것

| 항목 | 내용 |
| --- | --- |
| LSJ와 상의 | 합의사항 **2-14** 확인 대상 범위(직제기구표 기관만 확인 표시할지), **6-8** 제목의 확인 표시(`title_en`에 `<mark>`가 들어갈 수 있음), **7-4** 승인본 수정 후 재게시 방식(현재는 기존 글 갱신), **8-5/8-6** 처리 상태 이름과 오늘 집계 방식, **8-9** 승인본 저장은 웹앱 책임 |
| 발전홍보팀에 확인 | 인명 표기 관례(`Ji-bong Lim`), 게시일 시간대(KST로 추정), 원문 링크 오류(표시 문구와 다른 주소로 걸린 링크가 있음) |
| 유료 키 | Anthropic·OpenAI API 키와 OpenAI 모델 이름. 이게 있어야 실제 번역 품질과 기사당 비용을 확인할 수 있습니다 |

## 다음 계획

1. **오류 대응 점검**: 담당자가 보게 될 오류 메시지, 날짜 경계·2페이지 이후·고정글(실서버), 긴 기사, 표·영상이 있는 기사.
2. **실제 번역 시험**(키가 생기면): 번역 품질, 조직명 보고 정확도, 공식 영문명 준수율, 기사당 비용 확인.
3. **문서·제출물**: 실행 안내, 담당자용 운영 매뉴얼, 소개자료, 시연 영상.

`api/`를 쓰지 않고 GY 기능을 직접 쓰려면 명령줄이나 파이썬(`CollectorService`, `TranslationPipeline`, `Publisher`)을 쓸 수 있습니다.
