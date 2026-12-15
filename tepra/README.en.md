# TEPRA label printing

[日本語](README.md)

Use PowerShell 7 on Windows with Meiryo installed. For a physical printer, install [TEPRA Creator](https://www.kingjim.co.jp/sp/tepra_creator/) in its default location and register the SR5900P with its dedicated driver. The script expects Japanese paper names.

Extract the ZIP and run `install.cmd` to copy the skill to Codex or Claude Code. Start a new session. Existing skills are left intact. For direct use, run these commands in this folder.

```powershell
$tool = '.\tepra-print\scripts\tepra.ps1'
$label = @{Title='Parts A'; Detail='Storage'; Length=60}
& $tool @label -Action preview -Width 12
& $tool -Action list
$label.Printer = Read-Host 'Exact registered queue name'
& $tool @label -Action preview
$label.Width = [int](Read-Host 'Detected width in mm')
& $tool @label -Action check
```

The first preview works offline. PNG files remain in the temporary tepra-print folder. After checking the preview and dimensions, run `& $tool @label -Action print -ConfirmPrint` only if you want one copy. Supported standard tape widths are 9, 12, 18, 24 and 36 mm. Length ranges from 35 to 200 mm.

Run `pwsh -NoProfile -File .\build.ps1` in the source folder to build and test the ZIP offline. Add `-Printer "queue name"` for a non-printing check with the device.
