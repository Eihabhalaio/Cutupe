# Cutupe AI — Node / Electron edition

This is the **Node.js** build of Cutupe AI: the same control panel as the Python
edition (OBS WebSocket v5 + YouTube Data API v3 + Gemini AI Coach + TEN Agent),
re-implemented as an **Electron** desktop app.

Everything the Python app does is mirrored here — the same tabs (Dashboard,
Scenes, YouTube, Chat, Alerts, AI Coach, TEN, Settings), the same config schema
and the same multi-host OBS auto-connect/reconnect.

## Architecture

```
electron/
├── main.js                # Electron main process (window + IPC bridge)
├── preload.js             # contextBridge: window.cutupe.send / onEvent / getConfig
├── src/
│   ├── config.js          # DEFAULTS + load/save JSON config, data paths
│   ├── obs.js             # OBS WebSocket (v5) controller — obs-websocket-js
│   ├── youtube.js         # YouTube Data API v3 (REST + OAuth loopback flow)
│   ├── ai.js              # Gemini streaming coach
│   ├── alerts.js          # Threshold alerts with cooldowns
│   ├── ten.js             # TEN Agent client + Agora RTC token builder
│   └── service.js         # Background service (all network I/O) — mirrors Python service.py
├── renderer/
│   ├── index.html         # Tabs + forms
│   ├── styles.css         # Dark theme
│   └── renderer.js        # UI logic + event pump
└── data/                  # Runtime secrets (git-ignored)
```

Like the Python app, **all network I/O runs in the main process**. The renderer
talks to it over IPC: commands go out via `window.cutupe.send(name, ...args)` and
state updates arrive through `window.cutupe.onEvent(cb)`.

## Requirements

- Node.js 18+ (uses the global `fetch`)
- OBS Studio with the WebSocket server enabled
- A Google account with YouTube + Google Cloud access
- (For AI Coach) a Google Gemini API key

## Install & run

```bash
cd electron
npm install
npm start
```

## Setup

### 1. OBS WebSocket

In OBS: **Tools → WebSocket Server Settings → Enable WebSocket server**. Note the
port (default `4455`) and password, then enter them in the **Settings** tab.
The **Host** field accepts a comma-separated list (e.g. `10.0.0.5,10.0.0.6`) and
Cutupe will connect to the first host that answers, reconnecting automatically.

### 2. YouTube API

1. In the [Google Cloud Console](https://console.cloud.google.com/), enable the
   **YouTube Data API v3**.
2. Create OAuth credentials of type **Desktop app** and download the JSON.
3. Save it as `electron/data/client_secret.json`.
4. In the **YouTube** tab, click **Authenticate** — your browser opens and the
   token is cached at `electron/data/token.json`.

### 3. AI Coach (optional)

Get a key from [Google AI Studio](https://aistudio.google.com/), paste it in the
**AI Coach** tab (or set `GEMINI_API_KEY`), then **Apply settings** → **Start**.

### 4. TEN Agent (optional)

Run a local [TEN Agent](https://github.com/TEN-framework/ten-framework) server
(default `http://localhost:8080`), paste your Agora App ID + Certificate in the
**TEN** tab, then **Apply settings** → **Start agent**. Minting RTC tokens needs
the optional `agora-token` package (`npm install agora-token`).

### 5. Settings tab

The **Settings** tab is the single place to configure everything:

- **OBS WebSocket connection** — host(s), port, password, plus Connect / Disconnect.
  If OBS crashes or freezes, Cutupe force-ends `obs64.exe` and relaunches OBS
  automatically (toggle **Kill + relaunch OBS**; the exe is auto-detected or set
  it with the **obs64.exe path** field).
- **YouTube** — region code, client-secrets path, Authenticate, open data folder.
- **AI Coach** — enable, Gemini API key, model, live interval, chat/auto-report toggles.
- **Alerts** — bitrate / dropped / viewers / congestion thresholds, cooldown, sound.
- **TEN Agent** — server URL, graph, channel, UIDs, Agora App ID + Certificate.
- **App preferences** — auto-connect to OBS on startup, auto-start AI coaching on launch.
- **Configuration** — save all settings, open the config file, open the data folder,
  reload from disk, or reset to defaults.

Config is stored as JSON at `electron/data/config.json`. The same fields are also
editable on their dedicated tabs; **Save all settings** writes the whole config.

## Notes

- `data/` holds secrets and is git-ignored — never commit it.
- The YouTube API does not expose message pinning, so it is not offered here.
