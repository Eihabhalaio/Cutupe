"""Threshold-based stream-health alerts with per-key cooldowns."""

from __future__ import annotations

import time


def play_alert_sound() -> None:
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


class AlertEngine:
    def __init__(self, settings: dict):
        self.settings = dict(settings or {})
        self._last_fired: dict[str, float] = {}

    def update_settings(self, settings: dict) -> None:
        self.settings = dict(settings or {})

    def _get(self, key: str, default: float) -> float:
        try:
            return float(self.settings.get(key, default))
        except (TypeError, ValueError):
            return default

    def evaluate(self, obs_status: dict | None, video: dict | None) -> list[dict]:
        alerts: list[dict] = []
        now = time.time()
        cooldown = self._get("cooldown_sec", 60)

        def fire(key: str, msg: str, level: str = "warn") -> None:
            if now - self._last_fired.get(key, 0.0) < cooldown:
                return
            self._last_fired[key] = now
            alerts.append({"key": key, "level": level, "msg": msg, "ts": now})

        if obs_status and obs_status.get("streaming"):
            bitrate = obs_status.get("bitrate_kbps", 0) or 0
            min_bitrate = self._get("min_bitrate_kbps", 0)
            if min_bitrate and bitrate and bitrate < min_bitrate:
                fire("bitrate", f"Low bitrate: {bitrate:.0f} kbps (min {min_bitrate:.0f})")

            dropped = obs_status.get("dropped_pct", 0) or 0
            max_dropped = self._get("max_dropped_pct", 100)
            if dropped > max_dropped:
                fire("dropped", f"Dropped frames: {dropped:.1f}% (max {max_dropped:.1f}%)")

            congestion = obs_status.get("congestion", 0) or 0
            max_congestion = self._get("max_congestion", 1)
            if congestion > max_congestion:
                fire("congestion", f"Network congestion: {congestion:.0%}")

        if video:
            viewers = video.get("viewers")
            if viewers is not None:
                min_viewers = self._get("min_viewers", 0)
                if min_viewers and viewers < min_viewers:
                    fire("viewers_low", f"Viewers below {min_viewers:.0f} (now {viewers})")

        return alerts
