# Runs DocProof without Docker. Needs Python 3.11 or later and Ollama.
# Usage: .\run.ps1            starts the app and opens it in the browser
#        .\run.ps1 -NoBrowser starts the app only
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (Test-Path .env) {
    foreach ($line in Get-Content .env) {
        if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
        }
    }
}
$port = if ($env:PORT) { $env:PORT } else { '8000' }

$python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host 'First run: installing Python packages. This takes a few minutes.'
    python -m venv backend\.venv
    if ($LASTEXITCODE) { throw 'Could not create the Python environment. Is Python installed?' }
    & $python -m pip install --quiet --disable-pip-version-check -r backend\requirements.txt
    if ($LASTEXITCODE) { throw 'Installing the Python packages failed. See the messages above.' }
}

if (-not (Test-Path web\dist\index.html)) {
    Write-Host 'First run: building the web app.'
    Push-Location web
    npm ci --no-fund --no-audit
    if (-not $LASTEXITCODE) { npm run build }
    $failed = $LASTEXITCODE
    Pop-Location
    if ($failed) { throw 'Building the web app failed. Is Node.js 22 or later installed?' }
}

if (-not $NoBrowser) {
    # Opens the page once the server answers, without holding up the server itself.
    Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command',
        "1..60 | % { try { Invoke-WebRequest -UseBasicParsing http://localhost:$port/api/health | Out-Null; Start-Process http://localhost:$port; break } catch { Start-Sleep 1 } }"
}
Write-Host "DocProof is starting at http://localhost:$port. Press Ctrl+C to stop."
& $python -m uvicorn --factory app.main:create_app --app-dir backend --host 127.0.0.1 --port $port --log-level warning
