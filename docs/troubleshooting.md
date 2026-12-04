# 문제가 생겼을 때 (오류 대응 안내)

화면이나 명령줄에 나온 **메시지를 먼저 읽으세요.** 대부분 무엇이 문제인지와 어디를 고쳐야 하는지가 적혀 있습니다. 해결이 안 되면 `logs/app.log`(실행 기록)를 확인하세요. 로그에는 API 키와 비밀번호가 자동으로 가려져 있습니다.

> **먼저 해 볼 것**: `python -m collector check`(서강대 홈페이지 점검), `python -m collector scan`(기사 유형 탐색: 표·영상·사진 많은 기사 찾기), `python -m publisher check`(WordPress 연결·권한 점검), 서버를 켠 뒤 `http://localhost:8000/health`(서버 상태·키 입력 여부·용어표).

## 오류 종류 한눈에 보기

화면(API)이 돌려주는 오류는 `{"error": {"kind": ..., "message": ...}}` 형식이고, `kind`의 앞부분이 어느 단계의 문제인지 알려 줍니다.

| kind | 단계 | 대표 원인 | 조치 |
| --- | --- | --- | --- |
| `config` | 설정 | `.env`에 키·설정이 비었거나 값이 잘못됨 | 메시지에 나온 항목을 `.env`에 입력. 값은 `.env.example`의 설명 참고 |
| `collect_network` | 수집 | 인터넷 연결 끊김, 프록시·보안 프로그램의 HTTPS 검사 | 인터넷 연결 확인. 메시지 끝 `[원인: ...]`에 `CERTIFICATE_VERIFY_FAILED`가 있으면 아래 "인증서" 참고 |
| `collect_blocked` | 수집 | 서강대 서버가 요청을 거부(HTTP 403) | `.env`의 `HTTP_USER_AGENT`를 확인. 짧은 시간에 너무 많이 호출하지 않았는지 확인 |
| `collect_http` | 수집 | 서강대 서버의 일시 오류(5xx, 한도) | 잠시 뒤 다시 시도. 자동으로 3번까지 재시도한 뒤의 실패임 |
| `collect_bad_response` | 수집 | HTTP 200이지만 오류 화면, 예상과 다른 응답, 본문이 빈 기사 | 홈페이지 점검 중이거나 구조가 바뀐 경우. `python -m collector check`로 어느 부분인지 확인 |
| `collect_not_found` | 수집 | 삭제되었거나 없는 기사 | 기사 번호 확인, 다시 검색 |
| `translate_auth` | 번역·교정 | API 키가 틀렸거나 권한 없음 | `.env`의 해당 키 확인(Claude/OpenAI/Gemini) |
| `translate_rate_limit` | 번역·교정 | 사용 한도 초과(무료 사용량 포함) | 잠시 뒤 다시 시도, 요금·한도 확인. 실패한 단계부터 이어서 진행됨 |
| `translate_model` | 번역·교정 | 모델 이름이 틀림 | `.env`의 `TRANSLATE_MODEL`/`PROOFREAD_MODEL` 확인 (비우면 서비스 기본 모델) |
| `translate_bad_request` | 번역·교정 | 요청 거부(잔액 부족 등) | 메시지의 원인 확인, 결제·크레딧 확인 |
| `translate_too_long` | 번역·교정 | 기사가 너무 길어 응답이 끊김 | 다시 시도. 반복되면 개발자에게 문의(문단 묶음 크기 조정) |
| `translate_bad_output` | 번역·교정 | 모델이 형식에 맞지 않는 결과를 3번 연속 돌려줌 | 다시 시도. 같은 기사에서 반복되면 `force`로 처음부터 |
| `translate_setup` | 번역·교정 | 패키지 미설치, `TRANSLATE_PROVIDER`·`PROOFREAD_PROVIDER` 값 오류(`anthropic`·`openai`·`gemini`만 가능) | `pip install -r requirements.txt`, `.env` 확인 |
| `publish_*` / 게시 결과의 `failed_stage` | 게시 | 아래 "게시 실패" 참고 | |
| `glossary` | 용어표 | 용어표 파일 없음·손상, 잘못된 직제기구표 업로드 | 아래 "용어표" 참고 |
| `validation` | 요청 | 날짜 형식, 기간(최대 31일), 기사 번호 불일치 등 | 메시지의 항목 수정 |
| `not_found` | 요청 | 없는 기사·작업·초안 | 서버를 다시 켜면 작업 기록은 사라짐(초안은 남음) |
| `internal` | 서버 | 예기치 못한 오류 | `logs/app.log`를 확인하고 개발자에게 전달 |

## 게시 실패

게시는 실패해도 HTTP 200이며 결과의 `status`가 `failed`(재시도 가능) 또는 `unknown`(글이 만들어졌는지 확인 못 함)입니다. **재시도는 같은 승인본을 다시 게시하면 됩니다.** 같은 승인본은 새 글을 만들지 않고, 이미 올린 사진은 다시 올리지 않습니다.

