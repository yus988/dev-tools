# ログオン時のタスク voice-io を止めて、登録を外す。
# 中身が voice-io のものと違えば、外さずに止まる。データ（%USERPROFILE%\.voice-io）は消さない。
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
$taskName = 'voice-io'

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Output "タスク $taskName は登録されていません。"
    exit 0
}
$action = @($task.Actions)
if ($action.Count -ne 1 -or $action[0].Execute -ne $pythonw) {
    throw "タスク $taskName が別のファイルを指しています。外さずに確認してください: $($action[0].Execute)"
}
Stop-ScheduledTask -TaskName $taskName -ErrorAction Stop
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
Write-Output "タスク $taskName を止めて、登録を外しました（データは $env:USERPROFILE\.voice-io に残っています）。"
