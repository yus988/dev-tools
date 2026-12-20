# voice-io (voice engine)

[日本語](README.md)

A resident engine that bundles the microphone, speech segmentation, transcription and text-to-speech, so that tools which talk and listen (fit-lab, adscope, a voice assistant and so on) can connect to it over HTTP. It is the base for tools you operate by voice while both hands are busy assembling or measuring.

- Transcription and speech synthesis run on the PC (no network service). It does not rely on the browser's speech recognition (Web Speech), so it works the same from any browser or Electron window.
- Only this engine uses the microphone. While no tool is listening, the microphone is closed (the Windows microphone indicator disappears).
- All speech output is played by this engine, and microphone audio is discarded while it plays (and for a short time after), so the engine does not pick up its own voice as a command.

## Requirements

- Windows 10/11, Python 3.12 or later.
- The transcription model `whisper-large-v3-turbo-Q8_0.gguf` and the voice activity model `silero-vad-v6.2-F32.gguf` (in the [transcribe.cpp](https://pypi.org/project/transcribe-cpp/) format). They are found automatically in the Hugging Face cache or where [Handy](https://github.com/cjpais/Handy) is installed. Otherwise, set their paths in `asr.model` / `vad.model` of `config.json`.
- Uses the GPU if there is one (about 0.9 GB for the transcription model). The first start-up takes a dozen seconds or so to prepare.
- Speech output uses the Windows voices (SAPI, Haruka by default).

## Install and start

```
scripts\setup.cmd          … creates .venv and installs the dependencies
scripts\install-task.cmd   … registers a task that runs at logon and starts it (double-click it in Explorer)
scripts\uninstall-task.cmd … removes the task
```

To start it by hand: `.venv\Scripts\python.exe -m voiceio`. The status page is `http://127.0.0.1:47840/` (microphone selection, input level, connected tools, recognised text, a test of speech output).

| Argument | Meaning |
|---|---|
| `--home <dir>` | Data folder (default `%USERPROFILE%\.voice-io`, or the environment variable `VOICE_IO_HOME`) |
| `--port <n>` | Port to listen on (default `server.port` in `config.json` = 47840; 0 picks a free port) |
| `--exit-when-idle <min>` | Exit after this many minutes with no connected tool (for when an app window starts the engine; the logon task does not use it) |
| `--source wav:<file>` | Stream a WAV (16 kHz mono) instead of the microphone. For tests. It streams in real time only while the microphone would be open, and streams silence after the end |
| `--player null` | Do not play speech; only wait for its length. For tests |

The data folder holds `config.json` (settings), `logs\` (a log per day: start-up, connections, microphone open/close and errors only; recognised text and spoken text are not logged) and `cache\` (speech WAVs, one per sentence, the oldest removed beyond 500).

## Settings (`config.json`)

| Key | Default | Meaning |
|---|---|---|
| `server.port` | 47840 | Port to listen on |
| `audio.input_device` | `""` | Microphone (part of its name, or its number; empty is the Windows default) |
| `audio.output_device` | `""` | Speaker (same) |
| `asr.model` / `asr.language` / `asr.prompt` | `""` / `"ja"` / `""` | Transcription model, language and prompt (not passed when empty) |
| `vad.model` | `""` | Voice activity model |
| `vad.start_prob` / `vad.end_prob` / `vad.start_frames` | 0.5 / 0.35 / 3 | Start/end of speech detection |
| `vad.end_silence_ms` | 700 | Default silence that ends an utterance (a tool can lengthen it with `listen`) |
| `vad.max_s` | 20 | Longest utterance (seconds) |
| `vad.preroll_ms` / `vad.min_speech_ms` | 320 / 300 | Audio kept before the start / utterances shorter than this are dropped |
| `tts.voice` | `"Haruka"` | SAPI voice (part of its name) |
| `tts.echo_tail_s` | 0.4 | How long microphone audio is still discarded after speech output |
| `tone.frequency` | 392.0 | Pitch of the listening tone (Hz; G4) |
| `tone.volume` | 0.08 | Loudness of the listening tone (0–1; squared into an amplitude, low pitches boosted by inverse A-weighting; 0 turns it off) |

## HTTP API

Listens on `127.0.0.1` only. Protections:

- Answers only when `Host` is `127.0.0.1:<port>` or `localhost:<port>` (prevents DNS rebinding).
- A request with an `Origin` is accepted only from `http://127.0.0.1:<any port>` or `http://localhost:<any port>` (pages of tools on the same PC only; pages on the internet, or opened from outside through Tailscale and the like, are refused). When accepted, that origin is returned in `Access-Control-Allow-Origin`.
- POST needs the header `X-VoiceIO: 1` (an `OPTIONS` preflight is allowed only for the origins above). Bodies are limited to 64 KB, and the body is read to the end even when the request is refused.

| Request | Contents |
|---|---|
| `GET /api/info` | `{"app": "voice-io", "version", "branch", "commit", "dirty"}` |
| `GET /api/status` | Overall state (the `status` shape below) |
| `GET /api/events?client=<name>&level=1&monitor=1` | SSE; the events below. The input level is sent only with `level=1`. `monitor=1` receives recognised text without listening (for the status page; not counted as a listener) |
| `POST /api/listen` | `{"conn", "on", "end_silence_ms"?, "max_s"?, "prompt"?, "tone"?}`. Whether this connection listens. With `tone: true` the listening tone plays while it listens (see "Listening tone") |
| `POST /api/speak` | `{"text", "client"?, "interrupt"?}` → `{"id"}`. Adds to the speech queue. With `interrupt`, empties the queue and stops what is playing first |
| `POST /api/stop-speaking` | Stops speech and empties the queue |
| `POST /api/prepare` | `{"texts": [...]}`. Makes the speech WAVs in advance (so fixed phrases come back at once) |
| `GET /api/devices` | `{"inputs": [...], "outputs": [...]}` (lists of `{index, name}`; devices of the default Windows host API only) |
| `GET /api/history` | `{"utterances": [...]}` (the last 50 recognised texts; the `utterance` shape plus `clients`, the tools it was sent to) |
| `POST /api/config` | `{"input_device"?, "output_device"?, "voice"?}`. Written to `config.json`; the microphone is reopened if open. Replies with the `status` shape; 400 if the device is not found |
| `POST /api/shutdown` | Exits |
| `GET /` | Status page |
| `GET /client.js` | Client for browser tools (below) |

### Listening rules

- Listening is held per SSE connection. Connect to `/api/events`; the first event `hello` carries the connection number `conn`. Send it with `POST /api/listen`.
- The microphone is open while at least one connection listens and closed when none does. When a connection drops, its listening goes away (a tool whose window was closed cannot keep the microphone open).
- The silence that ends an utterance is the longest `end_silence_ms` requested by the listening connections (`vad.end_silence_ms` when none asked). A connection without a request counts as requesting `vad.end_silence_ms`. The same goes for `max_s`.
- Fixed phrases that whisper tends to produce from silence (such as 「ご視聴ありがとうございました」) and empty text are not sent.
- Recognised text is sent to every listening connection. The receiving tool decides whether the words are meant for it (a voice assistant looks for its wake word, fit-lab for numbers and fixed words).

### Listening tone

- While a connection listens with `tone: true` and the microphone is open, a quiet sine wave (`tone.frequency`, `tone.volume`) plays, so the speaker knows their voice is getting through (for example while a command is being taken).
- It stops while anything is queued or playing for speech output and for `tts.echo_tail_s` after it, then resumes. It fades in and out over 50 ms and plays on its own output stream, separate from speech output.
- The default level is about -51 dBFS in amplitude (`tone.volume` 0.08). Mixing a 392 Hz tone at -50, -40 and -30 dBFS into synthetic speech (peaking at -20 dBFS) and running the real VAD and transcription: the tone alone (5 s) opened no segment, and the transcripts of the speech differed only in punctuation (5 sentences, 2 voices). How loud the microphone picks it up depends on the speaker volume and placement.

### Events (SSE)

Each event is `event: <kind>` and `data: <JSON>`. `: ping` is sent every 15 seconds.

| Kind | data |
|---|---|
| `hello` | `{"conn", "status"}` (once, right after connecting) |
| `status` | The `status` shape (when the state changes) |
| `speech` | `{"on": true/false}` (voice started/ended; for a "listening" indicator) |
| `utterance` | `{"id", "text", "duration_s", "cut", "t"}` (recognised text; `cut` when cut at the length limit; `t` is the time) |
| `speak_start` | `{"id", "text", "client"}` |
| `spoken` | `{"id", "interrupted"}` (finished playing and the discard time has passed; speech from here on is heard. When another item is queued, sent when playback ends. Stopped, interrupted or failed items have `interrupted: true`) |
| `level` | `{"db"}` (while the microphone is open, the peak level every 0.1 s; `level=1` connections only) |
| `error` | `{"message"}` |

The `status` shape:

```json
{"state": "starting | ready | error", "error": null, "notice": null,
 "mic_open": false, "input_device": "…", "output_device": "…",
 "input_setting": "", "output_setting": "", "voice": "Haruka",
 "listeners": [{"conn": 3, "client": "fit-lab", "end_silence_ms": 700, "max_s": 20, "prompt": null, "tone": false}],
 "clients": [{"conn": 3, "client": "fit-lab", "listening": true}],
 "speaking": false, "tone": false, "version": "…", "branch": "…", "commit": "…", "dirty": false, "stale": false,
 "title": "voice-io 0.1.0（voice-io a2f4f38）"}
```

While `state` is `starting` (loading and warming up the models), connections and `listen` are accepted; listening begins once it is `ready`. Speech output works during `starting` too. `input_device` / `output_device` are the names of the devices in use; `input_setting` / `output_setting` are the values in `config.json`. `dirty` means uncommitted changes inside the voice-io folder; `stale` means the repo's HEAD changed after start-up (asks you to reopen).

## Using it from a browser tool (`/client.js`)

```html
<script src="http://127.0.0.1:47840/client.js"></script>   <!-- if it fails to load, window.VoiceIO is absent -->
```

```js
const vio = VoiceIO.connect({
  client: "fit-lab", level: true,
  onUtterance(u) { /* u.text */ }, onSpeech(on) {}, onSpeak(ev) {}, onStatus(s) {}, onLevel(db) {},
  onConnection(ok) { /* connected to / lost the engine */ },
});
vio.listen(true, { endSilenceMs: 600 });   // re-sent after every reconnect
vio.speak("8.45 recorded", { interrupt: true });   // → Promise<id>
vio.stopSpeaking();
vio.prepare(["Recorded", "Cancelled"]);   // make fixed phrases in advance
vio.close();
```

- `ev` of `onSpeak(ev)` is `{type: "start", id, text, client}` (`speak_start`) or `{type: "end", id, interrupted}` (`spoken`).
- `onError(message)` receives `error` events and failed API calls. `monitor: true` connects with `monitor=1`.

`VoiceIO.base` (default: the origin `client.js` was loaded from, else `http://127.0.0.1:47840`) changes where the engine is. EventSource reconnects by itself, and `listen` is re-sent on every reconnect.

## Tests

```
.venv\Scripts\python.exe -m pytest -q
```

They use neither the microphone nor the speaker (speech segmentation, transcription and speech output are replaced). To check with the real models, start it with `--home <temp folder> --port 0 --source wav:<file> --player null`, `listen` over SSE and watch the `utterance` events.
