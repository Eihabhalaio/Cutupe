'use strict';

/** Secure bridge between the renderer and the Electron main process. */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('cutupe', {
  /** Send a command to the background service, e.g. send('start_stream'). */
  send: (name, ...args) => ipcRenderer.send('cmd', { name, args }),

  /** Subscribe to background-service events. */
  onEvent: (cb) => ipcRenderer.on('event', (_e, data) => cb(data)),

  /** Read the current config + data paths (for form prefill). */
  getConfig: () => ipcRenderer.invoke('get-config'),

  /** Configuration menu actions. */
  openConfig: () => ipcRenderer.invoke('open-config'),
  openDataDir: () => ipcRenderer.invoke('open-data-dir'),
  reloadConfig: () => ipcRenderer.invoke('reload-config'),
  resetConfig: () => ipcRenderer.invoke('reset-config'),
});
