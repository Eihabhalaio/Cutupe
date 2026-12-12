'use strict';

/** Cutupe AI renderer: builds the tabs, sends commands, renders service events. */

const $ = (id) => document.getElementById(id);
const send = (name, ...args) => window.cutupe.send(name, ...args);

const MAX_CHAT_ROWS = 150;

const METRICS = [
  ['bitrate_kbps', 'Bitrate', (v) => `${Math.round(v).toLocaleString()} kbps`],
  ['dropped_pct', 'Dropped frames', (v) => `${v.toFixed(2)} %`],
  ['fps', 'FPS', (v) => v.toFixed(1)],
  ['cpu', 'CPU', (v) => `${v.toFixed(1)} %`],
  ['congestion', 'Congestion', (v) => `${Math.round(v * 100)}%`],
  ['duration_sec', 'Uptime', (v) => fmtUptime(v)],
  ['memory_mb', 'Memory', (v) => `${Math.round(v).toLocaleString()} MB`],
  ['viewers', 'Viewers', (v) => (v === null || v === undefined ? '—' : v.toLocaleString())],
];

let cfg = {};
let paths = {};
let catIds = {};
const metricEls = {};
const chatRows = {};
let alertSoundOn = true;

// ---------------------------------------------------------------- helpers ---
function fmtUptime(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = String(Math.floor(sec / 3600)).padStart(2, '0');
  const m = String(Math.floor((sec % 3600) / 60)).padStart(2, '0');
  const s = String(sec % 60).padStart(2, '0');
  return `${h}:${m}:${s}`;
}

function stamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function appendText(area, text) {
  area.value += text;
  area.scrollTop = area.scrollHeight;
}

function setStatus(msg, level = 'info') {
  const el = $('status');
  el.textContent = msg;
  el.classList.toggle('error', level === 'error');
}

function beep() {
  if (!alertSoundOn) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = 880;
    gain.gain.value = 0.08;
    osc.connect(gain).connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.18);
    osc.onended = () => ctx.close();
  } catch (_e) {
    /* ignore */
  }
}

// ------------------------------------------------------------------- tabs ---
function initTabs() {
  document.querySelectorAll('.tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.panel').forEach((p) => {
        p.classList.toggle('active', p.id === `tab-${btn.dataset.tab}`);
      });
    });
  });
}

// ----------------------------------------------------------------- metrics --
function buildMetrics() {
  const wrap = $('metrics');
  wrap.innerHTML = '';
  for (const [key, label] of METRICS) {
    const card = document.createElement('div');
    card.className = 'metric';
    card.innerHTML = `<div class="label"></div><div class="value">—</div>`;
    card.querySelector('.label').textContent = label;
    metricEls[key] = card.querySelector('.value');
    wrap.appendChild(card);
  }
}

function updateMetrics(data) {
  for (const [key, , fmt] of METRICS) {
    if (key === 'viewers') continue;
    const value = data[key];
    if (value === null || value === undefined) continue;
    try {
      metricEls[key].textContent = fmt(Number(value));
    } catch (_e) {
      metricEls[key].textContent = '—';
    }
  }
}

// ------------------------------------------------------------------ forms ---
const ALERT_KEYS = ['min_bitrate_kbps', 'max_dropped_pct', 'min_viewers', 'max_congestion', 'cooldown_sec'];
const TEN_DEFAULTS = {
  server_url: 'http://localhost:8080', graph_name: 'va_openai_azure', channel_name: '',
  user_uid: 0, bot_uid: 0, timeout: -1, agora_app_id: '', agora_app_certificate: '', token_expire_sec: 3600,
};

