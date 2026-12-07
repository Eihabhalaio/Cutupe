"""OBS WebSocket (v5) controller built on obsws-python."""

from __future__ import annotations

import time

import obsws_python as obs


class ObsError(Exception):
    pass


def _attr(obj, name, default=None):
    value = getattr(obj, name, default)
    return default if value is None else value


class ObsController:
    def __init__(self) -> None:
        self.client = None
        self._last_bytes = None
        self._last_bytes_ts = None
        self.bitrate_kbps = 0.0

    @property
    def connected(self) -> bool:
        return self.client is not None

    def connect(self, host: str, port: int, password: str) -> dict:
        self.client = obs.ReqClient(
            host=host, port=int(port), password=password or "", timeout=5
        )
        version = self.client.get_version()
        return {
            "obs_version": _attr(version, "obs_version", "?"),
            "ws_version": _attr(version, "obs_web_socket_version", "?"),
        }

    def disconnect(self) -> None:
        try:
            if self.client is not None:
                self.client.disconnect()
        except Exception:
            pass
        self.client = None
        self._last_bytes = None
        self._last_bytes_ts = None

    def _c(self):
        if self.client is None:
            raise ObsError("Not connected to OBS")
        return self.client

    # --- scenes ---------------------------------------------------------------
    def get_scenes(self) -> dict:
        resp = self._c().get_scene_list()
        scenes = [
            s.get("sceneName") if isinstance(s, dict) else str(s)
            for s in _attr(resp, "scenes", [])
        ]
        return {"current": _attr(resp, "current_program_scene_name", ""), "scenes": scenes}

    def set_scene(self, name: str) -> None:
        self._c().set_current_program_scene(name)

    # --- outputs --------------------------------------------------------------
    def start_stream(self) -> None:
        self._c().start_stream()

    def stop_stream(self) -> None:
        self._c().stop_stream()

    def start_record(self) -> None:
        self._c().start_record()

    def stop_record(self) -> None:
        self._c().stop_record()

    # --- audio inputs ---------------------------------------------------------
    def get_inputs(self) -> list[dict]:
        resp = self._c().get_input_list()
        inputs = []
        for item in _attr(resp, "inputs", []):
            if not isinstance(item, dict):
                continue
            name = item.get("inputName", "")
            entry = {"name": name, "kind": item.get("inputKind", "")}
            try:
                vol = self._c().get_volume(name)
                entry["muted"] = bool(_attr(vol, "input_mute", False))
                entry["volume_db"] = float(_attr(vol, "input_volume_db", 0.0))
            except Exception:
                entry["muted"] = None
                entry["volume_db"] = None
            inputs.append(entry)
        return inputs

    def set_mute(self, name: str, muted: bool) -> None:
        self._c().set_input_mute(name, bool(muted))

    # --- status / stats -------------------------------------------------------
    def status(self) -> dict:
        client = self._c()
        stream = client.get_stream_status()
        record = client.get_record_status()
        stats = client.get_stats()

        now = time.time()
        total_bytes = float(_attr(stream, "output_bytes", 0) or 0)
        streaming = bool(_attr(stream, "output_active", False))
        if streaming and self._last_bytes is not None and self._last_bytes_ts is not None:
            dt = now - self._last_bytes_ts
            if dt > 0 and total_bytes >= self._last_bytes:
                self.bitrate_kbps = (total_bytes - self._last_bytes) * 8.0 / 1000.0 / dt
        if not streaming:
            self.bitrate_kbps = 0.0
        self._last_bytes = total_bytes
        self._last_bytes_ts = now

        out_total = float(_attr(stats, "output_total_frames", 0) or 0)
        out_skipped = float(_attr(stats, "output_skipped_frames", 0) or 0)
        dropped_pct = (out_skipped / out_total * 100.0) if out_total else 0.0

        return {
            "streaming": streaming,
            "recording": bool(_attr(record, "output_active", False)),
            "reconnecting": bool(_attr(stream, "output_reconnecting", False)),
            "congestion": float(_attr(stream, "output_congestion", 0.0) or 0.0),
            "duration_sec": float(_attr(stream, "output_duration", 0) or 0),
            "bitrate_kbps": self.bitrate_kbps,
            "dropped_pct": dropped_pct,
            "fps": float(_attr(stats, "active_fps", 0.0) or 0.0),
            "cpu": float(_attr(stats, "cpu_usage", 0.0) or 0.0),
            "memory_mb": float(_attr(stats, "memory_usage", 0.0) or 0.0),
        }
