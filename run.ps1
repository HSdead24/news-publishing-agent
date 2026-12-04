# 서강 기사 편집실을 한 번에 실행한다 (Windows PowerShell). macOS·Linux는 run.sh를 쓴다.
#
#   .\run.ps1              .env 설정대로 실행 (API_MODE=live면 실제 수집·번역·게시)
#   .\run.ps1 sample       샘플 모드 (API 키 없이 화면 확인)
#   .\run.ps1 -Desktop     플로팅 창(Electron)도 함께 실행 (sample과 같이 쓸 수 있음)
#   .\run.ps1 -NoOpen      브라우저를 자동으로 열지 않음
#   .\run.ps1 -StopWordPress   Ctrl+C로 끌 때 WordPress도 함께 끔 (데이터·게시용 비밀번호는 유지)
#
# Ctrl+C 한 번으로 API 서버·웹앱·플로팅 창을 모두 끈다. -StopWordPress가 없으면 WordPress는 켜 둔다.
param(
    [Parameter(Position = 0)]
    [ValidateSet('', 'sample', 'live')]
    [string]$Mode = '',
    [switch]$Desktop,
    [switch]$NoOpen,
    [switch]$StopWordPress
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Fail($msg) { Write-Host "[run] $msg" -ForegroundColor Red; exit 1 }
function Note($msg) { Write-Host "[run] $msg" }

# .env에서 비밀이 아닌 설정값 하나만 읽는다 (환경변수가 있으면 그것이 우선)
function Get-Setting($name) {
    $v = [Environment]::GetEnvironmentVariable($name)
    if (-not $v -and (Test-Path .env)) {
        $line = Get-Content .env -Encoding UTF8 | Where-Object { $_ -match "^$name=" } | Select-Object -Last 1
        if ($line) { $v = (($line -replace "^$name=", '') -replace '\s*#.*$', '').Trim().Trim('"').Trim("'") }
    }
    $v
}
function Test-PortBusy([int]$port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $port); $true } catch { $false } finally { $c.Close() }
}
function Test-Url($url) {
    try { Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3 | Out-Null; $true }
    catch { [bool]$_.Exception.Response }  # HTTP 오류라도 응답이 오면 켜져 있는 것
}
function Wait-Url($url, [int]$seconds, $proc) {
    for ($i = 0; $i -lt $seconds; $i++) {
        if ($proc.HasExited) { return $false }
        if (Test-Url $url) { return $true }
        Start-Sleep -Seconds 1
    }
    $false
}
function Stop-Tree($proc) {
    # npm.cmd가 띄운 node까지 함께 끈다 (Ctrl+C 때 나오는 '일괄 작업을 끝내시겠습니까' 질문도 정리됨)
    if ($proc -and -not $proc.HasExited) { cmd /c "taskkill /PID $($proc.Id) /T /F >nul 2>&1" }
}

# ── 준비 확인 ─────────────────────────────────────────
$py = '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { Fail "가상환경(.venv)이 없습니다. docs/run.md의 '처음 한 번 준비'를 먼저 진행하세요." }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Fail 'Node.js를 찾을 수 없습니다. Node.js 22.12 이상을 설치하세요.' }
if (-not (Test-Path .env)) { Note '.env가 없습니다. 샘플 모드가 아니면 copy .env.example .env 후 값을 채우세요.' }

if ($Mode) { $env:API_MODE = $Mode }
$Mode = Get-Setting 'API_MODE'
$Mode = if ($Mode) { $Mode.ToLower() } else { 'live' }
$apiPort = Get-Setting 'API_PORT'
if (-not $apiPort) { $apiPort = '8000' }
$env:API_PORT = $apiPort
$webPort = 5173
$apiUrl = "http://127.0.0.1:$apiPort"
$webUrl = "http://127.0.0.1:$webPort"

if (Test-PortBusy $apiPort) { Fail "포트 ${apiPort}를 이미 사용 중입니다. 다른 창의 API 서버를 끄거나 netstat -ano | findstr :$apiPort 로 확인하세요." }
if (Test-PortBusy $webPort) { Fail "포트 ${webPort}를 이미 사용 중입니다. 다른 창의 웹앱을 끄거나 netstat -ano | findstr :$webPort 로 확인하세요." }

