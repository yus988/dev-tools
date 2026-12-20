// 起動の画面（status.html）のボタンを main.js へつなぐ。ツールのページ（http）には何も出さない。
'use strict'

const { contextBridge, ipcRenderer } = require('electron')

if (location.protocol === 'file:') {
  contextBridge.exposeInMainWorld('desktopShell', {
    retry: () => ipcRenderer.send('shell:retry'),
    chooseData: () => ipcRenderer.send('shell:choose-data'),
    openLog: () => ipcRenderer.send('shell:open-log'),
    quit: () => ipcRenderer.send('shell:quit'),
  })
}
