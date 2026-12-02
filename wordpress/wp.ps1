# 시험용 WordPress 관리 (Windows PowerShell). Docker Desktop과 WSL 안의 Docker를 자동으로 구분해 쓴다.
#
#   .\wordpress\wp.ps1 up       # 시작하고 최초 설정까지 (처음 한 번이면 충분)
#   .\wordpress\wp.ps1 start    # PC를 다시 켠 뒤 등 이미 설정된 WordPress를 다시 시작
#   .\wordpress\wp.ps1 setup    # 설정만 다시 실행 (게시 비밀번호를 새로 발급)
#   .\wordpress\wp.ps1 status   # 상태 확인
#   .\wordpress\wp.ps1 logs
#   .\wordpress\wp.ps1 down     # 중지 (데이터 유지)
#   .\wordpress\wp.ps1 reset    # 중지하고 데이터까지 삭제 (처음부터 다시)
#
# Docker 선택: 1) Windows에서 `docker`가 동작하면 그것(Docker Desktop 등)  2) 아니면 WSL 안의 Docker
#   자동 선택이 틀렸다면 환경변수로 지정: $env:WP_DOCKER = 'native' 또는 'wsl'
# 비밀번호는 wordpress\.env.local에 자동으로 만들어진다(git에 올라가지 않음).
param(
    [Parameter(Position = 0)]
    [ValidateSet('up', 'start', 'setup', 'status', 'logs', 'down', 'reset')]
    [string]$Action = 'up'
)
$ErrorActionPreference = 'Stop'
$dir = $PSScriptRoot
$envFile = Join-Path $dir '.env.local'

function New-Secret {
    $bytes = New-Object byte[] 24
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', '').Substring(0, 24)
}

function Read-EnvFile {
    $h = @{}
    if (Test-Path $envFile) {
        foreach ($line in Get-Content $envFile -Encoding UTF8) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { $h[$Matches[1]] = $Matches[2].Trim() }
        }
    }
    $h
}

function Save-EnvFile($h) {
    $lines = $h.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)=$($_.Value)" }
    # LF 줄바꿈 + BOM 없음 (Docker Compose가 읽기 쉽게)
    [System.IO.File]::WriteAllText($envFile, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
}

function Initialize-Secrets {
    $h = Read-EnvFile
    $changed = $false
    foreach ($k in 'WP_DB_PASSWORD', 'WP_DB_ROOT_PASSWORD', 'WP_ADMIN_PASSWORD', 'WP_PUBLISHER_PASSWORD') {
        if (-not $h[$k]) { $h[$k] = New-Secret; $changed = $true }
    }
    foreach ($kv in @{ WP_PORT = '8080'; WP_URL = 'http://localhost:8080'; WP_ADMIN_USER = 'admin'; WP_PUBLISHER_USER = 'news-agent' }.GetEnumerator()) {
        if (-not $h[$kv.Key]) { $h[$kv.Key] = $kv.Value; $changed = $true }
    }
    if ($changed) { Save-EnvFile $h; Write-Host "비밀번호 파일을 만들었습니다: $envFile" }
}

function Invoke-Native([scriptblock]$cmd) {
    # Windows PowerShell 5.1은 docker가 진행 상황을 stderr로 내보내면 오류로 취급해 멈춘다.
    # 그래서 stderr를 오류로 보지 않고 종료 코드만으로 성공 여부를 판단한다.
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $cmd 2>&1 | ForEach-Object { "$_" } } finally { $ErrorActionPreference = $old }
}

function Get-DockerMode {
    if ($env:WP_DOCKER -eq 'native' -or $env:WP_DOCKER -eq 'wsl') { return $env:WP_DOCKER }
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        $null = Invoke-Native { docker info }
        if ($LASTEXITCODE -eq 0) { return 'native' }
    }
    if (Get-Command wsl -ErrorAction SilentlyContinue) {
        $null = Invoke-Native { wsl docker info }
        if ($LASTEXITCODE -eq 0) { return 'wsl' }
    }
    throw @"
Docker를 찾을 수 없습니다. 아래 중 하나를 준비하세요.
  1) Docker Desktop 설치 후 실행            (https://www.docker.com/products/docker-desktop/)
  2) WSL(Ubuntu 등) 안에 Docker 설치         (wsl docker info 가 동작해야 함)
  3) Docker 없이 쓰려면 다른 WordPress의 주소·계정을 .env에 직접 입력 (wordpress/README.md의 '다른 WordPress에 연결하기')
