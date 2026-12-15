#requires -Version 5.1
using namespace System.Drawing
using namespace System.Drawing.Printing
[CmdletBinding()]
param(
    [ValidateSet('list','tape','preview','check','print')] [string]$Action='preview',
    [string]$Catalog, [string]$Id, [string]$Title, [string]$Detail,
    [ValidateSet(9,12,18,24,36)] [int]$Width=12,
    [ValidateRange(35,200)] [int]$Length=60,
    [string]$Printer,
    [string]$Output, [switch]$ConfirmPrint
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$labels = @()
if ($Catalog) { $labels = @(Get-Content -LiteralPath $Catalog -Encoding UTF8 -Raw | ConvertFrom-Json) }
if ($Id -and $Id -notmatch '^[a-zA-Z0-9_-]{1,48}$') { throw 'ラベルIDの形式が不正です。' }
if ($Action -eq 'list') {
    $labels | Format-Table id,title,detail
    $names = @([PrinterSettings]::InstalledPrinters | Where-Object {$_ -match 'SR5900P'})
    if (!$names.Count) { 'SR5900P 未登録' }
    else {
        foreach ($name in $names) {
            $settings=[PrinterSettings]::new()
            $settings.PrinterName=$name
            $page=$settings.DefaultPageSettings
            [pscustomobject]@{ Printer=$name; Paper=$page.PaperSize.PaperName
                WidthMM=[math]::Round($page.Bounds.Width*.254,2); HeightMM=[math]::Round($page.Bounds.Height*.254,2)
                Printable=$page.PrintableArea.ToString(); Landscape=$page.Landscape }
        }
    }
    return
}
function Get-TepraTapeWidth {
    if (!$Printer) { throw '-Action list で印刷先を確認し、-Printer に指定してください。' }
    if ($Printer -match '[",\r\n]' -or [PrinterSettings]::InstalledPrinters -notcontains $Printer) {
        throw "印刷先が未登録か名前が不正です。$Printer"
    }
    $queue=Get-Printer -ErrorAction Stop | Where-Object Name -eq $Printer
    if (!$queue -or $queue.DriverName -notmatch '^KING JIM SR5900P(-NW)?$') { throw 'SR5900P専用ドライバーが必要です。' }
    if ([string]$queue.PrinterStatus -ne 'Normal') { throw "印刷先を確認してください。$($queue.PrinterStatus)" }
    $exe=Join-Path ${env:ProgramFiles(x86)} 'KING JIM\TEPRA Label Editor SPC10\SPC10.exe'
    if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'テプラ クリエイターを標準の場所にインストールしてください。' }
    $base=Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
    if ($base.Contains(',')) { throw '一時フォルダー名にカンマが含まれています。' }
    # /GT はテープ情報の照会。印刷用のレイアウトとCSVは作らない。
    $arguments='/pt "{0}.lw1,{0}.csv,1, /GT {0}.txt" "{1}"' -f $base,$Printer
    try {
        $proc=Start-Process -FilePath $exe -ArgumentList $arguments -WindowStyle Hidden -PassThru
        if (!$proc.WaitForExit(20000) -or !(Test-Path -LiteralPath "$base.txt")) {
            throw '本体に照会できません。電源、LAN、テプラ クリエイターの状態を確認してください。'
        }
        $lines=@(Get-Content -LiteralPath "$base.txt" -Encoding Unicode)
        if ($lines.Count -lt 2 -or $lines[1] -notmatch '^0x00\s+' -or
            $lines[0] -notmatch '^0x0([2-6])\s+(9|12|18|24|36)mm\s*$') {
            throw "未対応のテープか取得失敗です。$($lines -join ' / ')"
        }
        $detected=[int]$Matches[2]
        if ($detected -ne @(9,12,18,24,36)[([int]$Matches[1]-2)]) { throw 'テープ幅の応答が不一致です。' }
        return $detected
    } finally {
        if (Test-Path -LiteralPath "$base.txt") { Remove-Item -LiteralPath "$base.txt" }
    }
}
if ($Action -eq 'tape') { Get-TepraTapeWidth; return }
if ($Action -eq 'print' -and !$ConfirmPrint) { throw '実印刷には -ConfirmPrint が必要です。' }
if ($Id) {
    if ($Title -or $Detail) { throw 'Id と自由入力は併用できません。' }
    $row = @($labels | Where-Object id -eq $Id)
    if ($row.Count -ne 1) {throw 'ラベルIDが見つかりません。-Action list で確認してください。'}
    $Title=$row[0].title
    $Detail=$row[0].detail
}
if ([string]::IsNullOrWhiteSpace($Title) -or "$Title$Detail" -match '[\x00-\x1f]' -or "$Title$Detail".Length -gt 160) {
    throw 'タイトル必須。各行は改行なし、合計160字まで。'
}
if ($Action -in 'check','print' -or !$PSBoundParameters.ContainsKey('Width')) {
    $actual=Get-TepraTapeWidth
    if ($PSBoundParameters.ContainsKey('Width') -and $Width -ne $actual) {
        throw "指定 $Width mm、装着 $actual mm。送信していません。"
    }
    $Width=$actual
    "装着テープ幅 $Width mm"
}
if (!$Output) {
    $folder = Join-Path ([IO.Path]::GetTempPath()) 'tepra-print'
    $stem = if ($Id) { $row[0].id } else { [guid]::NewGuid().ToString('N') }
    $Output = Join-Path $folder "$stem-$Width-$Length.png"
}
if ([IO.Path]::GetExtension($Output) -ne '.png') { throw '出力はPNGを指定してください。' }
$Output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Output))
function ConvertTo-TepraPixel([double]$mm) { [int][math]::Round($mm*360/25.4) }
function Write-TepraLine($text,$top,$height) {
    $path = [Drawing2D.GraphicsPath]::new()
    $matrix = [Drawing2D.Matrix]::new()
    try {
        $path.AddString($text,$family,1,100,[PointF]::Empty,[StringFormat]::GenericTypographic)
        $bounds=$path.GetBounds()
        if ($bounds.Width -le 0 -or $bounds.Height -le 0) { throw '表示できない文字列です。' }
        $scale=[math]::Min($inkWidth/$bounds.Width,$height/$bounds.Height)
        if ($scale * $bounds.Height -lt 22) {throw '文字が小さすぎます。短くするかテープ長を増やしてください。'}
        $matrix.Translate(($pageW-$bounds.Width*$scale)/2, $top+($height-$bounds.Height*$scale)/2)
        $matrix.Scale($scale,$scale)
        $matrix.Translate(-$bounds.Left,-$bounds.Top)
        $path.Transform($matrix)
        $g.FillPath([Brushes]::Black,$path)
    } finally { $matrix.Dispose(); $path.Dispose() }
}
$pageW=ConvertTo-TepraPixel $Length
$pageH=ConvertTo-TepraPixel $Width
$inkWidth=ConvertTo-TepraPixel ($Length-12)
$inkHeight=ConvertTo-TepraPixel ([math]::Min($Width-3.5,25))
$img=[Bitmap]::new($pageW,$pageH)
$img.SetResolution(360,360)
try {
    $family=[FontFamily]::new('Meiryo')
    $g=[Graphics]::FromImage($img)
    try {
        $g.Clear([Color]::White)
        $g.SmoothingMode='AntiAlias'
        $y=($pageH-$inkHeight)/2
        if ([string]::IsNullOrWhiteSpace($Detail)) { Write-TepraLine $Title $y $inkHeight }
        else {
            Write-TepraLine $Title $y ($inkHeight*.52)
            Write-TepraLine $Detail ($y+$inkHeight*.64) ($inkHeight*.36)
        }
    } finally { $g.Dispose(); $family.Dispose() }
    $img.Save($Output,[Imaging.ImageFormat]::Png)
    "PNG $Output"
    if ($Action -eq 'preview') { return }
    $doc=[PrintDocument]::new()
    try {
        $doc.PrinterSettings.PrinterName=$Printer
        if (!$doc.PrinterSettings.IsValid -or $doc.PrinterSettings.PrintToFile) { throw '印刷先の設定が無効です。' }
        $doc.PrinterSettings.Copies=1
        $doc.DocumentName="TEPRA $Title"
        $doc.PrintController=[StandardPrintController]::new()
        $page=$doc.DefaultPageSettings
        $tapes=@($doc.PrinterSettings.PaperSizes | Where-Object { $_.PaperName -eq "${Width}mmテープ" })
        if ($tapes.Count -ne 1) { throw "紙種 ${Width}mmテープ がありません。" }
        $paper=[PaperSize]::new($tapes[0].PaperName,$tapes[0].Width,[int][math]::Round($Length/.254))
        # RawKindを保持しないと用紙名に関係なく既定幅で印刷される。
        $paper.RawKind=$tapes[0].RawKind
        $page.PaperSize=$paper
        $page.Landscape=$true
        $page.Margins=[Margins]::new(0,0,0,0)
        # PrintableAreaは縦置き基準。実ジョブと同じ横置きのデバイスで照合する。
        $probe=$doc.PrinterSettings.CreateMeasurementGraphics($page)
        try { $area=$probe.VisibleClipBounds } finally { $probe.Dispose() }
        $w=$Length/.254
        $h=$Width/.254
        $left=($area.Width-$w)/2
        $top=($area.Height-$h)/2
        "Driver $Printer  $($paper.PaperName)  $Length mm  printable $($area.Width*.254) x $($area.Height*.254) mm"
        if ([math]::Abs($area.Width*.254-$Length) -gt 1 -or
            $area.Height*.254 -gt $Width+.4 -or
            $area.Height*.254 -lt $inkHeight*25.4/360+.3) {
            throw 'ドライバーが指定寸法に対応していません。印字範囲を確認してください。'
        }
        if ($Action -eq 'check') { '設定照合済み。印刷なし。'; return }
        $doc.add_PrintPage({
            param($sender,$e)
            $e.Graphics.PageUnit=[GraphicsUnit]::Display
            $clip=$e.Graphics.VisibleClipBounds
            if ([math]::Abs($clip.Width-$area.Width) -gt 2 -or [math]::Abs($clip.Height-$area.Height) -gt 2) {
                $e.Cancel=$true
                throw '印刷時の用紙がプレビューと一致しません。'
            }
            $e.Graphics.DrawImage($img,[RectangleF]::new($left,$top,$w,$h))
            $e.HasMorePages=$false
        })
        $doc.Print()
        '印刷キューに1枚送信しました。'
    } finally { $doc.Dispose() }
} finally { $img.Dispose() }
