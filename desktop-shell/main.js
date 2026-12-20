// dev-tools のツール（fit-lab・adscope）のデスクトップの外枠。
// ツールのフォルダの Python サーバーを起動し（既に決めたポートで答えていればそれを使う）、その画面を窓で開く。
// 処理と画面は起動のたびに repo のコードで動く。インストーラに入るのはこの外枠と app-config.json だけ。
// 声のエンジン voice-io が動いていなければ、入っていれば切り離して起動する（外枠を閉じても止めない）。
'use strict'

const { app, BrowserWindow, Menu, dialog, ipcMain, nativeTheme, shell } = require('electron')
const { spawn, spawnSync } = require('node:child_process')
const fs = require('node:fs')
const http = require('node:http')
const os = require('node:os')
const path = require('node:path')

// 設定とログの置き場。AppData の外に置く（Windows の Claude アプリの中から書くと AppData は別の場所へ振り替えられる）
const SETTINGS_DIR = process.env.DEV_TOOLS_APPS_HOME || path.join(os.homedir(), '.dev-tools-apps')
const VOICE_PORT = 47840
const VOICE_ORIGIN = `http://127.0.0.1:${VOICE_PORT}`
const VOICE_IDLE_MINUTES = '10'
const START_TIMEOUT_MS = 60_000
const SHUTDOWN_WAIT_MS = 10_000
const OUTPUT_KEEP_CHARS = 16_000 // 失敗の画面に出すサーバーの出力（末尾）
const LOG_ROTATE_BYTES = 5 * 1024 * 1024

let cfg = null // アプリの設定（apps/<名前>.json + toolDir・devToolsDir の絶対パス）
let logPath = ''
let mainWin = null
let voiceWin = null
let versionLabel = ''
let serverChild = null // 自分が起動したサーバーだけを持つ
let serverOutput = ''
let launching = false
let stopping = false
let quitting = false

// ---------- 設定 ----------

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''))
  } catch {
    return null
  }
}

function argValue(name) {
  const i = process.argv.indexOf(name)
  return i >= 0 ? process.argv[i + 1] : undefined
}

// インストール版は resources/app-config.json（scripts/dist.js が書く）。開発の起動は electron . --app <名前>
function loadAppConfig() {
  if (app.isPackaged) {
    const c = readJson(path.join(process.resourcesPath, 'app-config.json'))
    if (!c) throw new Error(`app-config.json を読めません: ${process.resourcesPath}`)
    return c
  }
  const name = argValue('--app') || process.env.DEV_TOOLS_APP
  const spec = name && readJson(path.join(__dirname, 'apps', `${name}.json`))
  if (!spec) throw new Error('開発の起動は electron . --app <名前>（apps/<名前>.json）')
  const devToolsDir = path.resolve(__dirname, '..')
  return { ...spec, toolDir: path.resolve(devToolsDir, spec.toolDir), devToolsDir }
}

function settingsPath() {
  return path.join(SETTINGS_DIR, `${cfg.name}.json`)
}

function readSettings() {
  return readJson(settingsPath()) || {}
}

function writeSettings(settings) {
  fs.mkdirSync(SETTINGS_DIR, { recursive: true })
  fs.writeFileSync(settingsPath(), JSON.stringify(settings, null, 2) + '\n')
}

function origin() {
  return `http://127.0.0.1:${cfg.port}`
}

// ---------- ログ ----------

function prepareLog() {
  const dir = path.join(SETTINGS_DIR, 'logs')
  fs.mkdirSync(dir, { recursive: true })
  logPath = path.join(dir, `${cfg.name}.log`)
  try {
    if (fs.statSync(logPath).size > LOG_ROTATE_BYTES) fs.renameSync(logPath, path.join(dir, `${cfg.name}.old.log`))
  } catch {
    /* まだ無い */
  }
  fs.appendFileSync(logPath, '')
}

function logLine(text) {
  try {
    fs.appendFileSync(logPath, `[${new Date().toISOString()}] [shell] ${text}\n`)
  } catch {
    /* ログが書けなくても続ける */
  }
}

// ---------- HTTP ----------

