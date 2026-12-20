# voice-io（声のエンジン）

[English](README.en.md)

マイク・声の区切り・文字起こし・読み上げを 1 つの常駐にまとめ、声で入出力するツール（fit-lab・adscope・声の秘書など）が HTTP でつなぐためのエンジン。両手がふさがる組み立て・計測の作業で、声で入れて声で返すツールの土台にする。

- 文字起こしも読み上げも PC の中で行う（ネットのサービスを使わない）。ブラウザの音声認識（Web Speech）に頼らないので、どのブラウザ・Electron の窓からでも同じように使える。
- マイクを使うのはこのエンジンだけ。どのツールも聞いていない間はマイクを閉じる（Windows のマイクの印が消える）。
- 読み上げはすべてこのエンジンが鳴らし、鳴らしている間（と、その後の少しの間）はマイクの音を捨てる。自分の読み上げを命令として拾わない。

## 前提

- Windows 10/11、Python 3.12 以上。
- 文字起こしのモデル `whisper-large-v3-turbo-Q8_0.gguf` と、声の区切りのモデル `silero-vad-v6.2-F32.gguf`（[transcribe.cpp](https://pypi.org/project/transcribe-cpp/) の形式）。Hugging Face のキャッシュか、[Handy](https://github.com/cjpais/Handy) を入れた場所から自動で探す。見つからなければ `config.json` の `asr.model`・`vad.model` に場所を書く。
- GPU があれば使う（文字起こしのモデルで約 0.9 GB）。起動の最初の 1 回だけ、準備に十数秒かかる。
- 読み上げは [VOICEVOX](https://voicevox.hiroshiba.jp/)（既定は春日部つむぎ）。VOICEVOX を入れておけば、エンジン（`vv-engine\run.exe`）が動いていないときは画面なしで起動する。VOICEVOX が無いときは Windows の声（SAPI。既定は Haruka）で読み、60 秒ごとに確かめて、使えるようになれば切り替える。VOICEVOX の声で作った音声を公開するときは、各キャラクターの利用規約に従ってクレジット（例「VOICEVOX:春日部つむぎ」）を付ける。

## 入れ方と起動

```
scripts\setup.cmd          … .venv を作り、依存を入れる
scripts\install-task.cmd   … ログオン時に常駐するタスクを登録して起動する（エクスプローラーからダブルクリック）
scripts\uninstall-task.cmd … タスクを外す
```

手で起動するときは `.venv\Scripts\python.exe -m voiceio`。状態のページは `http://127.0.0.1:47840/`（マイクの選択、入力のレベル、つないでいるツール、聞き取った文の記録、試しの読み上げ）。

| 引数 | 意味 |
|---|---|
| `--home <dir>` | データの置き場（既定 `%USERPROFILE%\.voice-io`、環境変数 `VOICE_IO_HOME`） |
| `--port <n>` | 待ち受けのポート（既定は `config.json` の `server.port` = 47840。0 で空きのポート） |
| `--exit-when-idle <分>` | つないでいるツールが無いまま、この分数たったら終わる（アプリの窓が起動したとき用。常駐のタスクは付けない） |
| `--source wav:<file>` | マイクの代わりに WAV（16 kHz mono）を流す。試験用。マイクを開くはずの間だけ実時間で流し、終わった後は無音を流す |
| `--player null` | 読み上げを鳴らさず、長さだけ待つ。試験用 |

データの置き場には `config.json`（設定）、`logs\`（日ごとの記録。起動・接続・マイクの開け閉め・エラーだけで、聞き取った文と読み上げの文は残さない）、`cache\`（読み上げの WAV。文ごとに残し、古いものから消して 500 個まで）を置く。

## 設定（`config.json`）

| 項目 | 既定 | 意味 |
|---|---|---|
| `server.port` | 47840 | 待ち受けのポート |
| `audio.input_device` | `""` | マイク（名前の一部か番号。空は Windows の既定） |
| `audio.output_device` | `""` | スピーカー（同上） |
| `asr.model` / `asr.language` / `asr.prompt` | `""` / `"ja"` / `""` | 文字起こしのモデル・言語・前置き（空なら渡さない） |
| `vad.model` | `""` | 声の区切りのモデル |
| `vad.start_prob` / `vad.end_prob` / `vad.start_frames` | 0.5 / 0.35 / 3 | 発話の始まり・終わりの判定 |
| `vad.end_silence_ms` | 700 | 発話の終わりとみなす無音の長さの既定（ツールが `listen` で長くできる） |
| `vad.max_s` | 20 | 1 つの発話の長さの上限（秒） |
| `vad.preroll_ms` / `vad.min_speech_ms` | 320 / 300 | 始まりの前に含める長さ／これより短い発話は捨てる |
| `tts.engine` | `"voicevox"` | `voicevox`（無ければ Windows の声）か `sapi` |
| `tts.voicevox_url` | `"http://127.0.0.1:50021"` | VOICEVOX のエンジンの場所 |
| `tts.voicevox_speaker` / `tts.voicevox_style` | `"春日部つむぎ"` / `"ノーマル"` | 声（キャラクターとスタイルの名前の一部。例 `ずんだもん`） |
| `tts.voicevox_engine_path` | `""` | `run.exe` の場所（空なら VOICEVOX を入れた場所を探す） |
| `tts.speed` | 1.1 | 話す速さ（VOICEVOX） |
| `tts.voice` | `"Haruka"` | Windows の声（SAPI）の名前の一部 |
| `tts.echo_tail_s` | 0.4 | 読み上げの後、マイクの音を捨て続ける長さ |
| `tone.frequency` | 392.0 | 聞き取り中の音の高さ（Hz。G4） |
| `tone.volume` | 0.08 | 聞き取り中の音の大きさ（0〜1。2 乗して振幅にし、低い音は A 特性の逆で足す。0 なら鳴らさない） |

## HTTP API

`127.0.0.1` だけで待つ。守り:

- `Host` が `127.0.0.1:<port>` か `localhost:<port>` のときだけ答える（DNS rebinding を防ぐ）。
- `Origin` が付いた要求は、`http://127.0.0.1:<任意のポート>` か `http://localhost:<任意のポート>` のときだけ受ける（同じ PC のツールのページだけ。ネットのページや、Tailscale などで外から開いたページは断る）。受けたときは `Access-Control-Allow-Origin` にその origin を返す。
- POST はヘッダー `X-VoiceIO: 1` が要る（`OPTIONS` の preflight には、上の origin にだけ許可を返す）。本文は 64 KB まで、断るときも読み終えてから返す。

| 要求 | 中身 |
|---|---|
| `GET /api/info` | `{"app": "voice-io", "version", "branch", "commit", "dirty"}` |
| `GET /api/status` | 全体の状態（下の `status` の形） |
| `GET /api/events?client=<名前>&level=1&monitor=1` | SSE。下の「出来事」。`level=1` のときだけ入力のレベルも送る。`monitor=1` は聞いていなくても聞き取った文を受ける（状態のページ用。聞く接続には数えない） |
| `POST /api/listen` | `{"conn", "on", "end_silence_ms"?, "max_s"?, "prompt"?, "tone"?}`。この接続が聞くかどうか。`tone: true` なら、聞いている間、聞き取り中の音を鳴らす（下の「聞き取り中の音」）。`prompt`（200 字まで）は文字起こしの前置きで、そのツールで話す言葉の例を書くと、数値・決まった言葉の聞き取りがよくなる（例 `1番 8.45。2番 12.3。V2。V3 0.5。取り消し。次。`） |
| `POST /api/speak` | `{"text", "client"?, "interrupt"?}` → `{"id"}`。読み上げの列に足す。`interrupt` なら列を空にし、鳴っているものも止めてから読む |
| `POST /api/stop-speaking` | 読み上げを止め、列を空にする |
| `POST /api/prepare` | `{"texts": [...]}`。読み上げの WAV を先に作っておく（決まり文句をすぐ返すため） |
| `GET /api/devices` | `{"inputs": [...], "outputs": [...]}`（`{index, name}` の並び。Windows の既定の音の仕組み〔host API〕の機器だけ） |
| `GET /api/history` | `{"utterances": [...]}`（最近 50 の聞き取った文。`utterance` の形に、配った先の `clients` を足したもの） |
| `POST /api/config` | `{"input_device"?, "output_device"?, "voice"?}`。`config.json` に書き、マイクが開いていれば開き直す。返事は `status` の形。機器が見つからなければ 400 |
| `POST /api/shutdown` | 終わる |
| `GET /` | 状態のページ |
| `GET /client.js` | ブラウザのツールが使うクライアント（下） |

### 聞く・聞かないの決まり

- 聞くかどうかは SSE の接続ごとに持つ。`/api/events` につなぐと最初の出来事 `hello` で接続の番号 `conn` が届くので、それを付けて `POST /api/listen` する。
- 聞いている接続が 1 つでもあればマイクを開き、無くなれば閉じる。接続が切れれば、その接続の「聞く」は消える（窓を閉じたツールのせいでマイクが開いたままにならない）。
- 文字起こしの前置きは、聞いている接続の `prompt` を（重ならないものを）つないだもの。どの接続も渡さなければ `asr.prompt`。
- 発話の終わりとみなす無音の長さは、聞いている接続が求めた `end_silence_ms` の一番長いもの（求めが無ければ `vad.end_silence_ms`）。求めの無い接続は `vad.end_silence_ms` を求めたものとして数える。`max_s` も同じ。
- whisper が無音から作りがちな決まり文句（「ご視聴ありがとうございました」など）と空の文は配らない。
- 聞き取った文は、聞いている接続すべてに送る。どのツール向けの言葉かは、受けた側が決める（声の秘書は呼びかけの言葉、fit-lab は数値と決まった言葉）。

### 聞き取り中の音

- `tone: true` で聞いている接続があり、マイクが開いている間、静かなサイン波（`tone.frequency`・`tone.volume`）を鳴らす。声で命令を受けている間など、今声が通る状態だと話す人に伝えるためのもの。
- 読み上げの列に何かある間・鳴らしている間・その後の `tts.echo_tail_s` の間は止め、過ぎたら鳴らし直す。鳴らし始めと止めるときは 50 ms でフェードする。読み上げとは別の出力ストリームで鳴らす。
- 既定の大きさは、振幅で約 -51 dBFS（`tone.volume` 0.08）。合成の声（最大 -20 dBFS）に 392 Hz の音を -50・-40・-30 dBFS で混ぜて、本物の声の区切りと文字起こしに通したところ、音だけ（5 秒）では区切りが立たず、声の文字起こしは句読点の違いだけだった（5 文 × 2 種類の声。マイクで拾う大きさは、スピーカーの音量と置き方で変わる）。

### 出来事（SSE）

各行は `event: <種類>` と `data: <JSON>`。15 秒ごとに `: ping` を送る。

| 種類 | data |
|---|---|
| `hello` | `{"conn", "status"}`（つないだ直後に 1 回） |
| `status` | `status` の形（状態が変わったとき） |
| `speech` | `{"on": true/false}`（声が始まった・終わった。画面の「聞き取り中」用） |
| `utterance` | `{"id", "text", "duration_s", "cut", "t"}`（聞き取った文。`cut` は長さの上限で切ったとき。`t` は時刻） |
| `speak_start` | `{"id", "text", "client"}` |
| `spoken` | `{"id", "interrupted"}`（鳴らし終えて、マイクの音を捨てる間も過ぎた。ここから先の発話は聞く。次の読み上げが列にあるときは、鳴らし終えた時点で送る。止めた・割り込まれた・鳴らせなかったものは `interrupted: true`） |
| `level` | `{"db"}`（マイクが開いている間、0.1 秒ごとの最大の音量。`level=1` の接続だけ） |
| `error` | `{"message"}` |

`status` の形:

```json
{"state": "starting | ready | error", "error": null, "notice": null,
 "mic_open": false, "input_device": "…", "output_device": "…",
 "input_setting": "", "output_setting": "", "voice": "Haruka", "tts": "VOICEVOX:春日部つむぎ（ノーマル）",
 "listeners": [{"conn": 3, "client": "fit-lab", "end_silence_ms": 700, "max_s": 20, "prompt": null, "tone": false}],
 "clients": [{"conn": 3, "client": "fit-lab", "listening": true}],
 "speaking": false, "tone": false, "version": "…", "branch": "…", "commit": "…", "dirty": false, "stale": false,
 "title": "voice-io 0.1.0（voice-io a2f4f38）"}
```

`state` が `starting` の間（モデルの読み込みと温め）も接続と `listen` は受け、`ready` になってから聞き始める。読み上げは `starting` の間も使える。`input_device`・`output_device` は実際に使う機器の名前、`input_setting`・`output_setting` は `config.json` の値。`dirty` は voice-io のフォルダの中の未 commit の変更、`stale` は起動した後に repo の HEAD が変わったこと（開き直しを促す）。

## ブラウザのツールから使う（`/client.js`）

```html
<script src="http://127.0.0.1:47840/client.js"></script>   <!-- 読めなければ window.VoiceIO は無い -->
```

```js
const vio = VoiceIO.connect({
  client: "fit-lab", level: true,
  onUtterance(u) { /* u.text */ }, onSpeech(on) {}, onSpeak(ev) {}, onStatus(s) {}, onLevel(db) {},
  onConnection(ok) { /* エンジンにつながった・切れた */ },
});
vio.listen(true, { endSilenceMs: 600 });   // つなぎ直しても、求めた状態を送り直す（tone: true で聞き取り中の音）
vio.speak("8.45 を記録しました", { interrupt: true });   // → Promise<id>
vio.stopSpeaking();
vio.prepare(["記録しました", "取り消しました"]);   // 決まり文句の WAV を先に作る
vio.close();
```

- `onSpeak(ev)` の `ev` は `{type: "start", id, text, client}`（`speak_start`）か `{type: "end", id, interrupted}`（`spoken`）。
- `onError(message)` で出来事 `error` と、API の失敗を受ける。`monitor: true` で `monitor=1` を付けてつなぐ。

`VoiceIO.base`（既定は `client.js` を読んだ場所の origin。分からなければ `http://127.0.0.1:47840`）でエンジンの場所を変えられる。EventSource は切れると自分でつなぎ直し、つなぎ直すたびに `listen` を送り直す。

## 試験

```
.venv\Scripts\python.exe -m pytest -q
```

マイクもスピーカーも使わない（声の区切り・文字起こし・読み上げは差し替える）。本物のモデルを通す確かめは、`--home <一時フォルダ> --port 0 --source wav:<file> --player null` で起動し、SSE で `listen` して `utterance` を見る。
