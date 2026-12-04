# PyInstaller 설정: 데스크톱 앱에 넣을 서버 실행 파일을 만든다.
# 실행: python -m PyInstaller desktop/server.spec --noconfirm --distpath desktop/dist --workpath desktop/build
# 결과: desktop/dist/server/sogang-server(.exe) 와 _internal/ (한 폴더 방식: 시작이 빠르고, 종료 시 자식 프로세스가 남지 않음)
# 빌드한 OS용으로만 만들어진다 (Windows용은 Windows에서, macOS용은 macOS에서).
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

# 코드가 자기 폴더 기준으로 읽는 파일들 (원래 위치와 같은 상대 경로로 넣는다)
datas = [
    (str(ROOT / "contracts" / "*.json"), "contracts"),          # 샘플 모드 응답
    (str(ROOT / "collector" / "certs" / "*.pem"), "collector/certs"),  # 서강대 홈페이지 인증서 체인
    (str(ROOT / "glossary" / "glossary.json"), "glossary"),     # 기본 용어표 (첫 실행 때 사용자 폴더로 복사)
    (str(ROOT / "glossary" / "buildings.json"), "glossary"),
    (str(ROOT / "glossary" / "people.json"), "glossary"),
]

a = Analysis(
    [str(ROOT / "desktop" / "server.py")],
    pathex=[str(ROOT)],
    datas=datas,
    # uvicorn은 실행 방식(h11, asyncio 등)을 이름으로 불러오므로 하위 모듈을 모두 넣는다
    hiddenimports=collect_submodules("uvicorn"),
    excludes=["pytest", "tkinter", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="sogang-server", console=True,
          upx=False, codesign_identity=None)
coll = COLLECT(exe, a.binaries, a.datas, name="server", upx=False)