function fillConfig(payload) {
  cfg = payload.config || {};
  paths = payload.paths || {};

  const obs = cfg.obs || {};
  $('set-host').value = obs.host || 'localhost';
  $('set-port').value = obs.port || 4455;
  $('set-pass').value = obs.password || '';
  $('set-obs-exe_path').value = obs.exe_path || '';
  $('set-obs-auto_restart').checked = obs.auto_restart !== false;
  $('set-region').value = (cfg.youtube || {}).region_code || 'US';
  $('set-secret-path').value = paths.clientSecret || '';
  $('set-config-path').textContent = `Config file: ${paths.config || ''}`;

  const al = cfg.alerts || {};
  for (const key of ALERT_KEYS) {
    const value = al[key] !== undefined ? al[key] : '';
    $(`al-${key}`).value = value;
    $(`set-al-${key}`).value = value;
  }
  const sound = al.sound !== undefined ? al.sound : true;
  $('al-sound').checked = Boolean(sound);
  $('set-al-sound').checked = Boolean(sound);
  alertSoundOn = Boolean(sound);

  const ai = cfg.ai || {};
  $('ai-enabled').checked = Boolean(ai.enabled);
  $('ai-key').value = ai.api_key || '';
  $('ai-model').value = ai.model || 'gemini-3.8-flash';
  $('ai-interval').value = ai.live_interval_sec || 180;
  $('ai-post').checked = Boolean(ai.post_to_chat !== undefined ? ai.post_to_chat : true);
  $('ai-auto').checked = Boolean(ai.auto_report !== undefined ? ai.auto_report : true);
  $('set-ai-enabled').checked = $('ai-enabled').checked;
  $('set-ai-key').value = $('ai-key').value;
  $('set-ai-model').value = $('ai-model').value;
  $('set-ai-interval').value = $('ai-interval').value;
  $('set-ai-post').checked = $('ai-post').checked;
  $('set-ai-auto').checked = $('ai-auto').checked;

  const ten = cfg.ten || {};
  for (const [key, def] of Object.entries(TEN_DEFAULTS)) {
    const value = ten[key] !== undefined ? ten[key] : def;
    $(`ten-${key}`).value = value;
    $(`set-ten-${key}`).value = value;
  }

  const app = cfg.app || {};
  $('set-app-auto_connect').checked = app.auto_connect !== false;
  $('set-app-auto_start_ai').checked = Boolean(app.auto_start_ai);
}

/** Build the full config object from the Settings page fields. */
function collectSettings() {
  const num = (id, cast, def) => {
    const v = cast($(id).value);
    return Number.isFinite(v) ? v : def;
  };
  const next = {
    obs: {
      host: $('set-host').value.trim() || 'localhost',
      port: num('set-port', parseInt, 4455),
      password: $('set-pass').value,
      exe_path: $('set-obs-exe_path').value.trim(),
      auto_restart: $('set-obs-auto_restart').checked,
    },
    youtube: { ...(cfg.youtube || {}), region_code: $('set-region').value.trim() || 'US' },
    ai: {
      ...(cfg.ai || {}),
      enabled: $('set-ai-enabled').checked,
      api_key: $('set-ai-key').value.trim(),
      model: $('set-ai-model').value.trim() || 'gemini-3.8-flash',
      live_interval_sec: num('set-ai-interval', parseInt, 180),
      post_to_chat: $('set-ai-post').checked,
      auto_report: $('set-ai-auto').checked,
    },
    alerts: {
      ...(cfg.alerts || {}),
      min_bitrate_kbps: num('set-al-min_bitrate_kbps', parseFloat, 2500),
      max_dropped_pct: num('set-al-max_dropped_pct', parseFloat, 2),
      min_viewers: num('set-al-min_viewers', parseInt, 0),
      max_congestion: num('set-al-max_congestion', parseFloat, 0.05),
      cooldown_sec: num('set-al-cooldown_sec', parseFloat, 60),
      sound: $('set-al-sound').checked,
    },
    ten: {
      ...(cfg.ten || {}),
      server_url: $('set-ten-server_url').value.trim() || 'http://localhost:8080',
      graph_name: $('set-ten-graph_name').value.trim(),
      channel_name: $('set-ten-channel_name').value.trim(),
      user_uid: num('set-ten-user_uid', parseInt, 0),
      bot_uid: num('set-ten-bot_uid', parseInt, 0),
      timeout: num('set-ten-timeout', parseInt, -1),
      agora_app_id: $('set-ten-agora_app_id').value.trim(),
      agora_app_certificate: $('set-ten-agora_app_certificate').value.trim(),
      token_expire_sec: num('set-ten-token_expire_sec', parseInt, 3600),
    },
    app: {
      ...(cfg.app || {}),
      auto_connect: $('set-app-auto_connect').checked,
      auto_start_ai: $('set-app-auto_start_ai').checked,
    },
  };
  cfg = next;
  $('al-sound').checked = next.alerts.sound;
  alertSoundOn = next.alerts.sound;
  return next;
}

