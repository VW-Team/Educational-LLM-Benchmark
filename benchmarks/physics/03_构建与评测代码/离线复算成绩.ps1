param([string]$OutputDir)
$ErrorActionPreference = 'Stop'
$codeRoot = $PSScriptRoot
$packageRoot = Split-Path -Parent $codeRoot
$dataRoot = Join-Path $packageRoot '02_数据与标注'
$runRoot = Join-Path $packageRoot '04_评测结果/逐题原始记录'
if (-not $OutputDir) { $OutputDir = Join-Path $packageRoot '04_评测结果/复算结果' }
New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$runFiles = @(Get-ChildItem -LiteralPath $runRoot -File -Filter '*.jsonl' | Sort-Object Name | ForEach-Object FullName)
& python -B (Join-Path $codeRoot 'eval/score_eval.py') --run-dir $runRoot --data (Join-Path $dataRoot '物理题库_1200题.jsonl') --asset-root $dataRoot --out (Join-Path $OutputDir '总体与分层成绩.csv')
if ($LASTEXITCODE -ne 0) { throw '成绩复算失败。' }
& python -B (Join-Path $codeRoot 'eval/summarize_operations.py') --run @runFiles --data (Join-Path $dataRoot '物理题库_1200题.jsonl') --asset-root $dataRoot --out (Join-Path $OutputDir '资源统计.json')
if ($LASTEXITCODE -ne 0) { throw '资源统计失败。' }
Write-Host "复算结果已保存到：$OutputDir"
