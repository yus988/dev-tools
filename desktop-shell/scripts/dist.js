// インストーラを作る: npm run dist -- --app <名前>
// apps/<名前>.json に、この repo の場所（toolDir の絶対パス・dev-tools の場所）を足して app-config.json に書き、
// electron-builder（NSIS、ユーザーごと、oneClick）で dist/<名前>/ にインストーラを出す。
// アイコン（icons/<名前>.png・.ico）が無ければ先に作る（uv と pillow を一時の環境で使う）。
'use strict'

const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { ensureElectron } = require('./setup-electron')

const root = path.resolve(__dirname, '..')
const devToolsDir = path.resolve(root, '..')

function argValue(name) {
  const i = process.argv.indexOf(name)
  return i >= 0 ? process.argv[i + 1] : undefined
}

function fail(message) {
  console.error(message)
  process.exit(1)
}

const name = argValue('--app')
const appFile = name && path.join(root, 'apps', `${name}.json`)
if (!appFile || !fs.existsSync(appFile)) {
  const names = fs.readdirSync(path.join(root, 'apps')).map((f) => path.basename(f, '.json'))
  fail(`使い方: npm run dist -- --app <${names.join(' | ')}>`)
}
const spec = JSON.parse(fs.readFileSync(appFile, 'utf8'))
const toolDir = path.resolve(devToolsDir, spec.toolDir)
if (!fs.existsSync(path.join(toolDir, spec.server.script))) fail(`ツールのサーバーが見つかりません: ${toolDir}`)

const iconPng = path.join(root, spec.icon)
const iconIco = iconPng.replace(/\.png$/i, '.ico')
if (!fs.existsSync(iconPng) || !fs.existsSync(iconIco)) {
  const r = spawnSync('uv', ['run', '--no-project', '--with', 'pillow', 'python', 'scripts/make_icons.py'], {
    cwd: root,
    stdio: 'inherit',
    shell: process.platform === 'win32',
  })
  if (r.status !== 0) fail('アイコンを作れませんでした（uv と pillow を使います）')
}

ensureElectron()
process.env.ELECTRON_CACHE = path.join(root, '.cache/electron')
process.env.ELECTRON_BUILDER_CACHE = path.join(root, '.cache/electron-builder')

// main.js がインストール版で resources/app-config.json として読む
const appConfig = { ...spec, toolDir, devToolsDir }
fs.writeFileSync(path.join(root, 'app-config.json'), JSON.stringify(appConfig, null, 1) + '\n')
console.log(`${spec.productName}: tool ${toolDir}`)

const output = path.join(root, 'dist', name)
fs.rmSync(output, { recursive: true, force: true })
const pkg = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'))
const config = {
  appId: spec.appId,
  productName: spec.productName,
  executableName: spec.name,
  // userData・単一の起動の鍵をアプリごとに分ける
  extraMetadata: { name: `dev-tools-${spec.name}`, productName: spec.productName },
  directories: { output, buildResources: 'icons' },
  // npm の Electron（node_modules/electron/dist）をそのまま使い、再ダウンロードしない
  electronDist: 'node_modules/electron/dist',
  npmRebuild: false,
  files: ['main.js', 'preload.js', 'status.html', 'package.json', spec.icon],
  asar: true,
  extraResources: [{ from: 'app-config.json', to: 'app-config.json' }],
  artifactName: `${spec.name}-setup-${pkg.version}.\${ext}`,
  win: { icon: path.relative(root, iconIco), target: [{ target: 'nsis', arch: ['x64'] }] },
  // 個人用なのでユーザーごとのワンクリック導入にする（管理者権限と導入先の選択画面を出さない）
  nsis: {
    oneClick: true,
    perMachine: false,
    createDesktopShortcut: false,
    createStartMenuShortcut: true,
    runAfterFinish: false,
    shortcutName: spec.productName,
    installerIcon: path.relative(root, iconIco),
    uninstallerIcon: path.relative(root, iconIco),
  },
}

const builder = require('electron-builder')
builder
  .build({ projectDir: root, targets: builder.Platform.WINDOWS.createTarget('nsis', builder.Arch.x64), config, publish: 'never' })
  .then((files) => {
    for (const f of files) if (/\.exe$/i.test(f)) console.log(`インストーラ: ${f}`)
  })
  .catch((e) => fail(`electron-builder が失敗しました: ${e.stack || e}`))
