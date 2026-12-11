'use strict';

/**
 * YouTube Data API v3 wrapper: metadata, live chat and moderation.
 *
 * Talks to the REST API directly with the global `fetch` and uses
 * `google-auth-library` only for OAuth token handling, so the dependency
 * footprint stays small.
 */

const fs = require('fs');
const http = require('http');
const path = require('path');
const { OAuth2Client } = require('google-auth-library');

const SCOPES = ['https://www.googleapis.com/auth/youtube.force-ssl'];
const API = 'https://www.googleapis.com/youtube/v3';

class YouTubeError extends Error {}

function resolvePath(p) {
  if (!p) return p;
  return path.isAbsolute(p) ? p : path.resolve(__dirname, '..', p);
}

/**
 * Return a ready-to-use OAuth2Client, running the browser flow if needed.
 * `openUrl` is called with the consent URL (usually shell.openExternal).
 */
async function authorize(clientSecretPath, tokenPath, onStatus, openUrl) {
  const secretPath = resolvePath(clientSecretPath);
  if (!fs.existsSync(secretPath)) {
    throw new YouTubeError(
      `client_secret.json not found at ${secretPath}. ` +
      'Download OAuth desktop credentials from Google Cloud Console.'
    );
  }
  const raw = JSON.parse(fs.readFileSync(secretPath, 'utf8'));
  const conf = raw.installed || raw.web || raw;
  const oauth2 = new OAuth2Client(conf.client_id, conf.client_secret, 'http://127.0.0.1');

  // 1. Reuse a cached token if it is still valid (refreshing when possible).
  if (fs.existsSync(tokenPath)) {
    try {
      const tokens = JSON.parse(fs.readFileSync(tokenPath, 'utf8'));
      oauth2.setCredentials(tokens);
      const { token } = await oauth2.getAccessToken();
      if (token) {
        fs.writeFileSync(tokenPath, JSON.stringify(oauth2.credentials, null, 2), 'utf8');
        return oauth2;
      }
    } catch (_e) {
      /* fall through to the interactive flow */
    }
  }

  // 2. Interactive loopback flow.
  return new Promise((resolve, reject) => {
    const server = http.createServer(async (req, res) => {
      try {
        const url = new URL(req.url, 'http://127.0.0.1');
        const code = url.searchParams.get('code');
        if (!code) {
          res.writeHead(404);
          res.end();
          return;
        }
        res.writeHead(200, { 'Content-Type': 'text/html' });
        res.end('<h2>Cutupe AI authorized.</h2>You can close this tab and return to the app.');
        server.close();
        const { tokens } = await oauth2.getToken(code);
        oauth2.setCredentials(tokens);
        fs.writeFileSync(tokenPath, JSON.stringify(tokens, null, 2), 'utf8');
        resolve(oauth2);
      } catch (err) {
        reject(err);
      }
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const port = server.address().port;
      oauth2.redirectUri = `http://127.0.0.1:${port}`;
      const url = oauth2.generateAuthUrl({
        access_type: 'offline',
        scope: SCOPES,
        prompt: 'consent',
      });
      if (onStatus) onStatus('Opening browser for YouTube authorization...');
      if (openUrl) openUrl(url);
    });
  });
}

class YouTubeClient {
  constructor(oauth2) {
    this.oauth2 = oauth2;
  }

