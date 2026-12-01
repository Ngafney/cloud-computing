# Build the frontend and copy it into web\dist, where the website Lambda serves it.
# Run this BEFORE `sam build` (Windows PowerShell):
#
#     powershell -ExecutionPolicy Bypass -File scripts\build_web.ps1
#     sam build
#     sam deploy
#
# It only touches local files. It does not talk to AWS.
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root 'frontend'
$target = Join-Path $root 'web\dist'

if (-not (Test-Path (Join-Path $frontend 'package.json'))) {
    throw "frontend\package.json not found. Is the frontend in this checkout?"
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "npm is not installed. Install Node.js 20 or newer first."
}

Push-Location $frontend
try {
    Write-Host '==> Installing frontend dependencies (npm ci)'
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed (exit code $LASTEXITCODE)" }
    Write-Host '==> Building the frontend (npm run build)'
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "npm run build failed (exit code $LASTEXITCODE)" }
}
finally {
    Pop-Location
}

$built = Join-Path $frontend 'dist'
if (-not (Test-Path (Join-Path $built 'index.html'))) {
    throw 'The build did not produce frontend\dist\index.html'
}

Write-Host '==> Copying frontend\dist to web\dist'
if (Test-Path $target) { Remove-Item -Recurse -Force $target }
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item -Path (Join-Path $built '*') -Destination $target -Recurse -Force

# One Lambda response can carry about 4 MB, so warn about files that are too big to serve.
$files = Get-ChildItem -Path $target -Recurse -File
$big = $files | Where-Object { $_.Length -gt 4MB }
if ($big) {
    Write-Warning 'These files are larger than 4 MB and cannot be served by the website function:'
    $big | ForEach-Object { Write-Warning "  $($_.FullName)" }
}

$sizeMb = [math]::Round((($files | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "==> Done: $($files.Count) files in web\dist ($sizeMb MB)"
Write-Host 'Next: sam build ; sam deploy'
