[CmdletBinding()]
param([ValidateSet('check','up','down','status','backup')][string]$Action = 'check')
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$root = Join-Path (Split-Path -Parent $repo) 'DockerData'
$modelDir = Join-Path $repo '.local\ollama\models'
if ([IO.Path]::GetPathRoot($repo) -ne 'D:\') { throw 'This launch profile requires a checkout on D:.' }
$disk = Join-Path $root 'wsl'
$docker = @((Join-Path $root 'app\resources\bin\docker.exe'),
            "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe",
            "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe") |
    Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (!$docker) { $docker = (Get-Command docker.exe -ErrorAction SilentlyContinue).Source }
Write-Host "Models: $modelDir"
Write-Host "Docker Desktop data: $disk"
if (!$docker) { throw 'Docker Desktop CLI not found. Install and start Docker Desktop first.' }
if ($env:DOCKER_HOST -or $env:DOCKER_CONTEXT) { throw 'Unset remote Docker overrides for this local profile.' }
$context = & $docker context show
if ($LASTEXITCODE -or $context -notin @('desktop-linux','default')) { throw 'Select the local Docker Desktop context.' }
$endpoint = & $docker context inspect $context --format '{{.Endpoints.docker.Host}}'
if ($LASTEXITCODE -or $endpoint -notmatch '^npipe:/+[\.\w]+/pipe/docker(DesktopLinuxEngine|_engine)$') {
    throw 'Expected a local Docker Desktop named pipe.'
}
$engine = & $docker info --format '{{.OSType}} {{.OperatingSystem}}'
if ($LASTEXITCODE -or $engine -notmatch '^linux Docker Desktop') { throw 'Start Docker Desktop in Linux mode.' }
$drives = @(Get-ChildItem -LiteralPath $disk -Filter '*.vhdx' -File -Recurse -ErrorAction SilentlyContinue)
if (!$drives.Count) { throw "No Docker VHDX found in $disk. Check the WSL data location before pulling images." }
$drives | Select-Object FullName,Length | Format-Table
$compose = @('compose','--project-directory',$repo,'-f',"$repo\compose.yaml",'-f',"$repo\compose.windows.yaml")
function Invoke-LabCompose {
    & $docker @compose @args
    if ($LASTEXITCODE) { throw "Docker Compose returned $LASTEXITCODE" }
}
Push-Location -LiteralPath $repo
try {
    if (!(Test-Path -LiteralPath '.env')) {
        if ($Action -ne 'up') { throw 'Initialize configuration using python init_env.py first.' }
        & python init_env.py
        if ($LASTEXITCODE) { throw 'Failed to initialize .env' }
    }
    Invoke-LabCompose config --quiet
    switch ($Action) {
        'check' { Invoke-LabCompose config --services }
        'up' {
            New-Item -ItemType Directory -Path "$root\workspace",$modelDir -Force | Out-Null
            Invoke-LabCompose up --build -d --wait --wait-timeout 240
            Invoke-LabCompose exec -T ollama ollama list
            Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 10
        }
        'down' { Invoke-LabCompose down }
        'status' { Invoke-LabCompose ps }
        'backup' {
            $folder = Join-Path $root 'backups'
            New-Item -ItemType Directory -Path $folder -Force | Out-Null
            $file = 'lab-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.dump'
            $target = Join-Path $folder $file
            Invoke-LabCompose exec -T postgres pg_dump -U hypothesislab -Fc -f "/tmp/$file" hypothesislab
            Invoke-LabCompose exec -T postgres pg_restore --list "/tmp/$file" | Out-Null
            Invoke-LabCompose cp "postgres:/tmp/$file" $target
            if ((Get-Item -LiteralPath $target).Length -le 0) { throw 'Empty backup' }
            Invoke-LabCompose exec -T postgres rm -- "/tmp/$file"
            Get-FileHash -LiteralPath $target -Algorithm SHA256
        }
    }
} finally { Pop-Location }
