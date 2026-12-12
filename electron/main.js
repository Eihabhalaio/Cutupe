'use strict';

/**
 * Cutupe AI (Node/Electron edition) — main process.
 *
 * Creates the window, owns the background Service (all network I/O) and bridges
 * the renderer <-> service with IPC:
 *   * renderer -> main : 'cmd'   ({ name, args })
 *   * main -> renderer : 'event' (event dict)
 */

const path = require('path');
const fs = require('fs');
const { app, BrowserWindow, ipcMain, shell } = require('electron');

const Service = require('./src/service');
const { CLIENT_SECRET_PATH, CONFIG_PATH, DATA_DIR, DEFAULTS, loadConfig, saveConfig } = require('./src/config');

let win = null;
let service = null;

function createWindow() {
  win = new BrowserWindow({
    width: 1180,
    height: 760,
    minWidth: 1000,
    minHeight: 680,
    backgroundColor: '#1e1e1e',
    title: 'Cutupe AI — YouTube x OBS Control',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.on('closed', () => {
    win = null;
  });
}

app.whenReady().then(() => {
  service = new Service();
  service.on('event', (evt) => {
    if (win && !win.isDestroyed()) win.webContents.send('event', evt);
  });
  service.on('open-url', (url) => shell.openExternal(url));
  service.start();

  ipcMain.on('cmd', (_e, payload) => {
    if (!service || !payload) return;
    service.handle(payload.name, payload.args || []);
  });

  ipcMain.handle('get-config', () => ({
    config: service ? service.cfg : loadConfig(),
    paths: { clientSecret: CLIENT_SECRET_PATH, config: CONFIG_PATH, dataDir: DATA_DIR },
  }));

  ipcMain.handle('open-config', async () => {
    if (!fs.existsSync(CONFIG_PATH)) saveConfig(service ? service.cfg : loadConfig());
    return shell.openPath(CONFIG_PATH);
  });

  ipcMain.handle('open-data-dir', () => shell.openPath(DATA_DIR));

  ipcMain.handle('reload-config', () => {
    const cfg = loadConfig();
    if (service) service.handle('reload_config');
    return cfg;
  });

  ipcMain.handle('reset-config', () => {
    const cfg = JSON.parse(JSON.stringify(DEFAULTS));
    saveConfig(cfg);
    if (service) service.handle('reload_config');
    return cfg;
  });

  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (service) service.stop();
  if (process.platform !== 'darwin') app.quit();
});
