<#
.SYNOPSIS
    改动前的一次性检查：编译、静态检查、跑测试。

.DESCRIPTION
    交接包里没有任何"先跑什么再提交"的固定入口，检查靠口头约定，于是出现过
    改了源码却测了打包副本.pth 的情况（问题 41）。这个脚本把三件事按顺序做完，
    任何一步失败即以非 0 退出：

      1. compileall   全量语法编译（含 integrations/ desktop/ mobile/ tests/）
      2. ruff         仅在可用时执行，不可用直接跳过而不算失败
      3. run_tests.py 走项目自带 runner，它会拒绝测试打包副本

.PARAMETER Python
    解释器路径。默认依次尝试 .venv\Scripts\python.exe、engines 自带 python、
    PATH 上的 python。

.PARAMETER Pattern
    传给 run_tests.py 的用例文件名过滤，例如 test_smoke_app.py。

.PARAMETER SkipTests
    只做编译与静态检查。

.PARAMETER SkipRuff
    跳过 ruff（离线环境 / 未安装）。

.EXAMPLE
    pwsh -File scripts\check.ps1
    pwsh -File scripts\check.ps1 -Pattern test_smoke_app.py
#>
[CmdletBinding()]
param(
    [string]$Python = '',
    [string]$Pattern = '',
    [switch]$SkipTests,
    [switch]$SkipRuff
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

function Find-Python {
    param([string]$Explicit)
    if ($Explicit) {
        if (-not (Test-Path -LiteralPath $Explicit)) { throw "找不到解释器：$Explicit" }
        return (Resolve-Path -LiteralPath $Explicit).Path
    }
    $candidates = @(
        (Join-Path $root '.venv\Scripts\python.exe'),
        (Join-Path $root 'engines\python\python.exe'),
        (Join-Path $root 'engines\winpython\python.exe')
    )
    foreach ($path in $candidates) {
        if (Test-Path -LiteralPath $path) { return $path }
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    throw '找不到 python，请用 -Python 指定解释器'
}

$py = Find-Python -Explicit $Python
Write-Host "解释器：$py" -ForegroundColor Cyan

# 1. 编译
Write-Host "`n[1/3] compileall" -ForegroundColor Cyan
$compileArgs = @('-m', 'compileall', '-q', '-x', '(^|[\\/])(\.git|\.local|engines|dist|build|payload)($|[\\/])', '.')
& $py @compileArgs
if ($LASTEXITCODE -ne 0) { throw "compileall 失败（退出码 $LASTEXITCODE）" }
Write-Host '编译通过' -ForegroundColor Green

# 2. ruff
Write-Host "`n[2/3] ruff" -ForegroundColor Cyan
if ($SkipRuff) {
    Write-Host '已按参数跳过' -ForegroundColor Yellow
} else {
    & $py -m ruff --version *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host '未安装 ruff，跳过（不影响结果）' -ForegroundColor Yellow
    } else {
        # 只扫随包交付的源码目录：repro/ 里是抓取器片段之类的临时复现文件，
        # 天生缺 import，扫它只会产生噪音。
        $targets = @('app.py', 'integrations', 'desktop', 'scripts', 'tests')
        $targets = $targets | Where-Object { Test-Path -LiteralPath (Join-Path $root $_) }
        & $py -m ruff check --select E9,F63,F7,F82 --output-format concise @targets
        if ($LASTEXITCODE -ne 0) { throw "ruff 发现语法级错误（退出码 $LASTEXITCODE）" }
        Write-Host '静态检查通过（仅语法级规则）' -ForegroundColor Green
    }
}

# 3. 测试
Write-Host "`n[3/3] run_tests.py" -ForegroundColor Cyan
if ($SkipTests) {
    Write-Host '已按参数跳过' -ForegroundColor Yellow
} else {
    $testArgs = @('-B', 'scripts/run_tests.py')
    if ($Pattern) { $testArgs += $Pattern }
    & $py @testArgs
    if ($LASTEXITCODE -ne 0) { throw "测试失败（退出码 $LASTEXITCODE）" }
}

Write-Host "`n全部检查通过" -ForegroundColor Green
exit 0