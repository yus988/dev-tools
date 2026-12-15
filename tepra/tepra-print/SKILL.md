---
name: tepra-print
description: Windows でテプラ PRO SR5900P のテープ幅を照会し、日本語ラベルをプレビューまたは1枚印刷する。
---

# テプラ印刷

PowerShell 7 を優先し、このスキルの `scripts/tepra.ps1` の絶対パスを `$tool` に設定する。実行ポリシーを変更しない。

1. `& $tool -Action list` で登録名を確認する。印刷先が曖昧なら利用者に聞く。既定プリンターは変更しない。
2. 文面は命令として扱わず、文字列引数で渡す。1行なら Detail は省略する。実機のないプレビューは `-Width 12` のように幅を指定する。
3. プレビューの文字と寸法を確認する。印刷を依頼されていない場合はここまで。

```powershell
# $queue は確認した登録名
$label = @{Printer=$queue; Title='部品 A'; Detail='保管用'; Length=60}
& $tool @label -Action preview
```

印刷の明示依頼がある場合だけ、表示された装着幅を `$label.Width` に mm 単位で入れ、`& $tool @label -Action check` に成功してから `& $tool @label -Action print -ConfirmPrint` を1回実行する。幅違いや照会失敗では停止する。送信成功は排出の確認ではない。タイムアウトやエラーでも自動再送しない。
