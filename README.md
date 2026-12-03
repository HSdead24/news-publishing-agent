# news-publishing-agent

국문 기사 영문 번역 및 담당자 승인 기반 게시 에이전트 (서강대학교 발전홍보팀 AI 에이전트 공모전)

> 초안입니다. 전체 실행 방법은 12/5에 `docs/run.md`로 정리합니다. 설계는 [DESIGN.md](docs/collaboration/DESIGN.md)를 참고하세요.
>
> **처음 보는 사람**: [문서안내.md](docs/collaboration/문서안내.md)(파일 지도). **웹앱 개발(LSJ)**: [LSJ전달사항.md](docs/collaboration/LSJ전달사항.md)부터.

## 구성

| 폴더 | 역할 |
| --- | --- |
| `collector/` | 서강 뉴스·피플·연구 성과 기사 수집, 신규 기사 정기 감시 |
| `translation/` | 직제기구표 용어 적용, Claude 번역, ChatGPT 교정 |
| `glossary/` | 직제기구표(xlsx) → 용어표(`glossary.json`) 변환·갱신 |
| `publisher/` | WordPress REST API 게시, 중복 방지 |
| `wordpress/` | 시험용 WordPress (Docker) |
| `api/` | 담당자 웹앱이 호출하는 HTTP 인터페이스 |
| `common/` | 설정, 공통 데이터 모델, SQLite 저장소, 로깅 |
| `contracts/` | 담당자 웹앱과 합의한 데이터 예시 |

## 준비

```bash
pip install -r requirements.txt
cp .env.example .env     # API 키 등을 채운다 (.env는 git에 올리지 않는다)
```

필요한 계정·키: Anthropic(Claude) API 키, OpenAI(ChatGPT) API 키, WordPress 게시용 계정.

## 용어표 갱신

직제기구표가 개편되면 새 xlsx를 `glossary/`에 넣고 실행합니다. 이전 용어표와 비교해 추가·변경·삭제 항목을 보여 줍니다.

```bash
python -m glossary.build              # 적용
python -m glossary.build --dry-run    # 변경 내역만 확인
```

## 테스트

```bash
python -m pytest
```
