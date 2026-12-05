// 데스크톱 앱 안에서 열면 설정·시험용 WordPress 안내와 앱 기준의 문제 해결 방법을 함께 보여 준다.
const APP_SETTINGS = `
      <section class="panel guide-section" aria-labelledby="guide-settings">
        <h2 id="guide-settings">설정과 게시할 곳</h2>
        <ul>
          <li>API 키, 번역·교정 서비스, 게시할 WordPress는 메뉴의 <strong>설정…</strong>에서 바꿉니다(Windows: 파일 → 설정…, Mac: 서강 기사 편집실 → 설정…). 바꾼 뒤 <strong>저장하고 다시 시작</strong>을 누릅니다.</li>
          <li>평가판에는 팀이 평가 전용으로 발급한 API 키가 들어 있을 수 있습니다. 설정 창 위쪽에 평가용 키 안내가 보이면 키를 입력하지 않아도 번역할 수 있습니다. 사용 한도를 넘었거나 사용 기간이 끝났을 때, 실제 업무에 쓸 때는 설정의 API 키 칸에 본인 키를 입력해 교체합니다.</li>
          <li>게시할 곳은 기본으로 <strong>앱 안의 시험용 WordPress</strong>입니다. 앱이 이 PC 안에서 함께 켜고 게시 계정까지 연결하므로 따로 입력할 것이 없습니다. 이 PC에서만 볼 수 있고 실제 홈페이지에는 올라가지 않습니다. 메뉴의 <strong>도움말 → 시험용 WordPress 열기</strong>로 사이트를 엽니다.</li>
          <li>운영 중인 다른 WordPress에 올릴 때만 설정에서 <strong>다른 WordPress 사이트</strong>를 골라 주소·게시용 계정·애플리케이션 비밀번호를 입력하고 <strong>연결 확인</strong>을 누릅니다.</li>
        </ul>
      </section>`;

