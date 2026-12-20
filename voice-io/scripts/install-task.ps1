# voice-io をログオン時のタスク（voice-io）として登録し、すぐ起動する。
# エクスプローラーから install-task.cmd で実行する（Claude のアプリの中から実行しない。MSIX の振り替えのため）。
# 同名で違う中身のタスクがあれば上書きせず止まる。登録後に中身を確かめる。
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
$arguments = '-m voiceio'
$taskName = 'voice-io'
$userId = [Security.Principal.WindowsIdentity]::GetCurrent().Name

if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
    throw "Python がありません: $pythonw（先に scripts\setup.cmd を実行してください）"
}

$port = 47840
$configPath = Join-Path $env:USERPROFILE '.voice-io\config.json'
if (Test-Path -LiteralPath $configPath) {
    $config = Get-Content -LiteralPath $configPath -Raw -Encoding utf8 | ConvertFrom-Json
    if ($config.server -and $config.server.port) { $port = [int]$config.server.port }
}

function Test-OurTask($task) {
    $hasLogon = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' }).Count -gt 0
    $action = @($task.Actions)
    return ($action.Count -eq 1 -and $action[0].Execute -eq $pythonw -and $action[0].Arguments -eq $arguments `
            -and $action[0].WorkingDirectory -eq $repo -and $hasLogon)
}

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    if (-not (Test-OurTask $existing)) {
        throw "同名のタスクが異なる設定です。上書きせず確認してください: $taskName"
    }
} else {
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $repo
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $userId
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $logon -Settings $settings `
        -Principal $principal -Description 'voice-io（声のエンジン）をログオン時に画面なしで起動する。二重起動は抑止。' `
        -ErrorAction Stop | Out-Null
}

$registered = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
if ($registered.State -eq 'Disabled' -or -not (Test-OurTask $registered)) {
    throw '登録内容を確かめられませんでした。タスク スケジューラで voice-io を確認してください。'
}

Start-ScheduledTask -TaskName $taskName -ErrorAction Stop
$url = "http://127.0.0.1:$port/"
$ok = $false
for ($i = 0; $i -lt 30 -and -not $ok; $i++) {
    Start-Sleep -Seconds 1
    try {
        Invoke-RestMethod -Uri ($url + 'api/status') -TimeoutSec 2 | Out-Null
        $ok = $true
    } catch { }
}

Write-Output "タスク登録: $taskName / $($registered.State)"
Write-Output "実行: $pythonw $arguments（作業フォルダ $repo）"
if ($ok) {
    Write-Output "状態のページ: $url"
    Start-Process $url
} else {
    Write-Output "状態のページ（$url）がまだ応答しません。少し待って開くか、$env:USERPROFILE\.voice-io\logs を確かめてください。"
}
