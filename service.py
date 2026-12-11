"""Background service thread: owns all network I/O for Cutupe AI.

The GUI talks to this thread through two queues:
  * ``cmds``   - commands sent by the GUI (tuples)
  * ``events`` - state updates pushed back to the GUI (dicts)

Keeping every network call on one thread avoids sharing OBS / YouTube clients
across threads and keeps the Tk event loop responsive.
"""

from __future__ import annotations

import os
import queue
import threading
import time
import traceback

from ai_coach import AICoach
from alerts import AlertEngine
from config import CLIENT_SECRET_PATH, TOKEN_PATH, load_config, save_config
from obs_client import ObsController, ObsError
from ten_client import TenAgentClient, TenError, build_rtc_token
from youtube_client import YouTubeClient, YouTubeError, authorize

OBS_POLL_SEC = 1.0
SCENE_POLL_SEC = 3.0
VIDEO_POLL_SEC = 10.0
CHAT_FALLBACK_MS = 4000
TEN_PING_SEC = 30.0


class Service(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="cutupe-service")
        self.cmds: queue.Queue = queue.Queue()
        self.events: queue.Queue = queue.Queue()
        self.cfg = load_config()
        self.obs = ObsController()
        self.yt: YouTubeClient | None = None
        self.alerts = AlertEngine(self.cfg["alerts"])

        self.ai: AICoach | None = None
        self._ai_key: str | None = None
        self._ai_model: str | None = None
        self._ai_provider: str | None = None
        self._ai_base_url: str | None = None
        self.ai_enabled = False
        self._last_ai = 0.0
        self.chat_log: list[str] = []
        self._prev_streaming = False

        self.ten: TenAgentClient | None = None
        self.ten_active: str | None = None
        self._last_ten_ping = 0.0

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
                if self.ai_enabled:
                    interval = max(30, int(self.cfg.get("ai", {}).get("live_interval_sec", 180) or 180))
                    if now - self._last_ai >= interval:
                        self._last_ai = now
                        self._run_ai(live=True)
                if self.ten_active and now - self._last_ten_ping >= TEN_PING_SEC:
                    self._last_ten_ping = now
                    try:
                        self._ten_client().ping(self.ten_active)
                    except TenError as exc:
                        self.log(f"TEN ping failed: {exc}", "error")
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
        elif name == "ai_apply_settings":
            self._cmd_ai_apply(args[0])
        elif name == "ai_start":
            self._cmd_ai_start()
        elif name == "ai_stop":
            self.ai_enabled = False
            self.emit({"t": "ai_status", "running": False})
            self.log("AI assistant stopped")
        elif name == "ai_report":
            self._run_ai(live=False)
        elif name == "ten_apply_settings":
            self._cmd_ten_apply(args[0])
        elif name == "ten_start":
            self._cmd_ten_start()
        elif name == "ten_stop":
            self._cmd_ten_stop()
        elif name == "ten_ping":
            self._cmd_ten_ping()
        elif name == "save_config":
            self.cfg = args[0]
            save_config(self.cfg)
            self.alerts.update_settings(self.cfg["alerts"])
            self.emit({"t": "task", "key": "save_config", "ok": True, "message": "Saved"})
        elif name == "shutdown":
            self._stop.set()

    # --- OBS ------------------------------------------------------------------
    def _obs_hosts(self) -> list[str]:
        """Candidate OBS hosts from the config; a comma-separated list is allowed."""
        raw = str(self.cfg.get("obs", {}).get("host", "") or "")
        hosts = [h.strip() for h in raw.split(",") if h.strip()]
        return hosts or ["localhost"]

    def _connect_any_obs(self) -> dict:
        """Connect to the first candidate host that answers."""
        obs_cfg = self.cfg["obs"]
        last_exc: Exception | None = None
        for host in self._obs_hosts():
            try:
                return self.obs.connect(host, obs_cfg["port"], obs_cfg["password"])
            except Exception as exc:
                last_exc = exc
        raise last_exc if last_exc is not None else ObsError("No OBS host configured")

    def _auto_connect(self) -> None:
        try:
            info = self._connect_any_obs()
            self.emit({"t": "obs_conn", "connected": True, "info": info})
            self.log(f"Connected to OBS {info['obs_version']}")
            self._poll_obs_sources(force=True)
        except Exception as exc:
            self.emit({"t": "obs_conn", "connected": False})
            self.log(f"OBS auto-connect failed: {exc}", "error")

    def _cmd_connect_obs(self, host: str, port: int, password: str) -> None:
        self.obs.disconnect()
        hosts = [h.strip() for h in str(host or "").split(",") if h.strip()] or ["localhost"]
        last_exc: Exception | None = None
        for candidate in hosts:
            try:
                info = self.obs.connect(candidate, int(port), password)
            except Exception as exc:
                last_exc = exc
                continue
            self.cfg["obs"] = {"host": host, "port": int(port), "password": password}
            save_config(self.cfg)
            self.emit({"t": "obs_conn", "connected": True, "info": info})
            self.log(f"Connected to OBS {info['obs_version']}")
            self._poll_obs_sources(force=True)
            return
        self.emit({"t": "obs_conn", "connected": False})
        raise last_exc if last_exc is not None else ObsError("No OBS host configured")

    def _poll_obs_status(self) -> None:
        if not self.obs.connected:
            return
        try:
            status = self.obs.status()
        except (ObsError, Exception) as exc:
            self.obs.disconnect()
            self.log(f"OBS connection lost: {exc} — trying candidate hosts", "error")
            try:
                info = self._connect_any_obs()
            except Exception as retry_exc:
                self.emit({"t": "obs_conn", "connected": False})
                self.log(f"OBS reconnect failed: {retry_exc}", "error")
                return
            self.emit({"t": "obs_conn", "connected": True, "info": info})
            self.log(f"Reconnected to OBS {info['obs_version']}")
            return
        self._last_status = status
        self.emit({"t": "obs_status", "data": status})
        for alert in self.alerts.evaluate(status, self._last_video):
            self.emit({"t": "alert", "data": alert})

        streaming_now = bool(status.get("streaming"))
        if self._prev_streaming and not streaming_now:
            self.ai_enabled = False
            self.emit({"t": "ai_status", "running": False})
            if self._ai_ready() and self.cfg.get("ai", {}).get("auto_report", False):
                self.log("Stream ended — generating AI report…")
                self._run_ai(live=False)
        self._prev_streaming = streaming_now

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
            for it in items:
                self.chat_log.append(f"{it['author']}: {it['message']}")
            del self.chat_log[:-60]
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

    # --- AI coach -------------------------------------------------------------
    def _ai_ready(self) -> bool:
        return self._ai_client().ready

    def _ai_client(self) -> AICoach:
        cfg = self.cfg.get("ai", {})
        provider = (cfg.get("provider") or "gemini").strip().lower()
        api_key = (cfg.get("api_key") or os.environ.get("GEMINI_API_KEY", "")).strip()
        default_model = "llama3.1" if provider == "ollama" else "gemini-3.8-flash"
        model = (cfg.get("model") or default_model).strip()
        base_url = (cfg.get("base_url") or "").strip()
        if (
            self.ai is None
            or self._ai_key != api_key
            or self._ai_model != model
            or self._ai_provider != provider
            or self._ai_base_url != base_url
        ):
            self.ai = AICoach(api_key, model, provider=provider, base_url=base_url)
            self._ai_key = api_key
            self._ai_model = model
            self._ai_provider = provider
            self._ai_base_url = base_url
        return self.ai

    def _cmd_ai_apply(self, settings: dict) -> None:
        self.cfg["ai"] = dict(settings or {})
        save_config(self.cfg)
        self.ai = None
        self._ai_key = None
        self._ai_model = None
        self._ai_provider = None
        self._ai_base_url = None
        self.emit({"t": "task", "key": "ai_apply_settings", "ok": True, "message": "AI settings saved"})

    def _cmd_ai_start(self) -> None:
        if not self._ai_ready():
            self.log("AI assistant is not configured (check the AI Coach tab).", "error")
            return
        self.ai_enabled = True
        self._last_ai = 0.0
        self.emit({"t": "ai_status", "running": True})
        self.log("AI live coaching started")

    def _run_ai(self, live: bool = True) -> None:
        try:
            result = self._ai_client().analyze(
                self._last_status, self._last_video, self.chat_log, report=not live
            )
        except Exception as exc:
            self.log(f"AI: {exc}", "error")
            self.ai_enabled = False
            self.emit({"t": "ai_status", "running": False})
            return

        guidance = result.get("guidance", [])
        comments = result.get("comments", [])
        self.emit({"t": "ai_guidance", "data": {"live": live, "guidance": guidance}})
        self.log("AI report ready" if not live else "AI live guidance updated")

        ai_cfg = self.cfg.get("ai", {})
        if not ai_cfg.get("post_to_chat", True) or not self.chat_id or not comments:
            return
        prefix = ai_cfg.get("comment_prefix", "[AI] ")
        for comment in comments[:3]:
            text = (prefix + comment)[:200]
            try:
                self._ensure_yt().send_chat(self.chat_id, text)
                self.emit({"t": "ai_comment", "data": {"text": comment, "posted": True}})
                time.sleep(0.5)
            except Exception as exc:
                self.emit({"t": "ai_comment", "data": {"text": comment, "posted": False, "error": str(exc)}})

    # --- TEN Agent (media) + Agora tokens (security) --------------------------
    def _ten_client(self) -> TenAgentClient:
        url = self.cfg.get("ten", {}).get("server_url") or "http://localhost:8080"
        if self.ten is None or self.ten.base_url != url.rstrip("/"):
            self.ten = TenAgentClient(url)
        return self.ten

    def _cmd_ten_apply(self, settings: dict) -> None:
        self.cfg["ten"] = dict(settings or {})
        save_config(self.cfg)
        self.ten = None
        self.emit({"t": "task", "key": "ten_apply_settings", "ok": True, "message": "TEN settings saved"})

    def _cmd_ten_start(self) -> None:
        cfg = self.cfg.get("ten", {})
        channel = (cfg.get("channel_name") or "").strip()
        if not channel:
            self.log("TEN: set a channel name first.", "error")
            return

        # Security: mint an Agora RTC token for the channel before joining.
        try:
            token = build_rtc_token(
                cfg.get("agora_app_id", ""),
                cfg.get("agora_app_certificate", ""),
                channel,
                int(cfg.get("user_uid", 0) or 0),
                int(cfg.get("token_expire_sec", 3600) or 3600),
            )
            self.emit({"t": "ten_token", "data": {"channel": channel, "token": token}})
            self.log(f"Agora RTC token minted for '{channel}'")
        except TenError as exc:
            self.log(f"TEN token: {exc}", "error")

        # Media: launch the agent on the channel.
        try:
            response = self._ten_client().start(
                channel,
                int(cfg.get("user_uid", 0) or 0),
                cfg.get("graph_name", ""),
                bot_uid=int(cfg.get("bot_uid", 0) or 0),
                timeout=int(cfg.get("timeout", -1) or -1),
            )
        except TenError as exc:
            self.log(f"TEN start failed: {exc}", "error")
            self.emit({"t": "ten_status", "active": False})
            return
        self.ten_active = channel
        self._last_ten_ping = time.time()
        self.emit({"t": "ten_status", "active": True, "channel": channel})
        self.log(f"TEN agent started on '{channel}': {response}")

    def _cmd_ten_stop(self) -> None:
        if not self.ten_active:
            self.log("TEN: no active agent.", "error")
            return
        try:
            self._ten_client().stop(self.ten_active)
        except TenError as exc:
            self.log(f"TEN stop failed: {exc}", "error")
        self.log(f"TEN agent stopped on '{self.ten_active}'")
        self.ten_active = None
        self.emit({"t": "ten_status", "active": False})

    def _cmd_ten_ping(self) -> None:
        if not self.ten_active:
            self.log("TEN: no active agent to ping.", "error")
            return
        try:
            self._ten_client().ping(self.ten_active)
            self._last_ten_ping = time.time()
            self.log(f"TEN ping ok on '{self.ten_active}'")
        except TenError as exc:
            self.log(f"TEN ping failed: {exc}", "error")
