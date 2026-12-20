# desktop-shell (tool windows)

[日本語](README.md)

An Electron shell that opens the browser-based dev-tools tools (fit-lab, adscope) as desktop apps, without depending on a browser. One `main.js` is packaged as a separate app per tool, configured by `apps/<name>.json`.

- The installer contains only the shell. The tool's logic and page run from the repo's code on every launch: after editing the code or `git pull`, just reopen the app.
- Voice input and output use the shared voice engine ([voice-io](../voice-io/README.en.md)). If the engine is not running and is set up, the shell starts it (with `--exit-when-idle 10`: it exits after 10 minutes with no tool connected).

## Per-app settings (`apps/<name>.json`)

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

- `toolDir` is the tool's folder inside dev-tools. When the installer is built, the repo location is added and bundled as `app-config.json` (`toolDir` made absolute, `devToolsDir` added).
- `${data}` is the data folder picked on first launch (kept in `%USERPROFILE%\.dev-tools-apps\<name>.json`; pick again with the menu item "データの場所を変更" / change data location). `${port}` is `port`.
- `info` is the GET that confirms the server on the port is this tool (returns `{"app": "<name>"}`).
- `shutdown` is the POST sent when the window closes (adscope: `/api/quit`, so it closes the device). If the server has not exited 10 s later, or there is no `shutdown`, the shell stops the server it started by its pid.
- Ports: fit-lab 8775 (separate from its browser default 8765), adscope 8195.

## What the shell does

1. Single instance (a second launch brings the open window to the front).
2. If `/api/info` on the port names this tool, open it. Otherwise start the server with the tool folder's `.venv` python (or `python` on PATH), with `cwd` set to the tool folder, and wait until it answers (up to 60 s). If another program answers on the port, it reports that instead of starting.
3. If the voice engine (`http://127.0.0.1:47840/api/info` returning `{"app": "voice-io"}`) does not answer, start `voice-io\.venv\Scripts\pythonw.exe -m voiceio --exit-when-idle 10` detached with `cwd` `voice-io` (nothing if there is no `.venv`). Closing the shell does not stop the engine.
4. The window title is the page `<title>` plus the tool folder's version (e.g. "fit-lab（main a2f4f38・未 commit の変更あり）", i.e. branch, commit and an uncommitted-changes mark from `git status --porcelain -- .` inside the tool folder only).
5. If the start fails, the window shows the reason and the tail of the server output (retry, change data location, open log, close). The same happens if the server exits while in use.
6. On close, only a server the shell started is stopped (`shutdown`, then the pid). A server started by something else (an agent, another terminal) is left running.

Menu: reload (Ctrl+R, F5), change data location (restarts a server the shell started with the new folder), open data folder, voice engine page (`http://127.0.0.1:47840/` in a separate window), open log, developer tools (F12), quit.

| Location | Contents |
|---|---|
| `%USERPROFILE%\.dev-tools-apps\<name>.json` | data location (`{"data": "..."}`) |
| `%USERPROFILE%\.dev-tools-apps\logs\<name>.log` | shell log and server output |
| `%APPDATA%\dev-tools-<name>\` | Electron's working folder (caches) |

Settings and logs live outside AppData because, when written from inside the Windows Claude app, AppData is redirected elsewhere and differs from what a normally launched app sees. The environment variable `DEV_TOOLS_APPS_HOME` moves `.dev-tools-apps` (for tests).

## Building

```
cd desktop-shell
npm install
npm start -- --app fit-lab        … development launch (runs this folder's main.js)
npm run dist -- --app fit-lab     … installer in dist\fit-lab\ (fit-lab-setup-<version>.exe)
npm run dist -- --app adscope
npm run icons                     … redraw the icons (uses uv and pillow in a temporary environment)
```

- The installer is a per-user one-click install (no admin rights, Start menu shortcut only). It records the repo location at build time, so rebuild it if the repo moves.
- Rebuild the installer only after changing `main.js`, `status.html`, the icons or the settings.
- Icons are a white picture on a rounded square (fit-lab: a caliper, adscope: a waveform). The background colour is the single `BG` constant in `scripts/make_icons.py` (provisional `#0f766e` until the colour of the tool group is decided).
