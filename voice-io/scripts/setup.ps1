# voice-io: .venv を作り、依存を入れる（Claude のアプリの中で動かしてもよい）。setup.cmd から実行する。
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'

try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Write-Output '.venv を作ります...'
        if (Get-Command py -ErrorAction SilentlyContinue) {
            & py -3.12 -m venv (Join-Path $repo '.venv')
        } else {
            & python -m venv (Join-Path $repo '.venv')
        }
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw '.venv を作れませんでした。Python 3.12 が入っているか確かめてください。' }
    }
    Write-Output '依存を入れます...'
    & $python -m pip install -q --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw 'pip を更新できませんでした。' }
    Push-Location $repo
    try {
        & $python -c 'from voiceio.app import ensure_requirements; ensure_requirements()'
        if ($LASTEXITCODE -ne 0) { throw '依存を入れられませんでした。' }
    } finally { Pop-Location }
    Write-Output '完了しました。常駐させるときは、エクスプローラーから install-task.cmd を実行してください。'
} catch {
    Write-Output "失敗しました: $($_.Exception.Message)"
    exit 1
}
