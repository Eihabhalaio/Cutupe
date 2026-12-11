# Cutupe

![Cutupe AI](docs/logo.png)

**We break the code of the impossible.**

Cutupe AI is a desktop control panel for running a YouTube live stream from OBS —
with an AI assistant that watches the broadcast and coaches it in real time.

It connects to **OBS WebSocket v5** for encoder/scene control and to the
**YouTube Data API v3** for metadata and live chat, all from a single
CustomTkinter window.

## Features

- **Dashboard** — one-click start/stop for streaming and recording, plus live
  metrics: bitrate, dropped frames, FPS, CPU, memory, network congestion,
  uptime and concurrent viewers.
- **Scenes** — switch OBS scenes and mute/unmute audio inputs.
- **YouTube** — authenticate, auto-find the active live broadcast, and edit the
  title, description, tags and category.
- **Chat** — read the live chat, send messages as the channel, and delete /
  timeout / ban users.
- **Alerts** — threshold-based warnings for low bitrate, dropped frames,
  congestion and viewer counts, with per-alert cooldowns and an optional sound.
- **AI Coach** — a Google Gemini assistant that reads OBS health, audience stats
  and recent chat, then:
  - gives **live guidance** on how the stream is going,
  - posts short **comments** into the live chat (optional),
  - writes a detailed **end-of-stream report** automatically when the stream stops.
- **TEN** — integrates a locally running **TEN Agent** (TEN Framework) so a
  real-time AI voice agent can join your stream over Agora RTC:
  - starts/stops the agent on a channel via the TEN server (`POST /start|/stop|/ping`),
  - mints **Agora RTC access tokens** (App ID + App Certificate) for channel security,
  - pings the agent to keep it alive.

## Requirements

- Python 3.9+
- OBS Studio with the WebSocket server enabled
- A Google account with YouTube + Google Cloud access
- (For AI Coach) a Google Gemini API key

Install dependencies:

```bash
pip install -r requirements.txt
```

## Setup

### 1. OBS WebSocket

In OBS: **Tools → WebSocket Server Settings → Enable WebSocket server**.
Note the port (default `4455`) and password, then enter them in the app's
**Settings** tab.

### 2. YouTube API

1. In the [Google Cloud Console](https://console.cloud.google.com/), create a
   project and enable the **YouTube Data API v3**.
2. Create OAuth credentials of type **Desktop app** and download the JSON.
3. Save it as `data/client_secret.json` next to this file.
4. In the app's **YouTube** tab, click **Authenticate** and complete the browser
   flow. The token is cached at `data/token.json`.

### 3. AI Coach (optional)

- Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/).
- Open the **AI Coach** tab and paste the key (or set the `GEMINI_API_KEY`
  environment variable), then **Apply settings**.
- Use **Start** for live coaching, **Stop** to stop, and **Report** to generate
  an end-of-stream report on demand.

### 4. TEN Agent (optional)

Runs a real-time AI voice agent (media) secured with Agora tokens.

1. Clone and run the [TEN Agent](https://github.com/TEN-framework/ten-framework)
   server locally (its web server listens on `http://localhost:8080`).
2. In the [Agora Console](https://console.agora.io/), create a project and copy
   the **App ID** and **App Certificate**.
3. In the app's **TEN** tab, enter the server URL, a **graph name** (from the
   project's `property.json`), an **RTC channel**, your Agora App ID/Certificate,
   then **Apply settings**.
4. Click **Start agent** — Cutupe mints an Agora RTC token and asks TEN to launch
   the agent on the channel.

## Run

```bash
python main.py
```

## Project structure

```
cutupe/
├── main.py            # Entry point
├── app.py             # CustomTkinter GUI (tabs, event pump)
├── service.py         # Background thread owning all network I/O
├── obs_client.py      # OBS WebSocket wrapper
├── youtube_client.py  # YouTube Data API wrapper (metadata + chat)
├── ai_coach.py        # Gemini streaming coach
├── ten_client.py      # TEN Agent client + Agora RTC token builder
├── alerts.py          # Threshold alerts with cooldowns
├── config.py          # Config load/save + data paths
├── requirements.txt
└── data/              # Runtime secrets (git-ignored)
    ├── config.json
    ├── client_secret.json
    └── token.json
```

## Node / Electron edition

A **Node.js (Electron)** port of Cutupe AI lives in [`electron/`](electron/).
It mirrors this Python app feature-for-feature — the same tabs, config schema and
multi-host OBS auto-connect — packaged as an Electron desktop app.

```bash
cd electron
npm install
npm start
```

See [electron/README.md](electron/README.md) for full setup.

## Notes

- All network calls run on a single background thread; the GUI stays responsive
  through two queues (commands in, events out).
- `data/` holds secrets and is git-ignored — never commit it.
- The YouTube API does not expose message pinning, so it is not offered here.
