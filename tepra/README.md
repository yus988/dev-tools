# テプラ印刷キット

[English](README.en.md)

Windows の PowerShell 7 でテプラ PRO SR5900P に日本語ラベルを1枚ずつ印刷します。文字の描画にメイリオを使います。実機には[テプラ クリエイター](https://www.kingjim.co.jp/sp/tepra_creator/)を標準の場所にインストールし、専用ドライバーでプリンターを登録してください。

## 使い方

ZIP をすべて展開し、Codex・Claude Code で使う場合は `install.cmd` でコピー先を選び、新しいセッションで「テプラで『部品 A』をプレビューして」と頼みます。既存のスキルは上書きしません。

PowerShell から直接使う場合は、このフォルダで次を実行します。最初のプレビューはオフラインで動きます。

```powershell
$tool = '.\tepra-print\scripts\tepra.ps1'
$label = @{Title='部品 A'; Detail='保管用'; Length=60}
& $tool @label -Action preview -Width 12
& $tool -Action list
$label.Printer = Read-Host '一覧にある登録名'
& $tool @label -Action preview
$label.Width = [int](Read-Host '表示された装着幅 (mm)')
& $tool @label -Action check
```

PNG は一時フォルダの `tepra-print` に保存されます。印刷するときだけ照合後に `& $tool @label -Action print -ConfirmPrint` を実行してください。通常テープの幅は 9、12、18、24、36 mm、長さは 35～200 mm です。幅の取得失敗や不一致では停止します。

繰り返し使う文面は UTF-8 の JSON 配列（例 `[{"id":"a","title":"部品 A","detail":"保管用"}]`）として作業先に置き、Title と Detail の代わりに `-Catalog <パス> -Id a` を指定できます。

## ZIP の作成

リポジトリのこのフォルダで `pwsh -NoProfile -File .\build.ps1` を実行すると、展開とプレビューを検査して `dist/tepra-print.zip` を作ります。`-Printer "登録名"` を加えると、印刷せずに実機で幅の照合も検査します。