function initForms() {
  // Dashboard
  document.querySelectorAll('[data-cmd]').forEach((btn) => {
    btn.addEventListener('click', () => send(btn.dataset.cmd));
  });

  // Scenes
  $('scene-select').addEventListener('change', (e) => {
    if (e.target.value && e.target.value !== '—') send('set_scene', e.target.value);
  });

  // YouTube
  $('video-load').addEventListener('click', () => {
    const raw = $('video-input').value.trim();
    if (raw) send('set_video', extractVideoId(raw));
  });
  $('video-save').addEventListener('click', () => {
    const catTitle = $('category-select').value;
    send('update_video', {
      title: $('video-title').value,
      description: $('video-desc').value.trim(),
      tags: $('video-tags').value.split(','),
      category_id: catIds[catTitle] || '',
    });
  });

  // Chat
  $('chat-send').addEventListener('click', sendChat);
  $('chat-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') sendChat();
  });

  // Alerts
  $('al-sound').addEventListener('change', (e) => { alertSoundOn = e.target.checked; });
  $('al-apply').addEventListener('click', () => {
    const num = (key, cast, fallback) => {
      const v = cast($(`al-${key}`).value);
      return Number.isFinite(v) ? v : ((cfg.alerts || {})[key] !== undefined ? cfg.alerts[key] : fallback);
    };
    cfg.alerts = {
      min_bitrate_kbps: num('min_bitrate_kbps', parseFloat, 0),
      max_dropped_pct: num('max_dropped_pct', parseFloat, 0),
      min_viewers: num('min_viewers', parseInt, 0),
      max_congestion: num('max_congestion', parseFloat, 0),
      cooldown_sec: num('cooldown_sec', parseFloat, 60),
      sound: $('al-sound').checked,
    };
    send('update_alert_settings', cfg.alerts);
    setStatus('Alert settings applied');
  });

  // AI Coach
  $('ai-apply').addEventListener('click', () => {
    const interval = parseInt($('ai-interval').value, 10) || 180;
    cfg.ai = {
      enabled: $('ai-enabled').checked,
      api_key: $('ai-key').value.trim(),
      model: $('ai-model').value.trim() || 'gemini-3.8-flash',
      live_interval_sec: interval,
      post_to_chat: $('ai-post').checked,
      auto_report: $('ai-auto').checked,
      comment_prefix: ((cfg.ai || {}).comment_prefix !== undefined) ? cfg.ai.comment_prefix : '[AI] ',
    };
    send('ai_apply_settings', cfg.ai);
    setStatus('AI settings applied');
  });
  $('ai-start').addEventListener('click', () => send('ai_start'));
  $('ai-stop').addEventListener('click', () => send('ai_stop'));
  $('ai-report').addEventListener('click', () => send('ai_report'));

  // TEN
  $('ten-apply').addEventListener('click', () => {
    const text = (key) => $(`ten-${key}`).value.trim();
    const number = (key, cast, def) => {
      const v = cast(text(key));
      return Number.isFinite(v) ? v : def;
    };
    cfg.ten = {
      server_url: text('server_url') || 'http://localhost:8080',
      graph_name: text('graph_name'),
      channel_name: text('channel_name'),
      user_uid: number('user_uid', parseInt, 0),
      bot_uid: number('bot_uid', parseInt, 0),
      timeout: number('timeout', parseInt, -1),
      agora_app_id: text('agora_app_id'),
      agora_app_certificate: text('agora_app_certificate'),
      token_expire_sec: number('token_expire_sec', parseInt, 3600),
      enabled: true,
    };
    send('ten_apply_settings', cfg.ten);
    setStatus('TEN settings applied');
  });
  $('ten-start').addEventListener('click', () => send('ten_start'));
  $('ten-stop').addEventListener('click', () => send('ten_stop'));
  $('ten-ping').addEventListener('click', () => send('ten_ping'));

  // Settings
  $('set-connect').addEventListener('click', () => {
    const port = parseInt($('set-port').value, 10);
    if (!Number.isFinite(port)) {
      setStatus('OBS port must be a number', 'error');
      return;
    }
    send('connect_obs', $('set-host').value, port, $('set-pass').value);
  });
  $('set-disconnect').addEventListener('click', () => send('disconnect_obs'));
  $('set-open-data').addEventListener('click', () => window.cutupe.openDataDir());
  $('set-open-dir').addEventListener('click', () => window.cutupe.openDataDir());
  $('set-open-config').addEventListener('click', () => window.cutupe.openConfig());
  $('set-save').addEventListener('click', () => {
    send('save_config', collectSettings());
    setStatus('Settings saved');
  });
  $('set-reload').addEventListener('click', async () => {
    fillConfig({ config: await window.cutupe.reloadConfig(), paths });
    setStatus('Reloaded from disk');
  });
  $('set-reset').addEventListener('click', async () => {
    fillConfig({ config: await window.cutupe.resetConfig(), paths });
    setStatus('Reset to defaults');
  });
}

