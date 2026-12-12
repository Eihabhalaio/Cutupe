'use strict';

/** Cutupe AI configuration: load/save a JSON config and expose data paths. */

const fs = require('fs');
const path = require('path');

const APP_NAME = 'Cutupe AI';

const BASE_DIR = path.resolve(__dirname, '..');
const DATA_DIR = path.join(BASE_DIR, 'data');
const CONFIG_PATH = path.join(DATA_DIR, 'config.json');
const TOKEN_PATH = path.join(DATA_DIR, 'token.json');
const CLIENT_SECRET_PATH = path.join(DATA_DIR, 'client_secret.json');

const DEFAULTS = {
  obs: {
    host: 'localhost',
    port: 4455,
    password: '',
    exe_path: '',
    auto_restart: true,
  },
  youtube: {
    client_secret: CLIENT_SECRET_PATH,
    region_code: 'US',
    channel_id: '',
    video_id: '',
  },
  alerts: {
    min_bitrate_kbps: 2500,
    max_dropped_pct: 2.0,
    min_viewers: 0,
    max_viewers: 1000000,
    max_congestion: 0.05,
    cooldown_sec: 60,
    sound: true,
  },
  ai: {
    enabled: false,
    api_key: '',
    model: 'gemini-3.8-flash',
    live_interval_sec: 180,
    post_to_chat: true,
    auto_report: true,
    comment_prefix: '[AI] ',
  },
  ten: {
    enabled: false,
    server_url: 'http://localhost:8080',
    graph_name: 'va_openai_azure',
    channel_name: '',
    user_uid: 0,
    bot_uid: 0,
    timeout: -1,
    agora_app_id: '',
    agora_app_certificate: '',
    token_expire_sec: 3600,
  },
  app: {
    auto_connect: true,
    auto_start_ai: false,
  },
};

function ensureDirs() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
}

function deepMerge(base, override) {
  for (const [key, value] of Object.entries(override || {})) {
    if (value && typeof value === 'object' && !Array.isArray(value)
        && base[key] && typeof base[key] === 'object' && !Array.isArray(base[key])) {
      deepMerge(base[key], value);
    } else {
      base[key] = value;
    }
  }
  return base;
}

function loadConfig() {
  ensureDirs();
  let stored = {};
  if (fs.existsSync(CONFIG_PATH)) {
    try {
      stored = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
    } catch (_e) {
      stored = {};
    }
  }
  return deepMerge(JSON.parse(JSON.stringify(DEFAULTS)), stored);
}

function saveConfig(cfg) {
  ensureDirs();
  fs.writeFileSync(CONFIG_PATH, JSON.stringify(cfg, null, 2), 'utf8');
}

module.exports = {
  APP_NAME,
  BASE_DIR,
  DATA_DIR,
  CONFIG_PATH,
  TOKEN_PATH,
  CLIENT_SECRET_PATH,
  DEFAULTS,
  ensureDirs,
  loadConfig,
  saveConfig,
};
