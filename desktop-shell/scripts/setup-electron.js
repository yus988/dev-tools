// Electron の実行ファイルを node_modules/electron/dist に用意する。
// Electron 44 は npm install の時点ではダウンロードしないことがあるので、start・dist の前にここで済ませる。
// ダウンロードのキャッシュは desktop-shell/.cache/electron に置く
'use strict'

const { spawnSync } = require('node:child_process')
const { existsSync } = require('node:fs')
const path = require('node:path')

const root = path.resolve(__dirname, '..')
const ELECTRON_EXE = path.join(root, 'node_modules/electron/dist/electron.exe')

function ensureElectron() {
  if (existsSync(ELECTRON_EXE)) return
  const env = { ...process.env, electron_config_cache: path.join(root, '.cache/electron') }
  const install = path.join(root, 'node_modules/electron/install.js')
  const result = spawnSync(process.execPath, [install], { cwd: root, env, stdio: 'inherit' })
  if (result.status !== 0 || !existsSync(ELECTRON_EXE)) {
    throw new Error(`Electron の実行ファイルを用意できませんでした: ${ELECTRON_EXE}`)
  }
}

module.exports = { ensureElectron, ELECTRON_EXE }

if (require.main === module) ensureElectron()
