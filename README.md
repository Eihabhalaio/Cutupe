# Cutupe

A desktop control panel for managing a YouTube live stream from OBS.

Cutupe connects to **OBS** over WebSocket and to **YouTube** through the Data API v3,
so you can run a broadcast from one window: switch scenes, watch stream health,
edit your video metadata, and moderate live chat.

---

## Features

| Tab | What it does |
| --- | --- |
| **Dashboard** | Start / stop streaming and recording; live bitrate, dropped frames, FPS, CPU, memory, network congestion, uptime and viewer count. |
| **Scenes** | Switch the program scene and mute / unmute audio sources. |
| **YouTube** | Authenticate, auto-detect your active live broadcast, and edit the title, description, tags and category. |
| **Chat** | Live chat feed with per-message **Delete**, **Timeout (5 min)** and **Ban**, plus send messages as the channel. |
| **Alerts** | Threshold alerts for low bitrate, dropped frames, congestion and low viewers — with a cooldown and optional sound. |
| **Settings** | OBS connection details and YouTube region, saved to `data/config.json`. |

All network I/O runs on a single background thread, so the interface never blocks.

---

## Requirements

- **Python 3.9+** (3.11 or newer recommended)
- **OBS Studio 28+** with the built-in WebSocket server enabled
- A **Google Cloud project** with the *YouTube Data API v3* enabled and an OAuth **Desktop app** client

---

## Setup

### 1. Install dependencies

```powershell
git clone https://github.com/Eihabhalaio/Cutupe.git
cd Cutupe
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

### 2. Enable OBS WebSocket

In OBS open **Tools -> WebSocket Server Settings**, tick *Enable WebSocket server* and set a password.
The default port is `4455`. Enter the host, port and password in the app's **Settings** tab.

### 3. Create YouTube credentials

1. In the [Google Cloud Console](https://console.cloud.google.com/) create a project and enable **YouTube Data API v3**.
2. Configure the OAuth consent screen (External, add yourself as a test user).
3. Create an **OAuth client ID** of type **Desktop app** and download the JSON.
4. Save it as `data/client_secret.json` inside the project folder.

---

## Run

```powershell
.venv\Scripts\python main.py
```

Then:

1. Open the **Settings** tab and click **Connect OBS**.
2. Open the **YouTube** tab and click **Authenticate** (a browser window opens once).
3. Click **Find live video** to attach to your current broadcast, or paste a video ID / URL and click **Load**.

---

## Project structure

```
cutupe/
├── main.py            # entry point
├── app.py             # CustomTkinter GUI (6 tabs)
├── service.py         # background thread: polling + command dispatch
├── obs_client.py      # OBS WebSocket v5 wrapper
├── youtube_client.py  # YouTube Data API wrapper
├── alerts.py          # threshold alert engine
├── config.py          # config load/save and paths
├── requirements.txt
└── data/              # runtime data (created automatically)
    ├── config.json         # settings
    ├── client_secret.json  # your OAuth client (you provide this)
    └── token.json          # cached OAuth token
```

---

## Notes

- **Pinning a chat message is not supported** by the YouTube Data API, so Cutupe exposes delete, timeout and ban only.
- `data/` holds your OAuth client secret and token — keep it private and out of version control.
- Feature lengths and alert thresholds are configurable in the app; settings persist in `data/config.json`.