function extractVideoId(raw) {
  if (raw.includes('v=')) return raw.split('v=')[1].split('&')[0];
  if (raw.includes('youtu.be/')) return raw.split('youtu.be/')[1].split('?')[0];
  return raw;
}

function sendChat() {
  const text = $('chat-input').value.trim();
  if (text) {
    send('send_chat', text);
    $('chat-input').value = '';
  }
}

// ---------------------------------------------------------------- renderers -
function setScenes(data) {
  const select = $('scene-select');
  const scenes = (data.scenes && data.scenes.length) ? data.scenes : ['—'];
  select.innerHTML = '';
  for (const name of scenes) {
    const opt = document.createElement('option');
    opt.value = name;
    opt.textContent = name;
    select.appendChild(opt);
  }
  if (data.current) select.value = data.current;
}

function setInputs(inputs) {
  const wrap = $('sources');
  wrap.innerHTML = '';
  for (const item of inputs) {
    if (item.muted === null || item.muted === undefined) continue;
    const label = document.createElement('label');
    label.className = 'check';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = Boolean(item.muted);
    cb.addEventListener('change', () => send('set_mute', item.name, cb.checked));
    const span = document.createElement('span');
    span.textContent = item.name;
    label.appendChild(cb);
    label.appendChild(span);
    wrap.appendChild(label);
  }
}

function setVideo(data) {
  $('video-title').value = data.title || '';
  $('video-desc').value = data.description || '';
  $('video-tags').value = (data.tags || []).join(', ');
  const catId = data.category_id || '';
  for (const [title, id] of Object.entries(catIds)) {
    if (id === catId) { $('category-select').value = title; break; }
  }
  metricEls.viewers.textContent = (data.viewers === null || data.viewers === undefined)
    ? '—' : data.viewers.toLocaleString();
}

function setCategories(categories) {
  catIds = {};
  for (const c of categories) catIds[c.title] = c.id;
  const select = $('category-select');
  select.innerHTML = '';
  const titles = Object.keys(catIds);
  for (const title of (titles.length ? titles : ['—'])) {
    const opt = document.createElement('option');
    opt.value = title;
    opt.textContent = title;
    select.appendChild(opt);
  }
}

