$ErrorActionPreference = "Stop"

$portRoot = (Resolve-Path $PSScriptRoot).Path
$repoRoot = (Resolve-Path (Join-Path $portRoot "..")).Path
$pythonLauncher = Get-Command py -ErrorAction SilentlyContinue

if ($null -eq $pythonLauncher) {
    Write-Error "未找到 Python 启动器 py，请先安装 Python 3.11 x64。"
    exit 1
}

$venvDir = Join-Path $portRoot ".venv"
$pythonExe = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path $pythonExe)) {
    Write-Host "创建 Windows Python 3.11 虚拟环境：$venvDir"
    & $pythonLauncher.Source -3.11 -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

$pythonVersion = (& $pythonExe -c "import sys; print('{}.{}'.format(sys.version_info.major, sys.version_info.minor))").Trim()
if ($LASTEXITCODE -ne 0 -or $pythonVersion -ne "3.11") {
    Write-Error "虚拟环境必须使用 Python 3.11，当前版本为 $pythonVersion。"
    exit 1
}

$pythonArchitecture = (& $pythonExe -c "import platform; print(platform.architecture()[0])").Trim()
if ($LASTEXITCODE -ne 0 -or $pythonArchitecture -ne "64bit") {
    Write-Error "Windows Qt 外壳需要 64 位 Python，当前架构为 $pythonArchitecture。"
    exit 1
}

Write-Host "升级 pip"
& $pythonExe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "安装 Windows Qt 外壳依赖"
& $pythonExe -m pip install -r (Join-Path $portRoot "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

foreach ($packageRoot in @(
    $repoRoot,
    (Join-Path $repoRoot "Tx_Rx")
)) {
    Write-Host "安装本地 Python 包：$packageRoot"
    & $pythonExe -m pip install --editable $packageRoot
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

# q3dviewer is kept on PYTHONPATH by run.ps1/smoke_test.ps1.  Its legacy
# setup.py can compile an optional CUDA extension when a CUDA toolkit happens
# to be installed, which is unnecessary for the no-hardware Qt shell.
Write-Host "Windows Qt 外壳安装完成。"
Write-Host "下一步运行：.\windows_port\smoke_test.ps1 或 .\windows_port\run.ps1"
exit 0
