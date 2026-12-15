#requires -Version 7.0
using namespace System.IO.Compression
param([string]$Printer)

$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw 'Windows の PowerShell 7 で実行してください。' }

# フォルダごと圧縮せず、配布対象だけを列挙する。
$files = @(
    'README.md'
    'README.en.md'
    'install.cmd'
    'tepra-print/SKILL.md'
    'tepra-print/agents/openai.yaml'
    'tepra-print/scripts/tepra.ps1'
)
$dist = Join-Path $PSScriptRoot 'dist'
$work = Join-Path $dist ([guid]::NewGuid().ToString('N'))
$zip = Join-Path $work 'tepra-print.zip'
$kit = Join-Path $work '展開 テスト'
$null = New-Item -ItemType Directory -Path $work -Force
try {
    $archive = [ZipFile]::Open($zip, 'Create')
    try {
        foreach ($name in $files) {
            $source = Join-Path $PSScriptRoot $name
            $null = [ZipFileExtensions]::CreateEntryFromFile($archive, $source, $name)
        }
    } finally { $archive.Dispose() }

    [ZipFile]::ExtractToDirectory($zip, $kit)
    foreach ($name in $files) {
        $original = Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $name)
        $copy = Get-FileHash -LiteralPath (Join-Path $kit $name)
        if ($original.Hash -ne $copy.Hash) { throw "展開後の内容が異なります。$name" }
    }

    $tool = Join-Path $kit 'tepra-print/scripts/tepra.ps1'
    $png = Join-Path $work 'preview.png'
    $label = @{ Title = '治具 A'; Detail = '組立用'; Length = 60; Output = $png }
    & $tool @label -Action preview -Width 12
    $image = [System.Drawing.Image]::FromFile($png)
    try {
        # 60 × 12 mm、360 dpi
        if ($image.Width -ne 850 -or $image.Height -ne 170) { throw 'プレビューの寸法が不正です。' }
    } finally { $image.Dispose() }

    if ($Printer) {
        $width = & $tool -Action tape -Printer $Printer
        & $tool @label -Action check -Printer $Printer -Width $width
        $other = if ($width -eq 12) { 18 } else { 12 }
        try {
            & $tool @label -Action check -Printer $Printer -Width $other
            throw '幅が違うのに照合を通過しました。'
        } catch {
            if ($_.Exception.Message -ne "指定 $other mm、装着 $width mm。送信していません。") { throw }
            '幅の不一致による停止を確認しました。'
        }
    }

    $target = Join-Path $dist 'tepra-print.zip'
    [IO.File]::Move($zip, $target, $true)
    "検査済み（印刷なし） $target"
} finally {
    if ((Get-Item -LiteralPath $work).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint) -or
        (Get-ChildItem -LiteralPath $work -Recurse -Force -Attributes ReparsePoint)) {
        throw "リンクがあるため作業フォルダを残しました。$work"
    }
    Remove-Item -LiteralPath $work -Recurse -Force
}
