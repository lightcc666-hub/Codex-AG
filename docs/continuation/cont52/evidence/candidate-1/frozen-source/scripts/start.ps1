$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
& .\.venv\Scripts\python.exe scripts/manage.py start
if ($LASTEXITCODE -ne 0) { throw '启动失败' }
