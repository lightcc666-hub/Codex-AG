param([ValidateSet('OfflineResearch', 'Workbench')][string]$Mode = 'OfflineResearch')
$ErrorActionPreference = 'Stop'
if ($Mode -eq 'Workbench') { throw 'WINDOWS_WORKBENCH_NOT_VALIDATED：完整工作台尚未验收；不安装或启动。离线候选请使用 -Mode OfflineResearch。' }
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
Write-Host '仅准备离线合成研究候选；Windows原生仍未验收，不安装Node或启动服务。'
if (Test-Path -LiteralPath '.venv') {
  if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { throw '已有 .venv 不兼容；保留原环境，请在新解压目录安装。' }
  & .\.venv\Scripts\python.exe scripts/manage.py check --mode offline-research
  if ($LASTEXITCODE -ne 0) { throw '已有环境检查未通过；未修改依赖。请保留原环境，在新解压目录安装。' }
  Write-Host '现有离线研究依赖通过检查；未重新安装。'
  exit 0
}
py -3.12 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw '需要安装 Python 3.12；未启动研究。' }
& .\.venv\Scripts\python.exe scripts/install_locked_dependencies.py
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败；保留现场，不自动删除或覆盖环境。' }
& .\.venv\Scripts\python.exe scripts/manage.py check --mode offline-research
if ($LASTEXITCODE -ne 0) { throw '离线研究前置条件未通过；请保留检查结果。' }
Write-Host '下一步：.\scripts\start.ps1 -Mode OfflineResearch -OutputPath 新报告.json -ConfirmSyntheticResearch'
exit 0
