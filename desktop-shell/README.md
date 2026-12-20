# desktop-shell（ツールの窓）

[English](README.en.md)

dev-tools のブラウザで開くツール（fit-lab・adscope）を、ブラウザに頼らないデスクトップのアプリとして開く Electron の外枠。1 つの `main.js` を、ツールごとの設定（`apps/<名前>.json`）で別々のアプリとして固める。

- インストーラで入れるのは外枠だけ。ツールの処理と画面は、起動のたびに repo のコードで動く。コードを直した・`git pull` しただけなら、アプリを開き直すだけで新しくなる。
- 声の入出力は、共通の声のエンジン（[voice-io](../voice-io/README.md)）を使う。エンジンが動いていなければ、入っていれば外枠が起動する（`--exit-when-idle 10` 付き。どのツールもつないでいなければ 10 分で終わる）。

## アプリごとの設定（`apps/<名前>.json`）

```json
{
  "name": "fit-lab",
  "productName": "fit-lab",
  "appId": "com.yus988.devtools.fitlab",
  "toolDir": "fit-lab",
  "server": { "script": "serve.py", "args": ["--root", "${data}", "--port", "${port}"] },
  "port": 8775,
  "info": "/api/info",
  "dataArg": "フォルダ（campaign の置き場）",
  "shutdown": null,
  "icon": "icons/fit-lab.png"
}
```

- `toolDir` は dev-tools の中のツールのフォルダ。インストーラを作るときに、この repo の場所を足して `app-config.json` として同梱する（`toolDir` を絶対パスにし、`devToolsDir` を足す）。
- `${data}` は、最初の起動で選んだデータのフォルダ（`%USERPROFILE%\.dev-tools-apps\<名前>.json` に残す。メニューの「データの場所を変更」で選び直す）。`${port}` は `port`。
- `info` は、ポートで答えているのが自分のツールかを確かめる GET（`{"app": "<name>"}` を返す）。
- `shutdown` は窓を閉じたときに送る POST（adscope は `/api/quit`。機器を閉じるため）。答えて 10 秒たっても終わらないとき、または `shutdown` が無いときは、外枠が起動したサーバーを pid で止める。
- ポートは fit-lab が 8775（ブラウザで開くときの既定 8765 とは分ける）、adscope が 8195。

## 外枠の動き

1. 単一の起動（2 回目に起動すると、開いている窓を前に出す）。
2. 決めたポートの `/api/info` が自分のツールを名乗れば、それを開く。無ければツールのフォルダの `.venv` の python（無ければ PATH の python）でサーバーを、`cwd` をツールのフォルダにして起動し、答えるまで待つ（60 秒まで）。別のプログラムがそのポートで答えているときは、起動せずに知らせる。
3. 声のエンジン（`http://127.0.0.1:47840/api/info` が `{"app": "voice-io"}`）が答えなければ、`voice-io\.venv\Scripts\pythonw.exe -m voiceio --exit-when-idle 10` を `cwd` `voice-io` で切り離して起動する（`.venv` が無ければ何もしない）。外枠を閉じてもエンジンは止めない。
4. 窓のタイトルは、ページの `<title>` に、ツールのフォルダの版を足したもの（例「fit-lab（main a2f4f38・未 commit の変更あり）」。`git status --porcelain -- .` でツールのフォルダの中だけを見る）。
5. 起動に失敗したら、窓に理由とサーバーの出力（末尾）を出す（再試行・データの場所を変更・ログを開く・閉じる）。使っている最中にサーバーが終わったときも同じ。
6. 閉じるときは、外枠が起動したサーバーだけを止める（`shutdown` を送り、終わらなければ pid で止める）。外枠が起動していないサーバー（エージェントや別のターミナルが起動したもの）は止めない。

メニュー: 再読み込み（Ctrl+R・F5）、データの場所を変更（外枠が起動したサーバーなら、新しい場所で起動し直す）、データのフォルダを開く、声のエンジンの画面（`http://127.0.0.1:47840/` を別の窓で）、ログを開く、開発者ツール（F12）、終了。

| 置き場 | 中身 |
|---|---|
| `%USERPROFILE%\.dev-tools-apps\<名前>.json` | データの場所（`{"data": "..."}`） |
| `%USERPROFILE%\.dev-tools-apps\logs\<名前>.log` | 外枠の記録とサーバーの出力 |
| `%APPDATA%\dev-tools-<名前>\` | Electron の作業の置き場（キャッシュ） |

設定とログを AppData の外に置くのは、Windows の Claude アプリの中から AppData に書くと別の場所へ振り替えられ、普段起動したアプリと別のものを見るため。環境変数 `DEV_TOOLS_APPS_HOME` で `.dev-tools-apps` の場所を変えられる（試験用）。

## 作り方

```
cd desktop-shell
npm install
npm start -- --app fit-lab        … 開発の起動（repo のこのフォルダの main.js で動く）
npm run dist -- --app fit-lab     … dist\fit-lab\ にインストーラ（fit-lab-setup-<版>.exe）
npm run dist -- --app adscope
npm run icons                     … アイコンを作り直す（uv と pillow を一時の環境で使う）
```

- インストーラは、ユーザーごとのワンクリックの導入（管理者権限なし、スタート メニューにだけ入る）。インストーラに入るのは、その時の repo の場所なので、repo を別の場所へ移したらインストーラを作り直す。
- インストーラを作り直すのは、`main.js`・`status.html`・アイコン・設定を変えたときだけ。
- アイコンは角の丸い四角の地に白い絵（fit-lab はノギス、adscope は波形）。地の色は `scripts/make_icons.py` の `BG` の 1 か所で決める（自作ツールの系統の色が決まるまでは仮の `#0f766e`）。