function addChatRow(item) {
  const msgId = item.id || `m${Date.now()}-${Math.random()}`;
  const row = document.createElement('div');
  row.className = 'chat-row';

  const text = document.createElement('div');
  text.className = 'text';
  const tag = item.is_mod ? ' (mod)' : item.is_owner ? ' (owner)' : '';
  text.textContent = `${item.author || '?'}${tag}: ${item.message || ''}`;
  row.appendChild(text);

  const del = document.createElement('button');
  del.textContent = 'Delete';
  del.addEventListener('click', () => send('delete_chat', item.id));
  row.appendChild(del);

  const timeout = document.createElement('button');
  timeout.textContent = 'Timeout';
  timeout.addEventListener('click', () => send('ban_user', item.channel_id, 300));
  row.appendChild(timeout);

  const ban = document.createElement('button');
  ban.textContent = 'Ban';
  ban.className = 'danger';
  ban.addEventListener('click', () => send('ban_user', item.channel_id, 0));
  row.appendChild(ban);

  const feed = $('chat-feed');
  feed.appendChild(row);
  feed.scrollTop = feed.scrollHeight;
  chatRows[msgId] = row;
  while (Object.keys(chatRows).length > MAX_CHAT_ROWS) {
    const oldest = Object.keys(chatRows)[0];
    chatRows[oldest].remove();
    delete chatRows[oldest];
  }
}

function appendAlert(alert) {
  appendText($('alert-log'), `[${stamp()}] ${alert.msg}\n`);
  beep();
}

// ------------------------------------------------------------- event pump ---
function handleEvent(event) {
  const kind = event.t;
  if (kind === 'log') {
    setStatus(event.msg || '', event.level || 'info');
  } else if (kind === 'obs_conn') {
    const el = $('conn');
    const connected = Boolean(event.connected);
    el.textContent = connected ? 'OBS: connected' : 'OBS: disconnected';
    el.classList.toggle('connected', connected);
    el.classList.toggle('disconnected', !connected);
  } else if (kind === 'obs_status') {
    updateMetrics(event.data);
  } else if (kind === 'scenes') {
    setScenes(event.data);
  } else if (kind === 'inputs') {
    setInputs(event.data);
  } else if (kind === 'channel') {
    $('channel').textContent = `channel: ${event.data.title}`;
  } else if (kind === 'categories') {
    setCategories(event.data);
  } else if (kind === 'video') {
    setVideo(event.data);
  } else if (kind === 'chat') {
    for (const item of event.data) addChatRow(item);
  } else if (kind === 'chat_deleted') {
    const row = chatRows[event.data.id];
    if (row) { row.remove(); delete chatRows[event.data.id]; }
  } else if (kind === 'alert') {
    appendAlert(event.data);
  } else if (kind === 'ai_status') {
    appendText($('ai-log'), `[${stamp()}] AI assistant ${event.running ? 'running' : 'stopped'}\n`);
  } else if (kind === 'ai_guidance') {
    const data = event.data;
    appendText($('ai-log'), `\n${data.live ? '=== LIVE GUIDANCE ===' : '=== END-OF-STREAM REPORT ==='}  ${stamp()}\n`);
    for (const point of data.guidance || []) appendText($('ai-log'), `• ${point}\n`);
  } else if (kind === 'ai_comment') {
    const data = event.data;
    const tag = data.posted ? 'posted' : `failed: ${data.error || ''}`;
    appendText($('ai-comments'), `[${tag}] ${data.text || ''}\n`);
  } else if (kind === 'ten_status') {
    appendText($('ten-log'), event.active
      ? `[${stamp()}] agent active on '${event.channel || ''}'\n`
      : `[${stamp()}] agent stopped\n`);
  } else if (kind === 'ten_token') {
    $('ten-token').value = event.data.token || '';
    appendText($('ten-log'), `[${stamp()}] token minted for '${event.data.channel || ''}'\n`);
  } else if (kind === 'task') {
    if (event.ok) setStatus(event.message || 'done');
    else setStatus(event.error || 'error', 'error');
  }
}

// ------------------------------------------------------------------- boot ---
async function boot() {
  initTabs();
  buildMetrics();
  initForms();

  window.cutupe.onEvent(handleEvent);

  if (window.cutupe.getConfig) {
    try {
      fillConfig(await window.cutupe.getConfig());
    } catch (_e) {
      /* keep defaults */
    }
  }

  // Re-sync state that may have been emitted before this window subscribed.
  send('refresh_state');
}

window.addEventListener('DOMContentLoaded', boot);
