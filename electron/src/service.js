'use strict';

/**
 * Background service: owns all network I/O for Cutupe AI.
 *
 * Mirrors the Python edition's threaded Service. Commands come in through
 * `handle(name, args)` and state updates go out as `'event'` emissions; a
 * single async loop polls OBS / YouTube / AI / TEN just like the Python thread.
 */

const { EventEmitter } = require('events');
const { execFile, spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

const { AICoach } = require('./ai');
const { AlertEngine } = require('./alerts');
const { CLIENT_SECRET_PATH, TOKEN_PATH, loadConfig, saveConfig } = require('./config');
const { ObsController, ObsError } = require('./obs');
const { TenAgentClient, TenError, buildRtcToken } = require('./ten');
const { YouTubeClient, authorize } = require('./youtube');

const OBS_POLL_SEC = 1.0;
const SCENE_POLL_SEC = 3.0;
const VIDEO_POLL_SEC = 10.0;
const CHAT_FALLBACK_MS = 4000;
const TEN_PING_SEC = 30.0;
const OBS_STATUS_TIMEOUT_MS = 5000;
const OBS_RESTART_COOLDOWN_MS = 30000;
const OBS_RESTART_WAIT_MS = 2500;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const CHAT_TYPES = ['textMessageEvent', 'superChatEvent', 'superStickerEvent'];

class Service extends EventEmitter {
  constructor() {
    super();
    this.cfg = loadConfig();
    this.obs = new ObsController();
    this.obs.on('closed', () => this._onObsClosed());
    this._obsWanted = false;
    this._restartingObs = false;
    this._lastObsRestart = 0;
    this.yt = null;
    this.alerts = new AlertEngine(this.cfg.alerts);

    this.ai = null;
    this._aiKey = null;
    this._aiModel = null;
    this.aiEnabled = false;
    this._lastAi = 0;
    this.chatLog = [];
    this._prevStreaming = false;

    this.ten = null;
    this.tenActive = null;
    this._lastTenPing = 0;

    this.videoId = this.cfg.youtube.video_id || null;
    this.chatId = null;
    this.chatToken = null;
    this.chatNextPoll = 0;

    this._stop = false;
    this._cmds = [];
    this._lastObsPoll = 0;
    this._lastScenePoll = 0;
    this._lastVideoPoll = 0;
    this._lastStatus = null;
    this._lastVideo = null;
  }

  // --- plumbing -------------------------------------------------------------
  emitEvent(event) {
    this.emit('event', event);
  }

  log(msg, level = 'info') {
    this.emitEvent({ t: 'log', msg, level });
  }

  /** Queue a command from the GUI. */
  handle(name, args = []) {
    this._cmds.push({ name, args });
  }

  async start() {
    const appCfg = this.cfg.app || {};
    if (appCfg.auto_connect !== false) {
      try {
        await this._autoConnect();
      } catch (_e) {
        /* reported inside */
      }
    }
    if (appCfg.auto_start_ai && this._aiReady()) {
      this.aiEnabled = true;
      this._lastAi = 0;
      this.emitEvent({ t: 'ai_status', running: true });
      this.log('AI live coaching started');
    }
    this._loop();
  }

  stop() {
    this._stop = true;
  }

  _loop() {
    if (this._stop) return;
    this._tick()
      .catch((exc) => this.log(String((exc && exc.stack) || exc), 'error'))
      .finally(() => {
        if (!this._stop) setTimeout(() => this._loop(), 100);
      });
  }

  async _tick() {
    await this._processCommands();
    const now = Date.now() / 1000;

    if (now - this._lastObsPoll >= OBS_POLL_SEC) {
      this._lastObsPoll = now;
      await this._pollObsStatus();
      if (now - this._lastScenePoll >= SCENE_POLL_SEC) {
        this._lastScenePoll = now;
        await this._pollObsSources();
      }
    }
    if (this.chatId && now >= this.chatNextPoll) {
      await this._pollChat();
    }
    if (now - this._lastVideoPoll >= VIDEO_POLL_SEC) {
      this._lastVideoPoll = now;
      await this._pollVideo();
    }
    if (this.aiEnabled) {
      const interval = Math.max(30, parseInt((this.cfg.ai || {}).live_interval_sec, 10) || 180);
      if (now - this._lastAi >= interval) {
        this._lastAi = now;
        await this._runAi(true);
      }
    }
    if (this.tenActive && now - this._lastTenPing >= TEN_PING_SEC) {
      this._lastTenPing = now;
      try {
        await this._tenClient().ping(this.tenActive);
      } catch (exc) {
        this.log(`TEN ping failed: ${exc.message}`, 'error');
      }
    }
  }

  // --- command dispatch -----------------------------------------------------
  async _processCommands() {
    while (this._cmds.length) {
      const { name, args } = this._cmds.shift();
      try {
        await this._handle(name, args);
      } catch (exc) {
        this.emitEvent({ t: 'task', key: name, ok: false, error: String(exc && exc.message || exc) });
        this.log(`${name} failed: ${exc && exc.message || exc}`, 'error');
      }
    }
  }

  async _handle(name, args) {
    switch (name) {
      case 'connect_obs': return this._cmdConnectObs(args[0], args[1], args[2]);
      case 'refresh_state': return this._emitState();
      case 'disconnect_obs':
        this._obsWanted = false;
        await this.obs.disconnect();
        return this.emitEvent({ t: 'obs_conn', connected: false });
      case 'set_scene': return this.obs.setScene(args[0]);
      case 'start_stream': return this.obs.startStream();
      case 'stop_stream': return this.obs.stopStream();
      case 'start_record': return this.obs.startRecord();
      case 'stop_record': return this.obs.stopRecord();
      case 'set_mute': return this.obs.setMute(args[0], args[1]);
      case 'auth_youtube': return this._cmdAuthYoutube();
      case 'find_live': return this._cmdFindLive();
      case 'set_video':
        this.videoId = args[0] || null;
        this._resetChat();
        return this._pollVideo(true);
      case 'refresh_video': return this._pollVideo(true);
      case 'load_categories': return this._cmdLoadCategories();
      case 'update_video': return this._cmdUpdateVideo(args[0]);
      case 'send_chat': return this._cmdSendChat(args[0]);
      case 'delete_chat': return this._cmdDeleteChat(args[0]);
      case 'ban_user': return this._cmdBanUser(args[0], args[1]);
      case 'unban_user': return this._cmdUnbanUser(args[0]);
      case 'update_alert_settings':
        return this.alerts.updateSettings(args[0]);
      case 'ai_apply_settings': return this._cmdAiApply(args[0]);
      case 'ai_start': return this._cmdAiStart();
      case 'ai_stop':
        this.aiEnabled = false;
        this.emitEvent({ t: 'ai_status', running: false });
        return this.log('AI assistant stopped');
      case 'ai_report': return this._runAi(false);
      case 'ten_apply_settings': return this._cmdTenApply(args[0]);
      case 'ten_start': return this._cmdTenStart();
      case 'ten_stop': return this._cmdTenStop();
      case 'ten_ping': return this._cmdTenPing();
      case 'save_config':
        this.cfg = args[0];
        saveConfig(this.cfg);
        this.alerts.updateSettings(this.cfg.alerts);
        return this.emitEvent({ t: 'task', key: 'save_config', ok: true, message: 'Saved' });
      case 'reload_config':
        this.cfg = loadConfig();
        this.alerts.updateSettings(this.cfg.alerts);
        this.ai = null;
        this._aiKey = null;
        this._aiModel = null;
        this.ten = null;
        return this.emitEvent({ t: 'task', key: 'reload_config', ok: true, message: 'Reloaded from disk' });
      case 'shutdown': return this.stop();
      default: return undefined;
    }
  }

  // --- OBS ------------------------------------------------------------------
  _obsHosts() {
    const raw = String((this.cfg.obs || {}).host || '');
    const hosts = raw.split(',').map((h) => h.trim()).filter(Boolean);
    return hosts.length ? hosts : ['localhost'];
  }

  async _connectAnyObs() {
    const obsCfg = this.cfg.obs;
    let lastExc = null;
    for (const host of this._obsHosts()) {
      try {
        return await this.obs.connect(host, obsCfg.port, obsCfg.password);
      } catch (exc) {
        lastExc = exc;
      }
    }
    throw lastExc || new ObsError('No OBS host configured');
  }

  async _autoConnect() {
    try {
      const info = await this._connectAnyObs();
      this._obsWanted = true;
      this.emitEvent({ t: 'obs_conn', connected: true, info });
      this.log(`Connected to OBS ${info.obs_version}`);
      await this._pollObsSources(true);
    } catch (exc) {
      this.emitEvent({ t: 'obs_conn', connected: false });
      this.log(`OBS auto-connect failed: ${exc.message}`, 'error');
    }
  }

  /** Fired when the OBS socket drops unexpectedly (e.g. OBS crashed). */
  _onObsClosed() {
    this._lastStatus = null;
    this.emitEvent({ t: 'obs_conn', connected: false });
    this.log('OBS connection lost — attempting to reconnect', 'error');
    this._restartObs();
  }

  /** Locate obs64.exe: the configured path, else auto-detect common installs. */
  _obsExePath() {
    const configured = ((this.cfg.obs || {}).exe_path || '').trim();
    if (configured && fs.existsSync(configured)) return configured;
    const roots = [process.env.ProgramFiles, process.env['ProgramFiles(x86)']].filter(Boolean);
    const candidates = [
      'C:\\Program Files\\obs-studio\\bin\\64bit\\obs64.exe',
      'C:\\Program Files (x86)\\obs-studio\\bin\\64bit\\obs64.exe',
      ...roots.map((root) => path.join(root, 'obs-studio', 'bin', '64bit', 'obs64.exe')),
      'C:\\obs-studio\\bin\\64bit\\obs64.exe',
    ];
    return candidates.find((candidate) => fs.existsSync(candidate)) || null;
  }

  /** Kill a hung OBS process (if any) and relaunch OBS so the stream recovers. */
  async _restartObs() {
    const obsCfg = this.cfg.obs || {};
    if (obsCfg.auto_restart === false) return;
    if (this._restartingObs) return;
    const now = Date.now();
    if (now - this._lastObsRestart < OBS_RESTART_COOLDOWN_MS) return;
    this._lastObsRestart = now;
    this._restartingObs = true;
    try {
      const exe = this._obsExePath();
      if (!exe) {
        this.log('OBS auto-restart skipped: obs64.exe not found (set the path in Settings)', 'error');
        return;
      }
      this.log('Ending OBS process…');
      await this._killObs();
      await sleep(OBS_RESTART_WAIT_MS);
      this.log(`Relaunching OBS (${exe})…`);
      spawn(exe, [], { cwd: path.dirname(exe), detached: true, stdio: 'ignore' }).unref();
    } catch (exc) {
      this.log(`OBS restart failed: ${exc.message}`, 'error');
    } finally {
      this._restartingObs = false;
    }
  }

  _killObs() {
    return new Promise((resolve) => {
      execFile('taskkill', ['/F', '/IM', 'obs64.exe', '/T'], () => resolve());
    });
  }

  /** Re-emit the current state (used when a renderer subscribes after startup). */
  async _emitState() {
    this.emitEvent({ t: 'obs_conn', connected: this.obs.connected });
    if (this.obs.connected) {
      await this._pollObsStatus();
      await this._pollObsSources();
    }
    if (this.videoId) await this._pollVideo(true);
  }

  async _cmdConnectObs(host, port, password) {
    await this.obs.disconnect();
    const hosts = String(host || '').split(',').map((h) => h.trim()).filter(Boolean);
    const candidates = hosts.length ? hosts : ['localhost'];
    let lastExc = null;
    for (const candidate of candidates) {
      let info;
      try {
        info = await this.obs.connect(candidate, parseInt(port, 10), password);
      } catch (exc) {
        lastExc = exc;
        continue;
      }
      this.cfg.obs = { host, port: parseInt(port, 10), password };
      saveConfig(this.cfg);
      this._obsWanted = true;
      this.emitEvent({ t: 'obs_conn', connected: true, info });
      this.log(`Connected to OBS ${info.obs_version}`);
      await this._pollObsSources(true);
      return;
    }
    this.emitEvent({ t: 'obs_conn', connected: false });
    throw lastExc || new ObsError('No OBS host configured');
  }

  async _pollObsStatus() {
    // Not connected: try to reconnect while OBS is expected to be available.
    if (!this.obs.connected) {
      if (!this._obsWanted) return;
      try {
        const info = await this._connectAnyObs();
        this.emitEvent({ t: 'obs_conn', connected: true, info });
        this.log(`Reconnected to OBS ${info.obs_version}`);
        await this._pollObsSources();
      } catch (_e) {
        /* still down — retry on the next poll */
      }
      return;
    }
    let status;
    try {
      status = await Promise.race([
        this.obs.status(),
        new Promise((_resolve, reject) => {
          setTimeout(() => reject(new Error('timed out')), OBS_STATUS_TIMEOUT_MS).unref();
        }),
      ]);
    } catch (exc) {
      await this.obs.disconnect();
      this._lastStatus = null;
      this.emitEvent({ t: 'obs_conn', connected: false });
      this.log(`OBS connection lost: ${exc.message}`, 'error');
      this._restartObs();
      return;
    }
    this._lastStatus = status;
    this.emitEvent({ t: 'obs_status', data: status });
    for (const alert of this.alerts.evaluate(status, this._lastVideo)) {
      this.emitEvent({ t: 'alert', data: alert });
    }

    const streamingNow = Boolean(status.streaming);
    if (this._prevStreaming && !streamingNow) {
      this.aiEnabled = false;
      this.emitEvent({ t: 'ai_status', running: false });
      if (this._aiReady() && (this.cfg.ai || {}).auto_report) {
        this.log('Stream ended — generating AI report…');
        await this._runAi(false);
      }
    }
    this._prevStreaming = streamingNow;
  }

  async _pollObsSources() {
    if (!this.obs.connected) return;
    try {
      this.emitEvent({ t: 'scenes', data: await this.obs.getScenes() });
      this.emitEvent({ t: 'inputs', data: await this.obs.getInputs() });
    } catch (exc) {
      this.log(`Failed to read OBS scenes/sources: ${exc.message}`, 'error');
    }
  }

  // --- YouTube --------------------------------------------------------------
  async _ensureYt() {
    if (this.yt === null) {
      const creds = await authorize(
        CLIENT_SECRET_PATH,
        TOKEN_PATH,
        (msg) => this.log(msg),
        (url) => this.emit('open-url', url)
      );
      this.yt = new YouTubeClient(creds);
    }
    return this.yt;
  }

  async _cmdAuthYoutube() {
    this.yt = null;
    const yt = await this._ensureYt();
    const channel = await yt.getMyChannel();
    if (channel) {
      this.cfg.youtube.channel_id = channel.id;
      saveConfig(this.cfg);
      this.emitEvent({ t: 'channel', data: channel });
      this.log(`YouTube authorized: ${channel.title}`);
    }
    await this._cmdLoadCategories(yt);
  }

  async _cmdLoadCategories(yt) {
    const client = yt || (await this._ensureYt());
    const region = this.cfg.youtube.region_code || 'US';
    this.emitEvent({ t: 'categories', data: await client.listCategories(region) });
  }

  async _cmdFindLive() {
    const yt = await this._ensureYt();
    const found = await yt.findLiveVideo(this.cfg.youtube.channel_id);
    if (!found) {
      this.log('No active live broadcast found on this channel.', 'error');
      return;
    }
    this.videoId = found.video_id;
    this.cfg.youtube.video_id = this.videoId;
    saveConfig(this.cfg);
    this._resetChat();
    this.log(`Live video: ${found.title} (${this.videoId})`);
    await this._pollVideo(true);
  }

  _resetChat() {
    this.chatId = null;
    this.chatToken = null;
    this.chatNextPoll = 0;
  }

  async _pollVideo(force = false) {
    if (!this.videoId || this.yt === null) return;
    let video;
    try {
      video = await this.yt.getVideo(this.videoId);
    } catch (exc) {
      if (force) this.log(`Video lookup failed: ${exc.message}`, 'error');
      return;
    }
    this._lastVideo = video;
    if (video.chat_id) this.chatId = video.chat_id;
    this.emitEvent({ t: 'video', data: video });
    for (const alert of this.alerts.evaluate(this._lastStatus, video)) {
      this.emitEvent({ t: 'alert', data: alert });
    }
  }

  async _cmdUpdateVideo(fields) {
    const yt = await this._ensureYt();
    const tags = ((fields && fields.tags) || []).map((t) => String(t).trim()).filter(Boolean);
    await yt.updateVideo(
      this.videoId,
      (fields && fields.title) || '',
      (fields && fields.description) || '',
      tags,
      (fields && fields.category_id) || ''
    );
    this.emitEvent({ t: 'task', key: 'update_video', ok: true, message: 'Video updated' });
    this.log('YouTube metadata updated');
    await this._pollVideo(true);
  }

  // --- live chat ------------------------------------------------------------
  async _pollChat() {
    if (!this.chatId || this.yt === null) return;
    let resp;
    try {
      resp = await this.yt.listChat(this.chatId, this.chatToken);
    } catch (exc) {
      this.log(`Chat polling failed: ${exc.message}`, 'error');
      this.chatNextPoll = Date.now() / 1000 + CHAT_FALLBACK_MS / 1000.0;
      return;
    }
    this.chatToken = resp.nextPageToken || null;
    const interval = resp.pollingIntervalMillis || CHAT_FALLBACK_MS;
    this.chatNextPoll = Date.now() / 1000 + Math.max(interval, 1000) / 1000.0;
    const items = (resp.items || []).map((it) => Service._parseChatItem(it)).filter(Boolean);
    if (items.length) {
      for (const it of items) this.chatLog.push(`${it.author}: ${it.message}`);
      if (this.chatLog.length > 60) this.chatLog.splice(0, this.chatLog.length - 60);
      this.emitEvent({ t: 'chat', data: items });
    }
  }

  static _parseChatItem(item) {
    const snippet = item.snippet || {};
    const author = item.authorDetails || {};
    const msgType = snippet.type;
    if (!CHAT_TYPES.includes(msgType)) return null;
    let message = snippet.displayMessage || '';
    if (msgType === 'superChatEvent') {
      const amount = ((snippet.superChatDetails || {}).amountDisplayString) || '';
      message = `[SuperChat ${amount}] ${message}`;
    }
    return {
      id: item.id,
      type: msgType,
      message,
      author: author.displayName || '',
      channel_id: author.channelId || '',
      is_mod: Boolean(author.isChatModerator),
      is_owner: Boolean(author.isChatOwner),
      published: snippet.publishedAt || '',
    };
  }

  async _cmdSendChat(text) {
    if (!this.chatId) {
      this.log('No active chat. Load a live video first.', 'error');
      return;
    }
    await (await this._ensureYt()).sendChat(this.chatId, text);
    this.emitEvent({ t: 'task', key: 'send_chat', ok: true });
  }

  async _cmdDeleteChat(messageId) {
    await (await this._ensureYt()).deleteChat(messageId);
    this.emitEvent({ t: 'chat_deleted', data: { id: messageId } });
  }

  async _cmdBanUser(channelId, duration) {
    if (!this.chatId) {
      this.log('No active chat.', 'error');
      return;
    }
    await (await this._ensureYt()).banUser(this.chatId, channelId, parseInt(duration, 10));
    this.emitEvent({ t: 'task', key: 'ban_user', ok: true, message: 'User timed out' });
  }

  async _cmdUnbanUser(banId) {
    await (await this._ensureYt()).unbanUser(banId);
    this.emitEvent({ t: 'task', key: 'unban_user', ok: true });
  }

  // --- AI coach -------------------------------------------------------------
  _aiReady() {
    return Boolean(this._aiClient().apiKey);
  }

  _aiClient() {
    const cfg = this.cfg.ai || {};
    const apiKey = String(cfg.api_key || process.env.GEMINI_API_KEY || '').trim();
    const model = String(cfg.model || 'gemini-3.8-flash').trim();
    if (this.ai === null || this._aiKey !== apiKey || this._aiModel !== model) {
      this.ai = new AICoach(apiKey, model);
      this._aiKey = apiKey;
      this._aiModel = model;
    }
    return this.ai;
  }

  _cmdAiApply(settings) {
    this.cfg.ai = { ...(settings || {}) };
    saveConfig(this.cfg);
    this.ai = null;
    this._aiKey = null;
    this._aiModel = null;
    this.emitEvent({ t: 'task', key: 'ai_apply_settings', ok: true, message: 'AI settings saved' });
  }

  _cmdAiStart() {
    if (!this._aiReady()) {
      this.log('AI assistant needs a Gemini API key (AI Coach tab).', 'error');
      return;
    }
    this.aiEnabled = true;
    this._lastAi = 0;
    this.emitEvent({ t: 'ai_status', running: true });
    this.log('AI live coaching started');
  }

  async _runAi(live = true) {
    let result;
    try {
      result = await this._aiClient().analyze(this._lastStatus, this._lastVideo, this.chatLog, !live);
    } catch (exc) {
      this.log(`AI: ${exc.message}`, 'error');
      this.aiEnabled = false;
      this.emitEvent({ t: 'ai_status', running: false });
      return;
    }

    const guidance = result.guidance || [];
    const comments = result.comments || [];
    this.emitEvent({ t: 'ai_guidance', data: { live, guidance } });
    this.log(live ? 'AI live guidance updated' : 'AI report ready');

    const aiCfg = this.cfg.ai || {};
    if (!aiCfg.post_to_chat || !this.chatId || !comments.length) return;
    const prefix = aiCfg.comment_prefix !== undefined ? aiCfg.comment_prefix : '[AI] ';
    for (const comment of comments.slice(0, 3)) {
      const text = (prefix + comment).slice(0, 200);
      try {
        await (await this._ensureYt()).sendChat(this.chatId, text);
        this.emitEvent({ t: 'ai_comment', data: { text: comment, posted: true } });
        await new Promise((r) => setTimeout(r, 500));
      } catch (exc) {
        this.emitEvent({ t: 'ai_comment', data: { text: comment, posted: false, error: exc.message } });
      }
    }
  }

  // --- TEN Agent (media) + Agora tokens (security) --------------------------
  _tenClient() {
    const url = (this.cfg.ten || {}).server_url || 'http://localhost:8080';
    if (this.ten === null || this.ten.baseUrl !== url.replace(/\/+$/, '')) {
      this.ten = new TenAgentClient(url);
    }
    return this.ten;
  }

  _cmdTenApply(settings) {
    this.cfg.ten = { ...(settings || {}) };
    saveConfig(this.cfg);
    this.ten = null;
    this.emitEvent({ t: 'task', key: 'ten_apply_settings', ok: true, message: 'TEN settings saved' });
  }

  async _cmdTenStart() {
    const cfg = this.cfg.ten || {};
    const channel = String(cfg.channel_name || '').trim();
    if (!channel) {
      this.log('TEN: set a channel name first.', 'error');
      return;
    }

    // Security: mint an Agora RTC token for the channel before joining.
    try {
      const token = buildRtcToken(
        cfg.agora_app_id || '',
        cfg.agora_app_certificate || '',
        channel,
        parseInt(cfg.user_uid, 10) || 0,
        parseInt(cfg.token_expire_sec, 10) || 3600
      );
      this.emitEvent({ t: 'ten_token', data: { channel, token } });
      this.log(`Agora RTC token minted for '${channel}'`);
    } catch (exc) {
      this.log(`TEN token: ${exc.message}`, 'error');
    }

    // Media: launch the agent on the channel.
    let response;
    try {
      response = await this._tenClient().start(
        channel,
        parseInt(cfg.user_uid, 10) || 0,
        cfg.graph_name || '',
        null,
        parseInt(cfg.bot_uid, 10) || 0,
        parseInt(cfg.timeout, 10) || -1
      );
    } catch (exc) {
      this.log(`TEN start failed: ${exc.message}`, 'error');
      this.emitEvent({ t: 'ten_status', active: false });
      return;
    }
    this.tenActive = channel;
    this._lastTenPing = Date.now() / 1000;
    this.emitEvent({ t: 'ten_status', active: true, channel });
    this.log(`TEN agent started on '${channel}': ${JSON.stringify(response)}`);
  }

  async _cmdTenStop() {
    if (!this.tenActive) {
      this.log('TEN: no active agent.', 'error');
      return;
    }
    try {
      await this._tenClient().stop(this.tenActive);
    } catch (exc) {
      this.log(`TEN stop failed: ${exc.message}`, 'error');
    }
    this.log(`TEN agent stopped on '${this.tenActive}'`);
    this.tenActive = null;
    this.emitEvent({ t: 'ten_status', active: false });
  }

  async _cmdTenPing() {
    if (!this.tenActive) {
      this.log('TEN: no active agent to ping.', 'error');
      return;
    }
    try {
      await this._tenClient().ping(this.tenActive);
      this._lastTenPing = Date.now() / 1000;
      this.log(`TEN ping ok on '${this.tenActive}'`);
    } catch (exc) {
      this.log(`TEN ping failed: ${exc.message}`, 'error');
    }
  }
}

module.exports = Service;
