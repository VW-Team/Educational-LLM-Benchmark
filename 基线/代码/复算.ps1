param(
    [Parameter(Mandatory)][string]$RunId,
    [string]$Data = ($env:EDU_DATA ?? (Join-Path $PSScriptRoot '..\..\mT5微调数据')),
    [switch]$FirstScore
)
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
$run=Join-Path $PSScriptRoot "..\评测\$RunId"
$seal=Get-Content -Raw -LiteralPath (Join-Path $run 'seal.json') | ConvertFrom-Json
$config=Join-Path $run 'config.json'
$raw=Join-Path $run 'raw.jsonl'
$result=Join-Path $run "Predictions_mt5-small-k12_$RunId.json"
if ((Get-FileHash -LiteralPath $raw).Hash -ne $seal.raw_sha256 -or
    (Get-FileHash -LiteralPath $config).Hash -ne $seal.config_sha256) {
    throw "封存的答卷或配置指纹发生变化"
}
$mode=@()
if (-not $FirstScore) { $mode=@('--verify') }
python (Join-Path $PSScriptRoot 'score.py') --data $Data --split $seal.split --raw $raw --config $config --out $result @mode
if ($LASTEXITCODE -ne 0) { throw "评分或复算失败" }
python (Join-Path $PSScriptRoot 'verify.py') --data $Data --raw $raw --pred $result --out (Join-Path $run '验收记录.json')
if ($LASTEXITCODE -ne 0) { throw "逐题验收失败" }
