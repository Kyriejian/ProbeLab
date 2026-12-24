param(
  [int]$Port = 8765,
  [switch]$Dev,
  [switch]$Preview,
  [switch]$Research,
  [switch]$Desktop,
  [switch]$NoOpen
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($Research) {
  if (-not $PSBoundParameters.ContainsKey("Port")) { $Port = 8767 }
  $env:DEEPLAB_DATA_DIR = Join-Path $Root "runtime\research"
} elseif ($Preview) {
  if (-not $PSBoundParameters.ContainsKey("Port")) { $Port = 8766 }
  $env:DEEPLAB_DATA_DIR = Join-Path $Root "runtime\preview"
}
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPy)) {
  Write-Host "Creating Python virtual environment..."
  uv venv (Join-Path $BackendDir ".venv")
  if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment" }
  uv pip install --python $VenvPy -r (Join-Path $BackendDir "requirements.txt")
  if ($LASTEXITCODE -ne 0) { throw "Backend install failed" }
}

if (-not $Dev) {
  $DistIndex = Join-Path $FrontendDir "dist\index.html"
  $Sources = Get-ChildItem -LiteralPath (Join-Path $FrontendDir "src") -File -Recurse
  $Sources += Get-Item -LiteralPath (Join-Path $FrontendDir "package-lock.json")
  if (-not (Test-Path $DistIndex) -or ($Sources.LastWriteTime -gt (Get-Item $DistIndex).LastWriteTime)) {
    Write-Host "Building frontend..."
    Push-Location $FrontendDir
    try {
      if (-not (Test-Path "node_modules\.bin\vite.cmd")) {
        npm.cmd ci
        if ($LASTEXITCODE -ne 0) { throw "Frontend install failed" }
      }
      npm.cmd run build
      if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
    } finally {
      Pop-Location
    }
  }
  $LaunchArgs = @((Join-Path $BackendDir "launch.py"), "--port", $Port)
  if ($Desktop) { $LaunchArgs += "--desktop" }
  if ($NoOpen) { $LaunchArgs += "--no-open" }
  & $VenvPy @LaunchArgs
  exit $LASTEXITCODE
} else {
  Write-Host "Starting ProbeLab in DEV mode (Backend :$Port, Frontend :5173)..."
  Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoExit", "-Command", "Set-Location -LiteralPath '$BackendDir'; & '$VenvPy' -m uvicorn app.main:app --host 127.0.0.1 --port $Port --reload"
  Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoExit", "-Command", "Set-Location -LiteralPath '$FrontendDir'; npm.cmd run dev"
  Start-Sleep -Seconds 2
  if (-not $NoOpen) { Start-Process "http://127.0.0.1:5173" }
}
