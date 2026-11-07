param(
  [ValidateSet('OfflineResearch', 'Workbench')][string]$Mode = 'Workbench',
  [string]$OutputPath,
  [ValidateSet('json', 'html')][string]$ReportFormat = 'json',
  [switch]$ConfirmSyntheticResearch
)
$ErrorActionPreference = 'Stop'
if ($Mode -eq 'Workbench') { throw 'WINDOWS_WORKBENCH_NOT_VALIDATED：完整工作台保持关闭。离线候选须显式指定 -Mode OfflineResearch。' }
if (-not $ConfirmSyntheticResearch -or [string]::IsNullOrWhiteSpace($OutputPath)) { throw '请提供 -OutputPath 新文件名及 -ConfirmSyntheticResearch；仅合成研究。' }
# Resolve relative output against caller location before changing directory.
$ReportPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
if (Test-Path -LiteralPath $ReportPath) { throw '输出已存在；不会覆盖，请选择新文件名。' }
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { throw '缺少项目Python环境；先运行 .\scripts\install.ps1 -Mode OfflineResearch。' }
& .\.venv\Scripts\python.exe scripts/manage.py check --mode offline-research
if ($LASTEXITCODE -ne 0) { throw '离线研究检查未通过；未启动工作台或研究。' }
& .\.venv\Scripts\python.exe scripts/offline-research.py --example --output $ReportPath --format $ReportFormat --confirm-self-authored-research
if ($LASTEXITCODE -ne 0) { throw '离线研究失败；请查看上面的错误码。已有报告不覆盖。' }
exit 0
