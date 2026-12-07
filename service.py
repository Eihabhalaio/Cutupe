"""Background service thread: owns all network I/O for Cutupe.

The GUI talks to this thread through two queues:
  * ``cmds``   - commands sent by the GUI (tuples)
  * ``events`` - state updates pushed back to the GUI (dicts)

Keeping every network call on one thread avoids sharing OBS / YouTube clients
across threads and keeps the Tk event loop responsive.
"""

from __future__ import annotations

import queue
import threading
import time
import traceback

from alerts import AlertEngine
from config import CLIENT_SECRET_PATH, TOKEN_PATH, load_config, save_config
from obs_client import ObsController, ObsError
from youtube_client import YouTubeClient, YouTubeError, authorize

OBS_POLL_SEC = 1.0
SCENE_POLL_SEC = 3.0
VIDEO_POLL_SEC = 10.0
CHAT_FALLBACK_MS = 4000


class Service(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="cutupe-service")
        self.cmds: queue.Queue = queue.Queue()
        self.events: queue.Queue = queue.Queue()
        self.cfg = load_config()
        self.obs = ObsController()
        self.yt: YouTubeClient | None = None
        self.alerts = AlertEngine(self.cfg["alerts"])

        self.video_id = self.cfg["youtube"].get("video_id") or None
        self.chat_id: str | None = None
        self.chat_token: str | None = None
        self.chat_next_poll = 0.0

        self._stop = threading.Event()
        self._last_obs_poll = 0.0
        self._last_scene_poll = 0.0
        self._last_video_poll = 0.0
        self._last_status = None
        self._last_video = None

    # --- plumbing -------------------------------------------------------------
    def emit(self, event: dict) -> None:
        self.events.put(event)

    def log(self, msg: str, level: str = "info") -> None:
        self.emit({"t": "log", "msg": msg, "level": level})

    def run(self) -> None:
        self._auto_connect()
        while not self._stop.is_set():
            try:
                self._process_commands()
                now = time.time()
                if now - self._last_obs_poll >= OBS_POLL_SEC:
                    self._last_obs_poll = now
                    self._poll_obs_status()
                    if now - self._last_scene_poll >= SCENE_POLL_SEC:
                        self._last_scene_poll = now
                        self._poll_obs_sources()
                if self.chat_id and now >= self.chat_next_poll:
                    self._poll_chat()
                if now - self._last_video_poll >= VIDEO_POLL_SEC:
                    self._last_video_poll = now
                    self._poll_video()
            except Exception:
                self.log(traceback.format_exc(limit=3), "error")
            time.sleep(0.1)

    # --- command dispatch -----------------------------------------------------
    def _process_commands(self) -> None:
        while True:
            try:
                cmd = self.cmds.get_nowait()
            except queue.Empty:
                return
            try:
                self._handle(cmd)
            except Exception as exc:
                self.emit({"t": "task", "key": cmd[0], "ok": False, "error": str(exc)})
                self.log(f"{cmd[0]} failed: {exc}", "error")

    def _handle(self, cmd: tuple) -> None:
        name, args = cmd[0], cmd[1:]

        if name == "connect_obs":
            self._cmd_connect_obs(*args)
        elif name == "disconnect_obs":
            self.obs.disconnect()
            self.emit({"t": "obs_conn", "connected": False})
        elif name == "set_scene":
            self.obs.set_scene(args[0])
        elif name == "start_stream":
            self.obs.start_stream()
        elif name == "stop_stream":
            self.obs.stop_stream()
        elif name == "start_record":
            self.obs.start_record()
        elif name == "stop_record":
            self.obs.stop_record()
        elif name == "set_mute":
            self.obs.set_mute(args[0], args[1])
        elif name == "auth_youtube":
            self._cmd_auth_youtube()
        elif name == "find_live":
            self._cmd_find_live()
        elif name == "set_video":
            self.video_id = args[0] or None
            self._reset_chat()
            self._poll_video(force=True)
        elif name == "refresh_video":
            self._poll_video(force=True)
        elif name == "load_categories":
            self._cmd_load_categories()
        elif name == "update_video":
            self._cmd_update_video(args[0])
        elif name == "send_chat":
            self._cmd_send_chat(args[0])
        elif name == "delete_chat":
            self._cmd_delete_chat(args[0])
        elif name == "ban_user":
            self._cmd_ban_user(args[0], args[1])
        elif name == "unban_user":
            self._cmd_unban_user(args[0])
        elif name == "update_alert_settings":
            self.alerts.update_settings(args[0])
        elif name == "save_config":
            self.cfg = args[0]
            save_config(self.cfg)
            self.alerts.update_settings(self.cfg["alerts"])
            self.emit({"t": "task", "key": "save_config", "ok": True, "message": "Saved"})
        elif name == "shutdown":
            self._stop.set()

    # --- OBS ------------------------------------------------------------------
    def _auto_connect(self) -> None:
        obs_cfg = self.cfg["obs"]
        try:
            info = self.obs.connect(obs_cfg["host"], obs_cfg["port"], obs_cfg["password"])
            self.emit({"t": "obs_conn", "connected": True, "info": info})
            self.log(f"Connected to OBS {info['obs_version']}")
            self._poll_obs_sources(force=True)
        except Exception as exc:
            self.emit({"t": "obs_conn", "connected": False})
            self.log(f"OBS auto-connect failed: {exc}", "error")

    def _cmd_connect_obs(self, host: str, port: int, password: str) -> None:
        self.obs.disconnect()
        info = self.obs.connect(host, port, password)
        self.cfg["obs"] = {"host": host, "port": int(port), "password": password}
        save_config(self.cfg)
        self.emit({"t": "obs_conn", "connected": True, "info": info})
        self.log(f"Connected to OBS {info['obs_version']}")
        self._poll_obs_sources(force=True)

    def _poll_obs_status(self) -> None:
        if not self.obs.connected:
            return
        try:
            status = self.obs.status()
        except (ObsError, Exception) as exc:
            self.emit({"t": "obs_conn", "connected": False})
            self.log(f"OBS connection lost: {exc}", "error")
            self.obs.disconnect()
            return
        self._last_status = status
        self.emit({"t": "obs_status", "data": status})
        for alert in self.alerts.evaluate(status, self._last_video):
            self.emit({"t": "alert", "data": alert})

    def _poll_obs_sources(self, force: bool = False) -> None:
        if not self.obs.connected:
            return
        try:
            self.emit({"t": "scenes", "data": self.obs.get_scenes()})
            self.emit({"t": "inputs", "data": self.obs.get_inputs()})
        except Exception as exc:
            self.log(f"Failed to read OBS scenes/sources: {exc}", "error")

    # --- YouTube --------------------------------------------------------------
    def _ensure_yt(self) -> YouTubeClient:
        if self.yt is None:
            creds = authorize(CLIENT_SECRET_PATH, TOKEN_PATH, on_status=self.log)
            self.yt = YouTubeClient(creds)
        return self.yt

    def _cmd_auth_youtube(self) -> None:
        self.yt = None
        yt = self._ensure_yt()
        channel = yt.get_my_channel()
        if channel:
            self.cfg["youtube"]["channel_id"] = channel["id"]
            save_config(self.cfg)
            self.emit({"t": "channel", "data": channel})
            self.log(f"YouTube authorized: {channel['title']}")
        self._cmd_load_categories(yt)

    def _cmd_load_categories(self, yt: YouTubeClient | None = None) -> None:
        yt = yt or self._ensure_yt()
        region = self.cfg["youtube"].get("region_code", "US")
        self.emit({"t": "categories", "data": yt.list_categories(region)})

    def _cmd_find_live(self) -> None:
        yt = self._ensure_yt()
        found = yt.find_live_video(self.cfg["youtube"].get("channel_id"))
        if not found:
            self.log("No active live broadcast found on this channel.", "error")
            return
        self.video_id = found["video_id"]
        self.cfg["youtube"]["video_id"] = self.video_id
        save_config(self.cfg)
        self._reset_chat()
        self.log(f"Live video: {found['title']} ({self.video_id})")
        self._poll_video(force=True)

    def _reset_chat(self) -> None:
        self.chat_id = None
        self.chat_token = None
        self.chat_next_poll = 0.0

    def _poll_video(self, force: bool = False) -> None:
        if not self.video_id or self.yt is None:
            return
        try:
            video = self.yt.get_video(self.video_id)
        except Exception as exc:
            if force:
                self.log(f"Video lookup failed: {exc}", "error")
            return
        self._last_video = video
        if video.get("chat_id"):
            self.chat_id = video["chat_id"]
        self.emit({"t": "video", "data": video})
        for alert in self.alerts.evaluate(self._last_status, video):
            self.emit({"t": "alert", "data": alert})

    def _cmd_update_video(self, fields: dict) -> None:
        yt = self._ensure_yt()
        tags = [t.strip() for t in (fields.get("tags") or []) if t.strip()]
        yt.update_video(
            self.video_id,
            fields.get("title", ""),
            fields.get("description", ""),
            tags,
            fields.get("category_id", ""),
        )
        self.emit({"t": "task", "key": "update_video", "ok": True, "message": "Video updated"})
        self.log("YouTube metadata updated")
        self._poll_video(force=True)

    # --- live chat ------------------------------------------------------------
    def _poll_chat(self) -> None:
        if not (self.chat_id and self.yt):
            return
        try:
            resp = self.yt.list_chat(self.chat_id, self.chat_token)
        except Exception as exc:
            self.log(f"Chat polling failed: {exc}", "error")
            self.chat_next_poll = time.time() + CHAT_FALLBACK_MS / 1000.0
            return
        self.chat_token = resp.get("nextPageToken")
        interval = resp.get("pollingIntervalMillis", CHAT_FALLBACK_MS)
        self.chat_next_poll = time.time() + max(interval, 1000) / 1000.0
        items = [self._parse_chat_item(it) for it in resp.get("items", [])]
        items = [it for it in items if it]
        if items:
            self.emit({"t": "chat", "data": items})

    @staticmethod
    def _parse_chat_item(item: dict) -> dict | None:
        snippet = item.get("snippet", {})
        author = item.get("authorDetails", {})
        msg_type = snippet.get("type")
        if msg_type not in ("textMessageEvent", "superChatEvent", "superStickerEvent"):
            return None
        message = snippet.get("displayMessage", "")
        if msg_type == "superChatEvent":
            amount = snippet.get("superChatDetails", {}).get("amountDisplayString", "")
            message = f"[SuperChat {amount}] {message}"
        return {
            "id": item.get("id"),
            "type": msg_type,
            "message": message,
            "author": author.get("displayName", ""),
            "channel_id": author.get("channelId", ""),
            "is_mod": bool(author.get("isChatModerator", False)),
            "is_owner": bool(author.get("isChatOwner", False)),
            "published": snippet.get("publishedAt", ""),
        }

    def _cmd_send_chat(self, text: str) -> None:
        if not self.chat_id:
            self.log("No active chat. Load a live video first.", "error")
            return
        self._ensure_yt().send_chat(self.chat_id, text)
        self.emit({"t": "task", "key": "send_chat", "ok": True})

    def _cmd_delete_chat(self, message_id: str) -> None:
        self._ensure_yt().delete_chat(message_id)
        self.emit({"t": "chat_deleted", "data": {"id": message_id}})

    def _cmd_ban_user(self, channel_id: str, duration: int) -> None:
        if not self.chat_id:
            self.log("No active chat.", "error")
            return
        self._ensure_yt().ban_user(self.chat_id, channel_id, int(duration))
        self.emit({"t": "task", "key": "ban_user", "ok": True, "message": "User timed out"})

    def _cmd_unban_user(self, ban_id: str) -> None:
        self._ensure_yt().unban_user(ban_id)
        self.emit({"t": "task", "key": "unban_user", "ok": True})
