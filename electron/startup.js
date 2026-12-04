// 서버가 켜지는 동안과 시작에 실패했을 때 보여 주는 화면
const query = new URLSearchParams(location.search);
const failed = query.get('state') === 'error';
document.querySelector('#message').textContent = query.get('message') || '';
document.querySelector('#message').classList.toggle('error', failed);
document.querySelector('#spinner').hidden = failed;
document.querySelector('#actions').hidden = !failed;
document.querySelector('#retry').onclick = () => window.editorialDesktop.retry();
document.querySelector('#settings').onclick = () => window.editorialDesktop.openSettings();
document.querySelector('#logs').onclick = () => window.editorialDesktop.openLogs();