export function showGuide(container) {
  const inApp = !!globalThis.editorialDesktop;
  container.innerHTML = `
    <article class="user-guide" aria-labelledby="guide-title">
      <header class="page-heading">
        <div><h1 id="guide-title">사용 설명서</h1>
          <p>서강대 국문 기사를 영문으로 번역하고, 직접 검토한 뒤 WordPress에 게시합니다.</p>
        </div>
      </header>

      <section class="panel guide-section" aria-labelledby="guide-publish">
        <h2 id="guide-publish">기사 한 건 게시하기</h2>
        <ol class="guide-steps">
          <li><h3>기사 찾기</h3><p><a href="#/">기사 검색</a>에서 원문 게시일과 게시판을 선택하고 <strong>기사 검색</strong>을 누릅니다. 시작일과 종료일을 포함해 최대 31일까지 조회할 수 있습니다. <strong>오늘</strong>을 누르면 오늘 게시된 기사만 조회합니다. 목록에서 기사 제목을 눌러 엽니다.</p></li>
          <li><h3>영문 초안 만들기</h3><p><strong>번역 시작</strong>을 누르면 원문을 수집하고 번역·교정합니다. 진행 표시가 끝나면 국문 원문과 영문 초안을 한 화면에서 볼 수 있습니다. 이미 만들어진 초안은 목록에서 <strong>검토하기</strong>로 열 수 있습니다.</p></li>
          <li><h3>초안 검토하기</h3><p>국문 원문과 영문 제목·본문·캡션을 대조하고, 수정한 내용은 <strong>편집 저장</strong>으로 저장합니다. <strong>명칭 확인</strong>에 항목이 있으면 <strong>위치 보기</strong>로 표시된 부분을 찾습니다. 후보와 제공된 출처를 확인한 뒤 영문명을 입력하고 아래 버튼 중 하나를 누릅니다. 확인 항목이 남아 있으면 승인할 수 없습니다.</p>
            <ul>
              <li><strong>이 기사만 확정</strong>: 이 기사에만 적용합니다. 입력칸에서 Enter를 눌러도 같습니다.</li>
              <li><strong>저장하고 확정</strong>: <a href="#/glossary">용어 관리</a>의 확인된 명칭에 저장해 다음 번역부터 같은 영문명을 씁니다.</li>
              <li><strong>확정</strong>: 직제기구표에 있는 이름에 표시됩니다. 이 기사에만 적용하며, 공식 명칭이 바뀌었다면 용어 관리에서 직제기구표를 갱신합니다.</li>
            </ul>
            <p>본문에 표시된 위치가 없다는 안내가 있으면, 다른 영문명을 쓸 때는 본문을 직접 고친 뒤 확정합니다.</p></li>
          <li><h3>미리보고 게시하기</h3><p><strong>미리보기</strong>에서 제목·본문·사진·캡션을 확인한 뒤 <strong>승인 및 게시</strong>를 누릅니다. <strong>게시 완료</strong>가 표시되면 <strong>게시된 기사 보기</strong>를 열고 WordPress의 기사와 미리보기 내용을 대조합니다.</p></li>
        </ol>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-bulk">
        <h2 id="guide-bulk">여러 건 번역하기</h2>
        <ol class="guide-steps">
          <li><h3>기사 선택하기</h3><p><a href="#/">기사 검색</a> 목록에서 기사 앞의 상자를 선택합니다. 맨 위 상자는 번역할 수 있는 기사를 모두 선택합니다. 번역 중이거나 이미 번역·게시한 기사는 선택할 수 없습니다. 처리 상태 필터를 바꿔 목록에서 사라진 기사는 선택이 해제됩니다.</p></li>
          <li><h3>번역 요청하기</h3><p><strong>번역하기</strong>를 누르고 건수를 확인합니다. 건수만큼 번역 API 비용이 발생하며, 많이 요청하면 사용 한도에 걸릴 수 있습니다. 다른 화면으로 가거나 브라우저를 닫아도 접수된 번역은 서버에서 계속됩니다.</p></li>
          <li><h3>결과 확인하기</h3><p><a href="#/progress">현재 진행상황</a>에서 번역이 끝난 기사를 <strong>검토하기</strong>로 열어 한 건씩 검토하고 승인합니다.</p></li>
        </ol>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-features">
        <h2 id="guide-features">화면별 기능</h2>
        <dl class="guide-details">
          <dt><a href="#/">기사 검색</a></dt>
          <dd>게시일을 최신순이나 오래된순으로 정렬할 수 있습니다. <strong>처리 상태</strong>에서 <strong>검토 대기</strong>를 선택하면 현재 검색 기간과 게시판에 해당하는 검토 대기 기사만 표시됩니다.</dd>
          <dt><a href="#/progress">현재 진행상황</a></dt>
          <dd><p>번역을 시작한 기사를 날짜 제한 없이 모두 보여 줍니다. 번역 중이거나 게시 중인 기사는 자동으로 갱신됩니다.</p>
            <ul>
              <li><strong>전체 · 번역 중 · 승인 대기 · 게시 완료 · 실패·확인 필요</strong> 버튼으로 해당 단계의 기사만 봅니다.</li>
              <li>번역 시작순 또는 원문 게시일순으로 정렬할 수 있습니다.</li>
              <li>번역에 실패했거나 중단된 기사는 <strong>다시 시도</strong>를 누릅니다.</li>
              <li>게시 결과를 확인한 기사는 <strong>확인 완료</strong>를 누르면 이 목록에서 빠집니다. 기사와 WordPress의 글은 지워지지 않고, 기사 검색에서 계속 볼 수 있습니다.</li>
            </ul></dd>
          <dt><a href="#/watch">오늘 새로 발견한 기사</a></dt>
          <dd>플로팅 창의 <strong>신규 기사</strong>를 누르면 열립니다. 한국 시각 기준 오늘 발견한 기사 중 번역을 시작하지 않은 기사만 보여 주며, 여러 건을 선택해 번역할 수 있습니다.</dd>
          <dt><a href="#/glossary">용어 관리</a></dt>
          <dd><ul>
            <li><strong>확인된 명칭</strong>은 이후 번역에 쓰입니다. 한글명과 영문명을 입력하고 <strong>저장</strong>을 누릅니다. <strong>미리보기</strong>에서 목록을 열어 수정하거나 삭제하고, <strong>내보내기</strong>로 Excel 파일을 내려받을 수 있습니다. 같은 한글명이 이미 있으면 기존 영문명을 유지할지 새 영문명으로 대체할지 선택합니다.</li>
            <li><strong>부서명 용어표</strong>에서 직제기구표 Excel 파일을 고르고 <strong>변경 내역 미리보기</strong>를 누릅니다. 추가·변경·삭제 내용을 확인하고 <strong>이 파일 적용</strong>을 선택합니다. 이전 목록은 <strong>갱신 이력</strong>에서 되돌릴 수 있습니다.</li>
            <li><strong>인명 표기표</strong>의 Excel 파일에는 한글명, 영문명, 구분용 직함, 출처 URL을 순서대로 적습니다. <strong>인명 변경 내역 미리보기</strong>에서 변경 내용을 확인하고 <strong>인명 표기표 적용</strong>을 누르면 기존 인명 목록 전체가 교체됩니다.</li>
          </ul></dd>
          <dt id="guide-desktop-title" tabindex="-1">플로팅 창</dt>
          <dd>웹앱 상단의 <strong>플로팅 창</strong> 버튼으로 켜고 끕니다. 앱에서 연결을 요청하면 승인해 주세요. 창이 열리지 않으면 아래 설치·연결 안내를 확인합니다. 창 왼쪽 위의 <strong>S</strong>는 기사 검색을 엽니다. <strong>신규 기사</strong>는 오늘 새로 발견한 기사가 있으면 오른쪽에 <strong>NEW</strong>가 표시되고, 눌러서 목록을 확인하면 사라집니다. 그 아래 <strong>번역 중</strong>·<strong>승인 대기</strong>·<strong>게시 완료</strong>·<strong>실패·확인 필요</strong>는 현재 진행상황의 단계별 건수이며, 누르면 해당 단계 목록이 웹앱에서 열립니다. 창은 30초마다 갱신됩니다.
            ${inApp ? '<p>메인 창의 <strong>×</strong>를 누르면 창이 숨겨지고 플로팅 창은 계속 표시됩니다. 플로팅 창에서 항목을 누르면 메인 창이 다시 열립니다. 프로그램을 끝내려면 Windows의 <strong>파일 → 종료</strong> 또는 Mac의 <strong>서강 기사 편집실 → 종료</strong>를 선택합니다.</p>' : ''}
            <div data-guide-desktop></div></dd>
        </dl>
      </section>

      ${inApp ? APP_SETTINGS : ''}

      <section class="panel guide-section" aria-labelledby="guide-operation">
        <h2 id="guide-operation">서비스 운영 방식</h2>
        <ul>
          <li>정기 감시는 기본 10분마다 서강대 게시판을 확인합니다. 날짜와 오늘 집계는 한국 시각 기준입니다.</li>
          <li>WordPress 게시 요청은 담당자가 <strong>승인 및 게시</strong>를 눌렀을 때 전송합니다. 편집 내용은 ${inApp ? '이 앱(이 PC)에' : '사용한 브라우저에'} 저장됩니다. 승인본은 게시를 요청할 때 서버에도 저장되어 다른 PC에서도 다시 게시할 수 있습니다.</li>
          <li>게시를 요청한 뒤에는 다른 화면으로 가도 게시가 계속되며 <strong>게시 중</strong>으로 표시됩니다.</li>
          <li>기사 검색, 현재 진행상황, 기사 화면을 열면 게시한 글이 홈페이지에 남아 있는지 확인합니다.</li>
          <li>업데이트한 용어표는 이후 번역에 적용됩니다. 이미 작성된 초안은 검토 화면에서 확인하고 필요한 부분을 수정합니다.</li>
        </ul>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-recovery">
        <h2 id="guide-recovery">문제가 생겼을 때</h2>
        <dl class="guide-details">
          <dt>번역이 실패했어요</dt>
          <dd>화면에 표시된 원인을 확인하고 문제가 해결되면 <strong>번역 시작</strong>을 다시 누릅니다. 현재 진행상황에서는 <strong>다시 시도</strong>를 누릅니다. <strong>번역 중단</strong>은 번역 도중 서버가 꺼진 경우이며 같은 방법으로 다시 시작합니다. API 키 오류나 사용 한도 초과가 표시되면 ${inApp ? '메뉴의 <strong>설정…</strong>에서 본인 API 키로 교체한 뒤 다시 시도합니다.' : '운영 담당자에게 키와 요금·한도 확인을 요청합니다.'}</dd>
          <dt>교정이 실패했다는 안내가 보여요</dt>
          <dd>화면에는 1차 번역이 표시됩니다. <strong>교정 다시</strong>를 눌러 교정 결과를 받은 뒤 내용을 검토합니다.</dd>
          <dt>게시 실패 또는 게시 결과 확인 필요가 표시돼요</dt>
          <dd>표시된 실패 단계와 원인을 확인하고 <strong>게시 재시도</strong>를 누릅니다. 결과를 확인할 수 없었던 경우 서버가 기존 WordPress 글을 확인합니다. 재시도는 저장된 같은 승인본을 사용합니다. 승인했던 브라우저가 아니면 <strong>다시 게시</strong>가 표시됩니다. 제목이나 본문을 수정하려면 편집 화면으로 돌아가 미리보기에서 다시 승인합니다.${inApp ? ' “WordPress에 연결하지 못했습니다(http://127.0.0.1…)”가 보이면 앱 안의 시험용 WordPress가 꺼진 것입니다. 앱을 종료했다가 다시 실행한 뒤 <strong>게시 재시도</strong>를 누릅니다. 이미 올린 글은 남아 있고 글이 두 개 생기지 않습니다.' : ''}</dd>
          <dt>홈페이지에 없음이 표시돼요</dt>
          <dd>게시한 글이 WordPress에서 삭제되었거나 휴지통·비공개·임시글 상태입니다. 일부러 내린 글이 아니라면 <strong>다시 게시</strong>를 누릅니다. 승인했던 내용 그대로 올리며 번역은 다시 하지 않습니다. 휴지통·비공개·임시글은 새 글을 만들지 않고 같은 글을 다시 공개합니다. 이 기능이 생기기 전에 게시한 기사는 승인했던 브라우저에서만 다시 게시할 수 있습니다.</dd>
          <dt>홈페이지 확인 불가가 표시돼요</dt>
          <dd>WordPress에 연결하지 못해 글이 남아 있는지 알 수 없는 상태입니다. 삭제된 것은 아닙니다. ${inApp ? '앱 안의 시험용 WordPress를 쓰면 앱을 종료했다가 다시 실행합니다. 다른 WordPress 사이트를 쓰면 사이트가 열리는지 운영 담당자에게 확인한 뒤 화면을 새로고침합니다.' : 'WordPress가 실행 중인지 운영 담당자에게 확인한 뒤 화면을 새로고침합니다.'}</dd>
          <dt>서버에 연결할 수 없어요</dt>
          <dd>${inApp ? '앱을 종료했다가 다시 실행합니다. 계속되면 메뉴의 <strong>도움말 → 로그 폴더 열기</strong>에서 로그를 운영 담당자에게 보냅니다.' : '서버가 실행 중인지 운영 담당자에게 확인한 뒤 <strong>다시 연결</strong>을 누르거나 브라우저를 새로고침합니다.'}</dd>
        </dl>
      </section>
    </article>`;
}