| `failed_stage` | 의미 | 조치 |
| --- | --- | --- |
| `validate` | 승인본에 문제가 있음 | ① 담당자 확인 표시(`<mark>`)가 남음 → 모두 확정한 뒤 다시 ② **더 최신 승인본(vN)이 이미 게시됨** → 최신 승인본을 보냄 ③ 제목·본문이 비어 있음 |
| `connect` | WordPress에 연결·로그인 못 함 | WordPress가 켜져 있는지(`wp.ps1 status`), `.env`의 `WP_BASE_URL`·`WP_USER`·`WP_APP_PASSWORD` 확인. 로그인 오류면 비밀번호를 `wp.ps1 setup`으로 다시 발급 |
| `media_upload` | 사진 업로드 실패 | 사진 파일이 없거나(기사를 다시 가져오기), `data/` 밖의 파일이거나 이미지가 아니면 거부됨. WordPress가 크기 한도(HTTP 413)를 알리면 `wordpress/uploads.ini`의 한도를 늘리고 다시 시작 |
| `category` | 카테고리 확인·생성 실패 | 게시 계정이 편집자 이상 권한인지 확인 |
| `create_post` | 글 만들기 실패 | 메시지의 WordPress 응답 확인. `unknown`이면 WordPress 관리자 화면에서 글이 이미 있는지 확인한 뒤 재시도(재시도 때 서버가 먼저 확인함) |

게시 후에는 서버가 글을 다시 읽어 승인본과 대조합니다(`python -m publisher publish` 사용 시 "결과 대조" 출력). 다르면 어느 항목(제목·사진 수·캡션·문단)이 다른지 알려 줍니다.

## WordPress가 안 열릴 때 (Docker)

| 증상 | 조치 |
| --- | --- |
| `WordPress에 연결하지 못했습니다` / 응답을 받지 못했습니다 | `.\wordpress\wp.ps1 start`. **WSL의 Docker를 쓰면** 열린 창이 없을 때 WSL과 컨테이너가 꺼질 수 있음(PC를 다시 켠 뒤에도) |
| `Docker를 찾을 수 없습니다` | Docker Desktop을 설치·실행하거나 WSL에 Docker를 설치. 안 되면 다른 WordPress에 연결(`wordpress/README.md`) |
| 로그인 오류(401) | `wp.ps1 setup`으로 게시용 비밀번호를 다시 발급해 `.env`에 입력 |
| 처음부터 다시 | `.\wordpress\wp.ps1 reset` 후 `.\wordpress\wp.ps1 up` (WordPress 데이터가 모두 삭제됨) |

## 서강대 홈페이지 수집이 안 될 때

| 증상 | 조치 |
| --- | --- |
| `[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate` | 서강대 서버가 중간 인증서를 보내지 않는 문제. `collector/certs/`의 인증서 파일이 있는지 확인(기본 포함됨). 서강대가 인증서 발급처를 바꿨다면 새 중간 인증서(.pem)를 그 폴더에 추가 |
| `HTTP 403` | `.env`의 `HTTP_USER_AGENT`를 확인하거나 잠시 뒤 다시 |
| 목록은 나오는데 기사 본문이 비었다고 함 | 홈페이지 구조 변경 가능성. `python -m collector check`로 점검 |
| 정기 감시가 신규 기사를 못 찾음 | `GET /watch/status`의 `last_error` 확인. 감시는 처음 켠 시각 이후에 올라온 기사만 셈 |

## 번역·교정

- **수집 결과가 이상하다면(캡션이 사진에 안 붙었다 등)**: 수집 규칙을 고친 뒤에는 이미 저장된 결과가 옛 규칙으로 만든 것이므로 `python -m translation run <기사번호> --force`(또는 `python -m collector fetch <기사번호> --force`)로 다시 받아야 반영됩니다. 사진 파일은 다시 받지 않습니다.
- **실패해도 처음부터 다시 하지 않습니다.** 번역·교정은 단계별로 저장되어 실패한 단계부터 이어집니다. 모델을 바꿨거나 처음부터 다시 하려면 `--force`(화면에서는 `force=true`).
- **담당자 확인 항목이 너무 많거나 이상할 때**: 공식 영문명이 불확실한 이름만 표시되는 것이 정상입니다. 서강대 조직이 용어표에 없으면 직제기구표를 갱신하세요.
- **무료 모델(Gemini)로 시험 중이라면**: 번역 품질·확인 항목 정확도가 Claude/ChatGPT와 다를 수 있고, 무료 사용량을 넘으면 `translate_rate_limit`이 납니다.

## 용어표

| 증상 | 조치 |
| --- | --- |
| `용어표 파일(glossary/glossary.json)이 없습니다` | 화면의 용어표 갱신에서 직제기구표를 올리거나 `python -m glossary.build` |
| `용어표 파일이 손상되었습니다` | 용어표 갱신 화면의 "이전 버전으로 되돌리기"(`glossary/history/`) 또는 `python -m glossary.build` |
| 업로드가 거부됨 | 엑셀(.xlsx)이 아님, `조직도` 시트 없음, 항목이 너무 적음(20개 미만), 10MB 초과 중 하나. 메시지에 이유가 나옴 |
| 적용했는데 이전 초안에 반영 안 됨 | 정상. 용어표는 **이후 번역부터** 반영되고 이미 만든 초안은 바뀌지 않음. 다시 하려면 `force` |

## 서버(API)

- **서버를 다시 켜면** 진행 중이던 번역 작업 기록은 사라집니다. 저장된 초안은 남아 있고, 번역을 다시 시작하면 이미 끝난 단계는 건너뜁니다.
- **같은 기사의 번역을 두 번 누르면** 새로 시작하지 않고 진행 중인 작업을 돌려줍니다. **같은 기사를 동시에 게시해도** 한 번에 하나씩 처리되어 글이 두 번 만들어지지 않습니다. (서버가 한 개일 때. 서버를 여러 개 띄우면 보장되지 않음)
- `.env`에 잘못된 값(숫자 자리에 글자, 감시 간격 60초 미만 등)이 있으면 서버가 켜지기 전에 어느 항목인지 알려 줍니다.
- 지금 **샘플 모드**인지는 `GET /health`의 `mode`와 응답 헤더 `X-GY-Mode`로 확인합니다. 샘플 모드는 실제 동작을 하지 않습니다.
