export function showGuide(container) {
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
          <li><h3>기사 찾기</h3><p><a href="#/">기사 검색</a>에서 원문 게시일과 게시판을 선택하고 <strong>기사 검색</strong>을 누릅니다. 시작일과 종료일을 포함해 최대 31일까지 조회할 수 있습니다. 목록에서 기사 제목을 눌러 엽니다.</p></li>
          <li><h3>영문 초안 만들기</h3><p><strong>번역 시작</strong>을 누르면 원문을 수집하고 번역·교정합니다. 진행 표시가 끝나면 국문 원문과 영문 초안을 한 화면에서 볼 수 있습니다. 이미 만들어진 초안은 목록에서 <strong>검토하기</strong>로 열 수 있습니다.</p></li>
          <li><h3>초안 검토하기</h3><p>국문 원문과 영문 제목·본문·캡션을 대조하고, 수정한 내용은 <strong>편집 저장</strong>으로 저장합니다. <strong>명칭 확인</strong>에 항목이 있으면 <strong>위치 보기</strong>로 표시된 부분을 찾습니다. 후보와 제공된 출처를 확인한 뒤 영문명을 입력하고 <strong>확정</strong>을 누릅니다. 확인 항목이 남아 있으면 승인할 수 없습니다.</p></li>
          <li><h3>미리보고 게시하기</h3><p><strong>미리보기</strong>에서 제목·본문·사진·캡션을 확인한 뒤 <strong>승인 및 게시</strong>를 누릅니다. <strong>게시 완료</strong>가 표시되면 <strong>게시된 기사 보기</strong>를 열고 WordPress의 기사와 미리보기 내용을 대조합니다.</p></li>
        </ol>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-features">
        <h2 id="guide-features">화면별 기능</h2>
        <dl class="guide-details">
          <dt><a href="#/">기사 검색</a></dt>
          <dd>게시일을 최신순이나 오래된순으로 정렬할 수 있습니다. <strong>처리 상태</strong>에서 <strong>검토 대기</strong>를 선택하면 현재 검색 기간과 게시판에 해당하는 검토 대기 기사만 표시됩니다.</dd>
          <dt><a href="#/watch">신규 기사</a></dt>
          <dd>한국 시각 기준 오늘 발견한 기사 중 번역을 시작하지 않은 기사를 표시합니다. 상단의 <strong>국문 기사</strong> 링크로 서강대 미디어센터를 열 수 있습니다.</dd>
          <dt><a href="#/glossary">용어 관리</a></dt>
          <dd><ul>
            <li><strong>확인된 명칭</strong>은 이후 번역에 쓰입니다. 한글명과 영문명을 입력하고 <strong>저장</strong>을 누릅니다. <strong>미리보기</strong>에서 목록을 열어 수정하거나 삭제하고, <strong>내보내기</strong>로 Excel 파일을 내려받을 수 있습니다. 같은 한글명이 이미 있으면 기존 영문명을 유지할지 새 영문명으로 대체할지 선택합니다.</li>
            <li><strong>부서명 용어표</strong>에서 직제기구표 Excel 파일을 고르고 <strong>변경 내역 미리보기</strong>를 누릅니다. 추가·변경·삭제 내용을 확인하고 <strong>이 파일 적용</strong>을 선택합니다. 이전 목록은 <strong>갱신 이력</strong>에서 되돌릴 수 있습니다.</li>
            <li><strong>인명 표기표</strong>의 Excel 파일에는 한글명, 영문명, 구분용 직함, 출처 URL을 순서대로 적습니다. <strong>인명 변경 내역 미리보기</strong>에서 변경 내용을 확인하고 <strong>인명 표기표 적용</strong>을 누르면 기존 인명 목록 전체가 교체됩니다.</li>
          </ul></dd>
          <dt id="guide-desktop-title" tabindex="-1">플로팅 창</dt>
          <dd>웹앱 상단의 <strong>플로팅 창</strong> 버튼으로 켜고 끕니다. 앱에서 연결을 요청하면 승인해 주세요. 창이 열리지 않으면 아래 설치·연결 안내를 확인합니다. 창의 <strong>신규 기사</strong>와 <strong>검토 대기</strong>를 누르면 웹앱에서 해당 화면이 열립니다.
            <div data-guide-desktop></div></dd>
        </dl>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-operation">
        <h2 id="guide-operation">서비스 운영 방식</h2>
        <ul>
          <li>정기 감시는 기본 10분마다 서강대 게시판을 확인합니다. 날짜와 오늘 집계는 한국 시각 기준입니다.</li>
          <li>WordPress 게시 요청은 담당자가 <strong>승인 및 게시</strong>를 눌렀을 때 전송합니다. 편집 내용과 승인본은 사용한 브라우저에 저장됩니다. 게시 재시도는 승인했던 브라우저에서 진행합니다.</li>
          <li>업데이트한 용어표는 이후 번역에 적용됩니다. 이미 작성된 초안은 검토 화면에서 확인하고 필요한 부분을 수정합니다.</li>
        </ul>
      </section>

      <section class="panel guide-section" aria-labelledby="guide-recovery">
        <h2 id="guide-recovery">문제가 생겼을 때</h2>
        <dl class="guide-details">
          <dt>번역이 실패했어요</dt>
          <dd>화면에 표시된 원인을 확인하고 문제가 해결되면 <strong>번역 시작</strong>을 다시 누릅니다.</dd>
          <dt>교정이 실패했다는 안내가 보여요</dt>
          <dd>화면에는 1차 번역이 표시됩니다. <strong>교정 다시</strong>를 눌러 교정 결과를 받은 뒤 내용을 검토합니다.</dd>
          <dt>게시 실패 또는 게시 결과 확인 필요가 표시돼요</dt>
          <dd>표시된 실패 단계와 원인을 확인하고 <strong>게시 재시도</strong>를 누릅니다. 결과를 확인할 수 없었던 경우 서버가 기존 WordPress 글을 확인합니다. 재시도는 저장된 같은 승인본을 사용합니다. 제목이나 본문을 수정하려면 편집 화면으로 돌아가 미리보기에서 다시 승인합니다.</dd>
          <dt>서버에 연결할 수 없어요</dt>
          <dd>서버가 실행 중인지 운영 담당자에게 확인한 뒤 <strong>다시 연결</strong>을 누르거나 브라우저를 새로고침합니다.</dd>
        </dl>
      </section>
    </article>`;
}
