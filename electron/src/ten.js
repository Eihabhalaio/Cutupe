'use strict';

/**
 * Client for a locally running TEN Agent server plus Agora RTC token helper.
 *
 *   POST /start   launch an agent on a channel
 *   POST /stop    stop the agent
 *   POST /ping    keepalive so the agent does not time out
 *
 * It also builds the Agora RTC access tokens used to join a channel safely.
 */

const crypto = require('crypto');

const ROLE_PUBLISHER = 1;
const ROLE_SUBSCRIBER = 2;

class TenError extends Error {}

class TenAgentClient {
  constructor(baseUrl = 'http://localhost:8080') {
    this.baseUrl = (baseUrl || 'http://localhost:8080').replace(/\/+$/, '');
  }

  async _post(pathname, payload) {
    const url = `${this.baseUrl}${pathname}`;
    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
    } catch (exc) {
      throw new TenError(`Cannot reach TEN Agent at ${this.baseUrl}: ${exc.message}`);
    }
    const text = await res.text();
    if (!res.ok) {
      throw new TenError(`TEN HTTP ${res.status}: ${text.slice(0, 300)}`);
    }
    try {
      return text.trim() ? JSON.parse(text) : {};
    } catch (_e) {
      return { raw: text };
    }
  }

  start(channelName, userUid, graphName, properties, botUid, timeout = -1) {
    const payload = {
      request_id: crypto.randomUUID(),
      channel_name: channelName,
      user_uid: parseInt(userUid, 10) || 0,
      graph_name: graphName,
      timeout: parseInt(timeout, 10),
    };
    if (botUid !== undefined && botUid !== null) payload.bot_uid = parseInt(botUid, 10) || 0;
    if (properties) payload.properties = properties;
    return this._post('/start', payload);
  }

  stop(channelName) {
    return this._post('/stop', { request_id: crypto.randomUUID(), channel_name: channelName });
  }

  ping(channelName) {
    return this._post('/ping', { request_id: crypto.randomUUID(), channel_name: channelName });
  }
}

/**
 * Build an Agora RTC access token for a channel/uid.
 * Requires the optional `agora-token` package (npm install agora-token).
 */
function buildRtcToken(appId, appCertificate, channelName, uid, expireSec = 3600, role = ROLE_PUBLISHER) {
  if (!appId || !appCertificate) {
    throw new TenError('Agora App ID and App Certificate are required to build a token.');
  }
  if (!channelName) {
    throw new TenError('A channel name is required to build a token.');
  }
  let RtcTokenBuilder;
  try {
    ({ RtcTokenBuilder } = require('agora-token'));
  } catch (_e) {
    throw new TenError('agora-token is not installed. Run: npm install agora-token');
  }

  const expireTs = Math.floor(Date.now() / 1000) + parseInt(expireSec, 10);
  try {
    return RtcTokenBuilder.buildTokenWithUid(
      appId, appCertificate, channelName, parseInt(uid, 10) || 0, parseInt(role, 10), expireTs
    );
  } catch (_e) {
    // Older/alternate builds expose a writable-role variant.
    return RtcTokenBuilder.buildTokenWithUid(
      appId, appCertificate, channelName, parseInt(uid, 10) || 0, parseInt(role, 10), expireTs, expireTs
    );
  }
}

module.exports = { TenAgentClient, TenError, buildRtcToken, ROLE_PUBLISHER, ROLE_SUBSCRIBER };
