'use strict';

/** OBS WebSocket (v5) controller built on obs-websocket-js. */

const { EventEmitter } = require('events');

const { OBSWebSocket } = require('obs-websocket-js');

class ObsError extends Error {}

function num(value, fallback = 0) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

class ObsController extends EventEmitter {
  constructor() {
    super();
    this.client = null;
    this._closing = false;
    this._lastBytes = null;
    this._lastBytesTs = null;
    this.bitrateKbps = 0.0;
  }

  get connected() {
    return this.client !== null;
  }

  async connect(host, port, password) {
    const client = new OBSWebSocket();
    await client.connect(`ws://${host}:${port}`, password || undefined);
    this.client = client;
    // Drop our reference if the socket closes (OBS quit/crashed) so the poller
    // can reconnect; notify listeners unless this was an intentional disconnect.
    client.on('ConnectionClosed', () => {
      if (this.client !== client) return;
      this.client = null;
      if (!this._closing) this.emit('closed');
    });
    const version = await client.call('GetVersion');
    return {
      obs_version: version.obsVersion || '?',
      ws_version: version.obsWebSocketVersion || '?',
    };
  }

  async disconnect() {
    this._closing = true;
    try {
      if (this.client) await this.client.disconnect();
    } catch (_e) {
      /* ignore */
    }
    this.client = null;
    this._closing = false;
    this._lastBytes = null;
    this._lastBytesTs = null;
  }

  _c() {
    if (this.client === null) throw new ObsError('Not connected to OBS');
    return this.client;
  }

  // --- scenes ---------------------------------------------------------------
  async getScenes() {
    const resp = await this._c().call('GetSceneList');
    const scenes = (resp.scenes || []).map((s) => (s && s.sceneName) || String(s));
    return { current: resp.currentProgramSceneName || '', scenes };
  }

  async setScene(name) {
    await this._c().call('SetCurrentProgramScene', { sceneName: name });
  }

  // --- outputs --------------------------------------------------------------
  startStream() {
    return this._c().call('StartStream');
  }

  stopStream() {
    return this._c().call('StopStream');
  }

  startRecord() {
    return this._c().call('StartRecord');
  }

  stopRecord() {
    return this._c().call('StopRecord');
  }

  // --- audio inputs ---------------------------------------------------------
  async getInputs() {
    const resp = await this._c().call('GetInputList');
    const inputs = [];
    for (const item of resp.inputs || []) {
      const name = item.inputName || '';
      const entry = { name, kind: item.inputKind || '' };
      try {
        const mute = await this._c().call('GetInputMute', { inputName: name });
        const vol = await this._c().call('GetInputVolume', { inputName: name });
        entry.muted = Boolean(mute.inputMuted);
        entry.volume_db = num(vol.inputVolumeDb, 0.0);
      } catch (_e) {
        entry.muted = null;
        entry.volume_db = null;
      }
      inputs.push(entry);
    }
    return inputs;
  }

  setMute(name, muted) {
    return this._c().call('SetInputMute', { inputName: name, inputMuted: Boolean(muted) });
  }

  // --- status / stats -------------------------------------------------------
  async status() {
    const client = this._c();
    const stream = await client.call('GetStreamStatus');
    const record = await client.call('GetRecordStatus');
    const stats = await client.call('GetStats');

    const now = Date.now() / 1000;
    const totalBytes = num(stream.outputBytes, 0);
    const streaming = Boolean(stream.outputActive);
    if (streaming && this._lastBytes !== null && this._lastBytesTs !== null) {
      const dt = now - this._lastBytesTs;
      if (dt > 0 && totalBytes >= this._lastBytes) {
        this.bitrateKbps = ((totalBytes - this._lastBytes) * 8.0) / 1000.0 / dt;
      }
    }
    if (!streaming) this.bitrateKbps = 0.0;
    this._lastBytes = totalBytes;
    this._lastBytesTs = now;

    const outTotal = num(stats.outputTotalFrames, 0);
    const outSkipped = num(stats.outputSkippedFrames, 0);
    const droppedPct = outTotal ? (outSkipped / outTotal) * 100.0 : 0.0;

    return {
      streaming,
      recording: Boolean(record.outputActive),
      reconnecting: Boolean(stream.outputReconnecting),
      congestion: num(stream.outputCongestion, 0.0),
      duration_sec: num(stream.outputDuration, 0),
      bitrate_kbps: this.bitrateKbps,
      dropped_pct: droppedPct,
      fps: num(stats.activeFps, 0.0),
      cpu: num(stats.cpuUsage, 0.0),
      memory_mb: num(stats.memoryUsage, 0.0),
    };
  }
}

module.exports = { ObsController, ObsError };
