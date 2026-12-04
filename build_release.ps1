# 生成「干净可分发」的发布包（自动剔除凭据、参考源码、缓存等）
# 用法:  powershell -ExecutionPolicy Bypass -File build_release.ps1
param(
    [string]$Version = "0.1.0",
    [string]$OutDir = "dist"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$stamp = Get-Date -Format "yyyyMMdd"
$stage = Join-Path $env:TEMP ("mcpseudo_stage_" + [guid]::NewGuid().ToString("N"))
$pkg = Join-Path $stage "mcpseudo"
New-Item -ItemType Directory -Path $pkg -Force | Out-Null

# 仅复制这些「可分发」项；凭据/参考源码/文档目录等一概不进入
$include = @(
    "mcpseudo",
    "vendor",
    "example.py",
    "remote.py",
    "test_client.py",
    "ms_login.py",
    "ms_connect.py",
    "requirements.txt",
    "auth.example.json",
    "README.md",
    ".gitignore"
)

foreach ($item in $include) {
    $src = Join-Path $root $item
    if (Test-Path $src) {
        Copy-Item $src -Destination $pkg -Recurse -Force
    }
}

# 清理缓存与字节码
Get-ChildItem -Path $pkg -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force
Get-ChildItem -Path $pkg -Recurse -File -Filter "*.pyc" -ErrorAction SilentlyContinue |
    Remove-Item -Force
# 双保险：确保没有凭据文件混入
Remove-Item -Path (Join-Path $pkg "auth.json") -Force -ErrorAction SilentlyContinue
Remove-Item -Path (Join-Path $pkg "msauth.json") -Force -ErrorAction SilentlyContinue

# 生成 zip
$outAbs = Join-Path $root $OutDir
New-Item -ItemType Directory -Path $outAbs -Force | Out-Null
$zip = Join-Path $outAbs ("mcpseudo-release-" + $Version + "-" + $stamp + ".zip")
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $pkg -DestinationPath $zip -Force

Remove-Item $stage -Recurse -Force

$size = (Get-Item $zip).Length
Write-Output ("已生成: " + $zip + "  (" + [math]::Round($size / 1KB, 1) + " KB)")