  async _headers() {
    const { token } = await this.oauth2.getAccessToken();
    return { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
  }

  async _request(method, pathname, params, payload) {
    const url = new URL(API + pathname);
    for (const [key, value] of Object.entries(params || {})) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, value);
      }
    }
    const init = { method, headers: await this._headers() };
    if (payload !== undefined) init.body = JSON.stringify(payload);
    const res = await fetch(url, init);
    const text = await res.text();
    let body = {};
    try {
      body = text ? JSON.parse(text) : {};
    } catch (_e) {
      body = { raw: text };
    }
    if (!res.ok) {
      throw new YouTubeError(`YouTube HTTP ${res.status}: ${text.slice(0, 300)}`);
    }
    return body;
  }

  _get(pathname, params) {
    return this._request('GET', pathname, params);
  }

  // --- channel / video discovery -------------------------------------------
  async getMyChannel() {
    const resp = await this._get('/channels', { part: 'snippet,statistics', mine: 'true' });
    const items = resp.items || [];
    if (!items.length) return null;
    const item = items[0];
    return {
      id: item.id,
      title: item.snippet.title,
      subscribers: parseInt((item.statistics || {}).subscriberCount || '0', 10) || 0,
    };
  }

  async findLiveVideo(channelId) {
    try {
      const resp = await this._get('/liveBroadcasts', {
        part: 'id,snippet,status',
        mine: 'true',
        broadcastStatus: 'active',
        maxResults: 5,
      });
      for (const item of resp.items || []) {
        return { video_id: item.id, title: item.snippet.title };
      }
    } catch (_e) {
      /* fall through to search */
    }

    if (channelId) {
      const resp = await this._get('/search', {
        part: 'id,snippet',
        channelId,
        eventType: 'live',
        type: 'video',
        maxResults: 1,
      });
      const items = resp.items || [];
      if (items.length) {
        return { video_id: items[0].id.videoId, title: items[0].snippet.title };
      }
    }
    return null;
  }

  async getVideo(videoId) {
    const resp = await this._get('/videos', {
      part: 'snippet,statistics,liveStreamingDetails',
      id: videoId,
    });
    const items = resp.items || [];
    if (!items.length) throw new YouTubeError(`Video '${videoId}' not found`);
    const item = items[0];
    const sn = item.snippet || {};
    const st = item.statistics || {};
    const ld = item.liveStreamingDetails || {};
    const viewers = ld.concurrentViewers;
    return {
      id: item.id,
      title: sn.title || '',
      description: sn.description || '',
      tags: sn.tags || [],
      category_id: sn.categoryId || '',
      views: parseInt(st.viewCount || '0', 10) || 0,
      likes: parseInt(st.likeCount || '0', 10) || 0,
      viewers: viewers !== undefined && viewers !== null ? parseInt(viewers, 10) : null,
      chat_id: ld.activeLiveChatId || '',
      started: ld.actualStartTime || null,
      live: sn.liveBroadcastContent || 'none',
    };
  }

  async listCategories(regionCode = 'US') {
    const resp = await this._get('/videoCategories', { part: 'snippet', regionCode });
    const out = [];
    for (const item of resp.items || []) {
      if ((item.snippet || {}).assignable) {
        out.push({ id: item.id, title: item.snippet.title });
      }
    }
    return out;
  }

  updateVideo(videoId, title, description, tags, categoryId) {
    const snippet = { title, description, categoryId };
    if (tags && tags.length) snippet.tags = tags;
    return this._request('PUT', '/videos', { part: 'snippet' }, { id: videoId, snippet });
  }

  // --- live chat ------------------------------------------------------------
  listChat(liveChatId, pageToken) {
    return this._get('/liveChatMessages', {
      liveChatId,
      part: 'snippet,authorDetails',
      pageToken: pageToken || undefined,
      maxResults: 200,
    });
  }

  sendChat(liveChatId, text) {
    const body = {
      snippet: {
        liveChatId,
        type: 'textMessageEvent',
        textMessageDetails: { messageText: text },
      },
    };
    return this._request('POST', '/liveChatMessages', { part: 'snippet' }, body);
  }

  deleteChat(messageId) {
    return this._request('DELETE', '/liveChatMessages', { id: messageId });
  }

  banUser(liveChatId, channelId, durationSeconds = 300) {
    const snippet = { liveChatId, bannedUserDetails: { channelId } };
    if (durationSeconds) {
      snippet.type = 'temporary';
      snippet.banDurationSeconds = durationSeconds;
    } else {
      snippet.type = 'permanent';
    }
    return this._request('POST', '/liveChatBans', { part: 'snippet' }, { snippet });
  }

  unbanUser(banId) {
    return this._request('DELETE', '/liveChatBans', { id: banId });
  }
}

module.exports = { YouTubeClient, YouTubeError, authorize, SCOPES };