$apps = @('webapp')
if ($Desktop) { $apps += 'electron' }
foreach ($app in $apps) {
    if (-not (Test-Path "$app\node_modules")) {
        Note "$app 패키지를 설치합니다 (처음 한 번)"
        & npm.cmd --prefix $app ci
        if ($LASTEXITCODE -ne 0) { Fail "$app 패키지 설치에 실패했습니다. 위 메시지를 확인하세요." }
    }
}

# live 모드면 시험용 WordPress가 켜져 있는지 보고, 설치된 적이 있으면 다시 켠다 (비밀번호는 바뀌지 않음)
if ($Mode -eq 'live') {
    $wpUrl = Get-Setting 'WP_BASE_URL'
    if (-not $wpUrl) {
        Note '주의: .env에 WP_BASE_URL이 없어 게시 기능을 쓸 수 없습니다.'
    } elseif (-not (Test-Url $wpUrl)) {
        if (Test-Path 'wordpress\.env.local') {
            Note 'WordPress가 꺼져 있어 다시 켭니다'
            try { & .\wordpress\wp.ps1 start } catch { Note "주의: WordPress를 켜지 못했습니다. 게시는 실패합니다. ($($_.Exception.Message))" }
        } else {
            Note "주의: WordPress($wpUrl)에 연결되지 않습니다. 게시하려면 Docker를 켜고 .\wordpress\wp.ps1 start"
        }
    }
}

# ── 실행 ──────────────────────────────────────────────
$procs = @()
try {
    Note "API 서버 시작 ($Mode 모드) → $apiUrl"
    $api = Start-Process -FilePath $py -ArgumentList '-m', 'api' -NoNewWindow -PassThru
    $procs += $api
    if (-not (Wait-Url "$apiUrl/health" 60 $api)) { Fail 'API 서버가 시작되지 않았습니다. 위 오류 메시지를 확인하세요.' }

    Note "웹앱 시작 → $webUrl"
    $env:VITE_API_URL = $apiUrl
    $web = Start-Process -FilePath 'npm.cmd' -ArgumentList '--prefix', 'webapp', 'run', 'dev' -NoNewWindow -PassThru
    $procs += $web
    if (-not (Wait-Url $webUrl 60 $web)) { Fail '웹앱이 시작되지 않았습니다. 위 오류 메시지를 확인하세요.' }

    if ($Desktop) {
        Note '플로팅 창 시작'
        $env:EDITORIAL_API_URL = $apiUrl
        $env:EDITORIAL_WEB_URL = $webUrl
        $procs += Start-Process -FilePath 'npm.cmd' -ArgumentList '--prefix', 'electron', 'start' -NoNewWindow -PassThru
    }

    if (-not $NoOpen) { Start-Process $webUrl }

    Write-Host ''
    Write-Host '=================================================='
    Write-Host " 서강 기사 편집실 실행 중 ($Mode 모드)"
    Write-Host "   웹앱      $webUrl"
    Write-Host "   API 서버  $apiUrl  (상태: $apiUrl/health)"
    if ($StopWordPress) { Write-Host ' 끄려면 이 창에서 Ctrl+C (WordPress도 함께 끔)' } else { Write-Host ' 끄려면 이 창에서 Ctrl+C' }
    Write-Host '=================================================='

    # API 서버나 웹앱 중 하나가 멈추면 나머지도 정리한다 (플로팅 창은 ×로 따로 닫아도 됨)
    while (-not $api.HasExited -and -not $web.HasExited) { Start-Sleep -Seconds 2 }
    Fail 'API 서버 또는 웹앱이 종료되어 나머지도 끕니다. 위 메시지를 확인하세요.'
} finally {
    Write-Host ''
    Note '종료합니다'
    foreach ($p in $procs) { Stop-Tree $p }
    # -StopWordPress: WordPress도 끈다. 한 번도 설치하지 않았으면(.env.local 없음) 건드리지 않는다
    if ($StopWordPress -and (Test-Path 'wordpress\.env.local')) {
        Note 'WordPress를 끕니다 (데이터·비밀번호 유지, 잠시 기다리세요)'
        try { & .\wordpress\wp.ps1 down } catch { Note "주의: WordPress를 끄지 못했습니다. .\wordpress\wp.ps1 down 을 직접 실행하세요. ($($_.Exception.Message))" }
    }
}