function request(port, method, urlPath, { headers = {}, body = null, timeout = 1500 } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: urlPath, method, headers, timeout }, (res) => {
      let text = ''
      res.setEncoding('utf8')
      res.on('data', (c) => (text += c))
      res.on('end', () => resolve({ status: res.statusCode, body: text }))
    })
    req.on('timeout', () => req.destroy(new Error('timeout')))
    req.on('error', reject)
    req.end(body)
  })
}

// ポートの /api/info: 'ours'（自分のツール）/ 'other'（別のものが答える）/ 'none'（答えない）
async function probeInfo(port, infoPath, appName) {
  try {
    const res = await request(port, 'GET', infoPath)
    try {
      if (res.status === 200 && JSON.parse(res.body).app === appName) return 'ours'
    } catch {
      /* JSON でない */
    }
    return 'other'
  } catch {
    return 'none'
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// ---------- 版 ----------

function git(args) {
  const r = spawnSync('git', ['-C', cfg.toolDir, ...args], { encoding: 'utf8', windowsHide: true, timeout: 5000 })
  return r.status === 0 ? r.stdout.trim() : null
}

// 「voice-io a2f4f38・未 commit の変更あり」。ツールのフォルダの中だけを見る
function readVersionLabel() {
  const branch = git(['rev-parse', '--abbrev-ref', 'HEAD'])
  const commit = git(['rev-parse', '--short', 'HEAD'])
  if (!commit) return ''
  const status = git(['status', '--porcelain', '--', '.'])
  return `${branch} ${commit}${status ? '・未 commit の変更あり' : ''}`
}

function decorateTitle(title) {
  return versionLabel ? `${title}（${versionLabel}）` : title
}

// ---------- 窓 ----------

function themeBg() {
  return nativeTheme.shouldUseDarkColors ? '#16191e' : '#ffffff'
}

function iconPath() {
  const p = path.join(__dirname, cfg.icon)
  return fs.existsSync(p) ? p : undefined
}

function createMainWindow() {
  mainWin = new BrowserWindow({
    width: 1400,
    height: 900,
    title: decorateTitle(cfg.productName),
    backgroundColor: themeBg(),
    icon: iconPath(),
    webPreferences: { sandbox: true, contextIsolation: true, preload: path.join(__dirname, 'preload.js') },
  })
  mainWin.on('page-title-updated', (e, title) => {
    e.preventDefault()
    mainWin.setTitle(decorateTitle(title || cfg.productName))
  })
  mainWin.on('closed', () => {
    mainWin = null
    app.quit() // 声のエンジンの窓などが残っていても、主の窓を閉じたら終わる
  })
}

async function showStatusPage() {
  if (!mainWin) return
  if (!mainWin.webContents.getURL().startsWith('file:')) {
    await mainWin.loadFile(path.join(__dirname, 'status.html'), { query: { name: cfg.productName } })
  }
}

async function setStatus(text) {
  await showStatusPage()
  mainWin?.webContents.executeJavaScript(`window.setStatus(${JSON.stringify(text)})`).catch(() => {})
}

async function showError(message, output) {
  logLine(`error: ${message}`)
  await showStatusPage()
  const detail = `${message}\n\nログ: ${logPath}`
  mainWin?.webContents.executeJavaScript(`window.showError(${JSON.stringify(detail)}, ${JSON.stringify(output || '')})`).catch(() => {})
}

function openTool() {
  mainWin?.loadURL(`${origin()}/`)
}

function openVoiceWindow() {
  if (voiceWin) {
    voiceWin.show()
    voiceWin.focus()
    return
  }
  voiceWin = new BrowserWindow({
    width: 900,
    height: 760,
    title: '声のエンジン',
    backgroundColor: themeBg(),
    icon: iconPath(),
    autoHideMenuBar: true,
    webPreferences: { sandbox: true, contextIsolation: true },
  })
  voiceWin.on('closed', () => (voiceWin = null))
  voiceWin.loadURL(`${VOICE_ORIGIN}/`)
}

// ---------- 声のエンジン ----------

async function ensureVoiceEngine() {
  if ((await probeInfo(VOICE_PORT, '/api/info', 'voice-io')) === 'ours') return
  const dir = path.join(cfg.devToolsDir, 'voice-io')
  const pythonw = path.join(dir, '.venv', 'Scripts', 'pythonw.exe')
  if (!fs.existsSync(pythonw)) {
    logLine(`voice-io: not set up (${pythonw} is missing)`)
    return
  }
  const args = ['-m', 'voiceio', '--exit-when-idle', VOICE_IDLE_MINUTES]
  logLine(`voice-io: start ${pythonw} ${args.join(' ')} (cwd ${dir})`)
  try {
    const child = spawn(pythonw, args, { cwd: dir, detached: true, stdio: 'ignore', windowsHide: true })
    child.on('error', (e) => logLine(`voice-io: spawn error: ${e.message}`))
    child.unref() // 外枠を閉じてもエンジンは止めない（つなぐツールが無くなれば自分で終わる）
  } catch (e) {
    logLine(`voice-io: spawn error: ${e.message}`)
  }
}

// ---------- データの場所 ----------

async function chooseDataDir() {
  const current = readSettings().data
  const r = await dialog.showOpenDialog(mainWin || undefined, {
    title: `${cfg.productName} のデータの場所（${cfg.dataArg}）`,
    defaultPath: current && fs.existsSync(current) ? current : os.homedir(),
    properties: ['openDirectory', 'createDirectory'],
  })
  if (r.canceled || !r.filePaths[0]) return null
  const data = r.filePaths[0]
  writeSettings({ ...readSettings(), data })
  logLine(`data: ${data}`)
  return data
}

async function dataDir() {
  const data = readSettings().data
  if (data && fs.existsSync(data)) return data
  return chooseDataDir()
}

// ---------- サーバー ----------

function pythonPath() {
  const venv = path.join(cfg.toolDir, '.venv', 'Scripts', 'python.exe')
  return fs.existsSync(venv) ? venv : 'python'
}

function keepOutput(chunk) {
  const text = chunk.toString('utf8')
  serverOutput = (serverOutput + text).slice(-OUTPUT_KEEP_CHARS)
  try {
    fs.appendFileSync(logPath, text)
  } catch {
    /* ログが書けなくても続ける */
  }
}

function startServer(data) {
  const args = [cfg.server.script, ...cfg.server.args.map((a) => a.replace('${data}', () => data).replace('${port}', () => String(cfg.port)))]
  const python = pythonPath()
  logLine(`start: ${python} ${args.join(' ')} (cwd ${cfg.toolDir})`)
  serverOutput = ''
  const child = spawn(python, args, {
    cwd: cfg.toolDir,
    windowsHide: true,
    env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  child.stdout.on('data', keepOutput)
  child.stderr.on('data', keepOutput)
  child.on('error', (e) => logLine(`server spawn error: ${e.message}`))
  child.on('exit', (code, signal) => {
    logLine(`server exited (code ${code}, signal ${signal})`)
    if (child !== serverChild) return
    serverChild = null
    // 使っている最中にサーバーが終わったら、理由（出力）を窓に出す
    if (!stopping && !quitting && !launching) showError(`サーバーが終わりました（終了コード ${code}）。`, serverOutput)
  })
  serverChild = child
  return child
}

async function waitForServer(child) {
  const deadline = Date.now() + START_TIMEOUT_MS
  let spawnError = null
  child.once('error', (e) => (spawnError = e))
  while (Date.now() < deadline) {
    if (quitting) return false
    if (spawnError) {
      const hint = spawnError.code === 'ENOENT' ? `\nPython が見つかりません。${cfg.toolDir}\\.venv を作るか、PATH に python を入れてください。` : ''
      throw new Error(`サーバーを起動できませんでした: ${spawnError.message}${hint}`)
    }
    if (child.exitCode !== null) throw new Error(`サーバーが起動の途中で終わりました（終了コード ${child.exitCode}）。`)
    if ((await probeInfo(cfg.port, cfg.info, cfg.name)) === 'ours') return true
    await sleep(400)
  }
  throw new Error(`サーバーが ${START_TIMEOUT_MS / 1000} 秒以内に答えませんでした。`)
}

function waitExit(child, ms) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve(true)
  return new Promise((resolve) => {
    const t = setTimeout(() => resolve(false), ms)
    child.once('exit', () => {
      clearTimeout(t)
      resolve(true)
    })
  })
}

// 自分が起動したサーバーだけを止める。shutdown があれば先に頼み（adscope は機器を閉じる）、終わらなければ pid で止める
async function stopServer() {
  const child = serverChild
  if (!child || child.exitCode !== null) return
  stopping = true
  try {
    if (cfg.shutdown) {
      try {
        const res = await request(cfg.port, 'POST', cfg.shutdown, { headers: { Origin: origin() }, timeout: 3000 })
        logLine(`shutdown request: HTTP ${res.status}`)
      } catch (e) {
        logLine(`shutdown request failed: ${e.message}`)
      }
      if (await waitExit(child, SHUTDOWN_WAIT_MS)) return
      logLine('server did not exit; taskkill')
    }
    spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true })
    await waitExit(child, 3000)
  } finally {
    stopping = false
  }
}

// ---------- 起動 ----------

async function launch() {
  if (launching || quitting) return
  launching = true
  try {
    versionLabel = readVersionLabel()
    mainWin?.setTitle(decorateTitle(cfg.productName))
    logLine(`launch: tool ${cfg.toolDir}, port ${cfg.port}, version ${versionLabel || '(unknown)'}`)
    ensureVoiceEngine()
    await setStatus('サーバーを確かめています')
    const state = await probeInfo(cfg.port, cfg.info, cfg.name)
    if (state === 'ours') {
      logLine('server already running; opening it')
    } else if (state === 'other') {
      throw new Error(`ポート ${cfg.port} では別のプログラムが答えています（${cfg.name} ではありません）。そのプログラムを閉じてから再試行してください。`)
    } else {
      if (!fs.existsSync(path.join(cfg.toolDir, cfg.server.script))) {
        throw new Error(`ツールのフォルダが見つかりません: ${path.join(cfg.toolDir, cfg.server.script)}`)
      }
      const data = await dataDir()
      if (!data) {
        await showError('データの場所が選ばれていません。「データの場所を変更」で選んでください。', '')
        return
      }
      await setStatus('サーバーを起動しています')
      const child = startServer(data)
      if (!(await waitForServer(child))) return // 起動中に閉じられた
    }
    if (!quitting) openTool()
  } catch (e) {
    if (!quitting) await showError(e.message, serverOutput)
  } finally {
    launching = false
  }
}

async function relaunch() {
  await stopServer()
  if (quitting) app.quit() // 止めている間に閉じられた（before-quit は待たずに戻っている）
  else await launch()
}

async function changeDataDir() {
  const data = await chooseDataDir()
  if (!data) return
  if (serverChild) {
    await relaunch()
  } else if ((await probeInfo(cfg.port, cfg.info, cfg.name)) === 'ours') {
    // 自分が起動していないサーバー（エージェントや別のターミナルが起動したもの）は止めない
    await dialog.showMessageBox(mainWin, {
      type: 'info',
      title: cfg.productName,
      message: 'データの場所を保存しました',
      detail: `今のサーバーはこのアプリが起動したものではないため、そのまま使います。次にこのアプリがサーバーを起動するときから ${data} を使います。`,
    })
  } else {
    await launch()
  }
}

// ---------- メニュー ----------

function focusedContents() {
  const w = BrowserWindow.getFocusedWindow() || mainWin
  return w ? w.webContents : null
}

async function showVoiceEngine() {
  if ((await probeInfo(VOICE_PORT, '/api/info', 'voice-io')) === 'ours') {
    openVoiceWindow()
    return
  }
  await dialog.showMessageBox(mainWin, {
    type: 'info',
    title: cfg.productName,
    message: '声のエンジンが動いていません',
    detail: `${path.join(cfg.devToolsDir, 'voice-io')} の README の手順で入れると、このアプリが起動します。`,
  })
}

function buildMenu() {
  const reload = () => {
    const c = focusedContents()
    if (c && c === mainWin?.webContents && c.getURL().startsWith('file:')) relaunch()
    else c?.reload()
  }
  return Menu.buildFromTemplate([
    {
      label: 'メニュー',
      submenu: [
        { label: '再読み込み', accelerator: 'CmdOrCtrl+R', click: reload },
        { label: '再読み込み（F5）', accelerator: 'F5', visible: false, click: reload },
        { type: 'separator' },
        { label: 'データの場所を変更…', click: () => changeDataDir() },
        { label: 'データのフォルダを開く', click: () => readSettings().data && shell.openPath(readSettings().data) },
        { label: '声のエンジンの画面', click: () => showVoiceEngine() },
        { type: 'separator' },
        { label: 'ログを開く', click: () => shell.openPath(logPath) },
        { label: '開発者ツール', accelerator: 'F12', click: () => focusedContents()?.toggleDevTools() },
        { type: 'separator' },
        { label: '終了', role: 'quit' },
      ],
    },
    {
      label: '編集',
      submenu: [
        { label: '元に戻す', role: 'undo' },
        { label: 'やり直す', role: 'redo' },
        { type: 'separator' },
        { label: '切り取り', role: 'cut' },
        { label: 'コピー', role: 'copy' },
        { label: '貼り付け', role: 'paste' },
        { label: 'すべて選択', role: 'selectAll' },
      ],
    },
  ])
}

// ---------- アプリ ----------

function allowedOrigin(url) {
  try {
    const o = new URL(url).origin
    return o === origin() || o === VOICE_ORIGIN
  } catch {
    return false
  }
}

function openOutside(url) {
  if (/^(https?|mailto):/i.test(url)) shell.openExternal(url)
}

function fromStatusPage(e) {
  return (e.senderFrame?.url || '').startsWith('file:')
}

try {
  cfg = loadAppConfig()
} catch (e) {
  dialog.showErrorBox('dev-tools desktop shell', e.message)
  app.exit(1)
}

if (cfg) {
  // userData と単一の起動の鍵を、ツールごとに分ける（開発の起動でも fit-lab と adscope を同時に開ける）
  app.setName(cfg.productName)
  app.setPath('userData', path.join(app.getPath('appData'), `dev-tools-${cfg.name}`))

  if (!app.requestSingleInstanceLock()) {
    app.quit()
  } else {
    app.setAppUserModelId(cfg.appId)

    app.on('second-instance', () => {
      if (!mainWin) return
      if (mainWin.isMinimized()) mainWin.restore()
      mainWin.show()
      mainWin.focus()
    })

    app.on('web-contents-created', (_e, contents) => {
      // ツールと声のエンジンのページは子の窓で、それ以外は既定のブラウザで開く
      contents.setWindowOpenHandler(({ url }) => {
        if (allowedOrigin(url)) {
          return {
            action: 'allow',
            overrideBrowserWindowOptions: {
              width: 1000,
              height: 860,
              autoHideMenuBar: true,
              backgroundColor: themeBg(),
              icon: iconPath(),
              webPreferences: { sandbox: true, contextIsolation: true },
            },
          }
        }
        openOutside(url)
        return { action: 'deny' }
      })
      contents.on('will-navigate', (e, url) => {
        if (url.startsWith('file:') || allowedOrigin(url)) return
        e.preventDefault()
        openOutside(url)
      })
    })

    ipcMain.on('shell:retry', (e) => fromStatusPage(e) && relaunch())
    ipcMain.on('shell:choose-data', (e) => fromStatusPage(e) && changeDataDir())
    ipcMain.on('shell:open-log', (e) => fromStatusPage(e) && shell.openPath(logPath))
    ipcMain.on('shell:quit', (e) => fromStatusPage(e) && app.quit())

    app.whenReady().then(() => {
      prepareLog()
      Menu.setApplicationMenu(buildMenu())
      createMainWindow()
      launch()
    })

    app.on('window-all-closed', () => app.quit())

    app.on('before-quit', (e) => {
      quitting = true
      if (!serverChild || serverChild.exitCode !== null) return
      e.preventDefault()
      if (stopping) return
      stopServer().finally(() => {
        serverChild = null
        app.quit()
      })
    })
  }
}
