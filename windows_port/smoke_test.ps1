$ErrorActionPreference = "Stop"

$portRoot = (Resolve-Path $PSScriptRoot).Path
$repoRoot = (Resolve-Path (Join-Path $portRoot "..")).Path
$pythonExe = Join-Path $portRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $pythonExe)) {
    Write-Error "尚未安装 Windows Qt 外壳，请先运行 .\windows_port\install.ps1。"
    exit 1
}

$pythonPathEntries = @(
    (Join-Path $repoRoot "src"),
    (Join-Path $repoRoot "Tx_Rx"),
    (Join-Path $repoRoot "3DGSviewer\q3dviewer")
)
if ($env:PYTHONPATH) {
    $pythonPathEntries += $env:PYTHONPATH
}
$env:PYTHONPATH = ($pythonPathEntries | Where-Object { $_ }) -join ";"

Set-Location $repoRoot
Write-Host "运行 Windows Qt 外壳冒烟测试"
& $pythonExe -m camera_system_app --no-hardware --windowed --project-root $repoRoot --smoke-test-ms 1000
exit $LASTEXITCODE