이미 설치했는데 안 잡히면 `$env:WP_DOCKER = 'native' 또는 'wsl'로 직접 지정하세요.
"@
}
$script:Mode = $null

function Invoke-DcRaw($a) {
    if ($script:Mode -eq 'wsl') {
        # wsl --cd: Windows 경로를 그대로 받아 WSL 안에서 그 폴더로 이동해 실행한다
        Invoke-Native { wsl --cd $dir docker compose --env-file .env.local @a }
    } else {
        Push-Location $dir
        try { Invoke-Native { docker compose --env-file .env.local @a } } finally { Pop-Location }
    }
}

function Invoke-Dc {
    $a = $args
    Invoke-DcRaw $a | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($a -join ' ') 실패 (종료 코드 $LASTEXITCODE)" }
}

# --- WSL의 Docker일 때만: WSL을 켜 둔다 -----------------------------
function Get-KeepAlive {
    Get-CimInstance Win32_Process -Filter "Name='wsl.exe'" | Where-Object { $_.CommandLine -match 'sleep infinity' }
}

function Start-KeepAlive {
    # WSL은 열려 있는 창이 없으면 잠시 뒤 꺼지고, 그러면 Docker 컨테이너(WordPress)도 같이 멈춘다.
    # 보이지 않는 대기 프로세스로 WSL을 켜 둔다. (down/reset 때 함께 종료)
    if ($script:Mode -eq 'wsl' -and -not (Get-KeepAlive)) { Start-Process wsl -ArgumentList '-e', 'sleep', 'infinity' -WindowStyle Hidden }
}

function Stop-KeepAlive {
    Get-KeepAlive | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Wait-Site($url) {
    Write-Host "WordPress 응답을 기다리는 중: $url"
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5 -MaximumRedirection 0 -ErrorAction Stop
            return
        } catch {
            if ($_.Exception.Response) { return }  # 302 등 응답이 왔으면 서버는 떠 있는 것
            Start-Sleep -Seconds 3
        }
    }
    throw "WordPress가 시간 안에 시작되지 않았습니다. '.\wordpress\wp.ps1 logs'로 확인하세요."
}

function Invoke-Start {
    $h = Read-EnvFile
    Start-KeepAlive
    Invoke-Dc up -d
    Wait-Site $h['WP_URL']
}

function Invoke-Setup {
    $h = Read-EnvFile
    Start-KeepAlive
    Invoke-Dc up -d
    Wait-Site $h['WP_URL']
    $out = @(Invoke-DcRaw @('run', '--rm', '-T', 'wpcli'))
    if ($LASTEXITCODE -ne 0) { $out | ForEach-Object { Write-Host $_ }; throw "설정 실행 실패 (종료 코드 $LASTEXITCODE)" }
    $out | ForEach-Object { if ($_ -notmatch 'WP_APP_PASSWORD=') { Write-Host $_ } }
    $pw = ($out | Where-Object { $_ -match '^WP_APP_PASSWORD=(.+)$' } | Select-Object -Last 1)
    if (-not $pw) { throw "설정 스크립트가 게시용 비밀번호를 만들지 못했습니다. 위 출력을 확인하세요." }
    $h = Read-EnvFile
    $h['WP_APP_PASSWORD'] = ($pw -replace '^WP_APP_PASSWORD=', '').Trim()
    Save-EnvFile $h
    Write-Host ""
    Write-Host "== 프로젝트 .env에 아래 세 줄을 넣어 주세요 (비밀번호는 wordpress\.env.local에도 저장됨) =="
    Write-Host "WP_BASE_URL=$($h['WP_URL'])"
    Write-Host "WP_USER=$($h['WP_PUBLISHER_USER'])"
    Write-Host "WP_APP_PASSWORD=$($h['WP_APP_PASSWORD'])"
    Write-Host "관리자 화면: $($h['WP_URL'])/wp-admin  (계정 $($h['WP_ADMIN_USER']) / 비밀번호는 wordpress\.env.local의 WP_ADMIN_PASSWORD)"
}

Initialize-Secrets
$script:Mode = Get-DockerMode
Write-Host "Docker 실행 방식: $($script:Mode)" -ForegroundColor DarkGray
switch ($Action) {
    'up'     { Invoke-Setup }
    'start'  { Invoke-Start; Write-Host "WordPress가 실행 중입니다: $((Read-EnvFile)['WP_URL'])" }
    'setup'  { Invoke-Setup }
    'status' { Invoke-Dc ps }
    'logs'   { Invoke-Dc logs --tail 80 }
    'down'   { Invoke-Dc down; Stop-KeepAlive }
    'reset'  { Invoke-Dc down -v; Stop-KeepAlive; Write-Host "데이터를 삭제했습니다. 다시 시작하려면 .\wordpress\wp.ps1 up" }
}
