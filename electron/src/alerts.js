'use strict';

/** Threshold-based stream-health alerts with per-key cooldowns. */

class AlertEngine {
  constructor(settings) {
    this.settings = { ...(settings || {}) };
    this._lastFired = {};
  }

  updateSettings(settings) {
    this.settings = { ...(settings || {}) };
  }

  _get(key, fallback) {
    const value = Number(this.settings[key]);
    return Number.isFinite(value) ? value : fallback;
  }

  evaluate(obsStatus, video) {
    const alerts = [];
    const now = Date.now() / 1000;
    const cooldown = this._get('cooldown_sec', 60);

    const fire = (key, msg, level = 'warn') => {
      if (now - (this._lastFired[key] || 0.0) < cooldown) return;
      this._lastFired[key] = now;
      alerts.push({ key, level, msg, ts: now });
    };

    if (obsStatus && obsStatus.streaming) {
      const bitrate = obsStatus.bitrate_kbps || 0;
      const minBitrate = this._get('min_bitrate_kbps', 0);
      if (minBitrate && bitrate && bitrate < minBitrate) {
        fire('bitrate', `Low bitrate: ${bitrate.toFixed(0)} kbps (min ${minBitrate.toFixed(0)})`);
      }

      const dropped = obsStatus.dropped_pct || 0;
      const maxDropped = this._get('max_dropped_pct', 100);
      if (dropped > maxDropped) {
        fire('dropped', `Dropped frames: ${dropped.toFixed(1)}% (max ${maxDropped.toFixed(1)}%)`);
      }

      const congestion = obsStatus.congestion || 0;
      const maxCongestion = this._get('max_congestion', 1);
      if (congestion > maxCongestion) {
        fire('congestion', `Network congestion: ${Math.round(congestion * 100)}%`);
      }
    }

    if (video && video.viewers !== undefined && video.viewers !== null) {
      const minViewers = this._get('min_viewers', 0);
      if (minViewers && video.viewers < minViewers) {
        fire('viewers_low', `Viewers below ${minViewers.toFixed(0)} (now ${video.viewers})`);
      }
    }

    return alerts;
  }
}

module.exports = { AlertEngine };
