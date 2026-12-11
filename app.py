"""Cutupe AI GUI: a CustomTkinter control panel for OBS + YouTube live streams."""

from __future__ import annotations

import queue
import time

import customtkinter as ctk

from alerts import play_alert_sound
from config import CLIENT_SECRET_PATH, load_config, save_config
from service import Service

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

MAX_CHAT_ROWS = 150


class CutupeApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Cutupe AI — YouTube x OBS Control")
        self.geometry("1180x760")
        self.minsize(1000, 680)

        self.service = Service()
        self.service.start()
        self.cfg = load_config()

        self.obs_connected = False
        self.streaming = False
        self.recording = False
        self.chat_rows: dict[str, ctk.CTkFrame] = {}

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._drain_events)

    # ------------------------------------------------------------------ UI ---
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, corner_radius=0, height=56)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            header, text="CUTUPE AI", font=ctk.CTkFont(size=20, weight="bold")
        ).grid(row=0, column=0, padx=16, pady=10)
        self.lbl_conn = ctk.CTkLabel(header, text="OBS: disconnected", text_color="#e06666")
        self.lbl_conn.grid(row=0, column=2, padx=16)

        self.tabs = ctk.CTkTabview(self)
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=10, pady=(4, 4))
        for name in ("Dashboard", "Scenes", "YouTube", "Chat", "Alerts", "AI Coach", "TEN", "Settings"):
            self.tabs.add(name)

        self._build_dashboard(self.tabs.tab("Dashboard"))
        self._build_scenes(self.tabs.tab("Scenes"))
        self._build_youtube(self.tabs.tab("YouTube"))
        self._build_chat(self.tabs.tab("Chat"))
        self._build_alerts(self.tabs.tab("Alerts"))
        self._build_ai(self.tabs.tab("AI Coach"))
        self._build_ten(self.tabs.tab("TEN"))
        self._build_settings(self.tabs.tab("Settings"))

        self.lbl_status = ctk.CTkLabel(self, text="Starting…", anchor="w", text_color="#9aa0a6")
        self.lbl_status.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))

    def _build_dashboard(self, root) -> None:
        root.grid_columnconfigure((0, 1, 2, 3), weight=1)

        btns = ctk.CTkFrame(root, fg_color="transparent")
        btns.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(6, 12))
        for i, (text, cmd) in enumerate(
            (
                ("START STREAM", lambda: self.send("start_stream")),
                ("STOP STREAM", lambda: self.send("stop_stream")),
                ("START REC", lambda: self.send("start_record")),
                ("STOP REC", lambda: self.send("stop_record")),
            )
        ):
            ctk.CTkButton(btns, text=text, command=cmd, width=150, height=44).grid(
                row=0, column=i, padx=6
            )

        self.metrics = {}
        specs = [
            ("bitrate_kbps", "Bitrate", lambda v: f"{v:,.0f} kbps"),
            ("dropped_pct", "Dropped frames", lambda v: f"{v:.2f} %"),
            ("fps", "FPS", lambda v: f"{v:.1f}"),
            ("cpu", "CPU", lambda v: f"{v:.1f} %"),
            ("congestion", "Congestion", lambda v: f"{v:.0%}"),
            ("duration_sec", "Uptime", lambda v: time.strftime("%H:%M:%S", time.gmtime(v))),
            ("memory_mb", "Memory", lambda v: f"{v:,.0f} MB"),
            ("viewers", "Viewers", lambda v: f"{v:,}" if v is not None else "—"),
        ]
        for idx, (key, label, fmt) in enumerate(specs):
            card = ctk.CTkFrame(root)
            card.grid(row=1 + idx // 4, column=idx % 4, padx=8, pady=8, sticky="nsew")
            ctk.CTkLabel(card, text=label, text_color="#9aa0a6").pack(padx=16, pady=(12, 0))
            value = ctk.CTkLabel(card, text="—", font=ctk.CTkFont(size=24, weight="bold"))
            value.pack(padx=16, pady=(0, 12))
            self.metrics[key] = (value, fmt)

    def _build_scenes(self, root) -> None:
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(root, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=8)
        ctk.CTkLabel(top, text="Scene:").pack(side="left", padx=(0, 8))
        self.scene_menu = ctk.CTkOptionMenu(top, values=["—"], command=self._on_scene_pick)
        self.scene_menu.pack(side="left")

        self.sources_frame = ctk.CTkScrollableFrame(root, label_text="Audio inputs")
        self.sources_frame.grid(row=1, column=0, sticky="nsew", pady=8)
        self.sources_frame.grid_columnconfigure(0, weight=1)

    def _build_youtube(self, root) -> None:
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(2, weight=1)

        bar = ctk.CTkFrame(root, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=8)
        ctk.CTkButton(bar, text="Authenticate", width=130, command=lambda: self.send("auth_youtube")).pack(side="left", padx=4)
        ctk.CTkButton(bar, text="Find live video", width=130, command=lambda: self.send("find_live")).pack(side="left", padx=4)
        self.entry_video = ctk.CTkEntry(bar, placeholder_text="video id / URL", width=320)
        self.entry_video.pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Load", width=80, command=self._load_video_id).pack(side="left")
        self.lbl_channel = ctk.CTkLabel(bar, text="channel: —", text_color="#9aa0a6")
        self.lbl_channel.pack(side="right", padx=8)

        ctk.CTkLabel(root, text="Title").grid(row=1, column=0, sticky="e", padx=8, pady=4)
        self.entry_title = ctk.CTkEntry(root)
        self.entry_title.grid(row=1, column=1, sticky="ew", padx=8, pady=4)

        ctk.CTkLabel(root, text="Description").grid(row=2, column=0, sticky="ne", padx=8, pady=4)
        self.box_desc = ctk.CTkTextbox(root, height=160)
        self.box_desc.grid(row=2, column=1, sticky="nsew", padx=8, pady=4)

        ctk.CTkLabel(root, text="Tags (comma separated)").grid(row=3, column=0, sticky="e", padx=8, pady=4)
        self.entry_tags = ctk.CTkEntry(root)
        self.entry_tags.grid(row=3, column=1, sticky="ew", padx=8, pady=4)

        ctk.CTkLabel(root, text="Category").grid(row=4, column=0, sticky="e", padx=8, pady=4)
        self.cat_menu = ctk.CTkOptionMenu(root, values=["—"])
        self.cat_menu.grid(row=4, column=1, sticky="w", padx=8, pady=4)

        ctk.CTkButton(root, text="Save metadata", command=self._save_video).grid(
            row=5, column=1, sticky="e", padx=8, pady=10
        )
        self._cat_ids: dict[str, str] = {}

    def _build_chat(self, root) -> None:
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(0, weight=1)

        self.chat_feed = ctk.CTkScrollableFrame(root, label_text="Live chat")
        self.chat_feed.grid(row=0, column=0, sticky="nsew", pady=(4, 6))
        self.chat_feed.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(root, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.entry_chat = ctk.CTkEntry(bar, placeholder_text="Send a message as the channel…")
        self.entry_chat.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entry_chat.bind("<Return>", lambda _e: self._send_chat())
        ctk.CTkButton(bar, text="Send", width=90, command=self._send_chat).grid(row=0, column=1)

    def _build_alerts(self, root) -> None:
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(0, weight=1)

        cfg = self.cfg["alerts"]
        form = ctk.CTkFrame(root)
        form.grid(row=0, column=0, sticky="nw", padx=(0, 10), pady=4)
        self.alert_entries = {}
        fields = [
            ("min_bitrate_kbps", "Min bitrate (kbps)"),
            ("max_dropped_pct", "Max dropped (%)"),
            ("min_viewers", "Min viewers"),
            ("max_congestion", "Max congestion (0-1)"),
            ("cooldown_sec", "Cooldown (s)"),
        ]
        for i, (key, label) in enumerate(fields):
            ctk.CTkLabel(form, text=label).grid(row=i, column=0, sticky="e", padx=8, pady=6)
            entry = ctk.CTkEntry(form, width=120)
            entry.insert(0, str(cfg.get(key, "")))
            entry.grid(row=i, column=1, sticky="w", padx=8, pady=6)
            self.alert_entries[key] = entry
        self.alert_sound = ctk.BooleanVar(value=bool(cfg.get("sound", True)))
        ctk.CTkSwitch(form, text="Sound on alert", variable=self.alert_sound).grid(
            row=len(fields), column=0, columnspan=2, padx=8, pady=8
        )
        ctk.CTkButton(form, text="Apply", command=self._apply_alerts).grid(
            row=len(fields) + 1, column=0, columnspan=2, pady=8
        )

        self.alert_log = ctk.CTkTextbox(root, state="disabled")
        self.alert_log.grid(row=0, column=1, sticky="nsew", pady=4)

    def _build_ai(self, root) -> None:
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(0, weight=1)
        cfg = self.cfg.get("ai", {})

        form = ctk.CTkFrame(root)
        form.grid(row=0, column=0, sticky="nw", padx=(0, 10), pady=4)

        self.ai_enabled = ctk.BooleanVar(value=bool(cfg.get("enabled", False)))
        ctk.CTkSwitch(form, text="Enable AI assistant", variable=self.ai_enabled).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=8, pady=8
        )

        ctk.CTkLabel(form, text="Provider").grid(row=1, column=0, sticky="e", padx=8, pady=6)
        self.ai_provider = ctk.CTkSegmentedButton(form, values=["Gemini", "Ollama"])
        self.ai_provider.set(
            "Ollama" if (cfg.get("provider") or "gemini").lower() == "ollama" else "Gemini"
        )
        self.ai_provider.grid(row=1, column=1, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(form, text="Gemini API key").grid(row=2, column=0, sticky="e", padx=8, pady=6)
        self.ai_key = ctk.CTkEntry(form, width=220, show="•")
        self.ai_key.insert(0, cfg.get("api_key", ""))
        self.ai_key.grid(row=2, column=1, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(form, text="Ollama base URL").grid(row=3, column=0, sticky="e", padx=8, pady=6)
        self.ai_base_url = ctk.CTkEntry(form, width=220)
        self.ai_base_url.insert(0, cfg.get("base_url", "http://localhost:11434"))
        self.ai_base_url.grid(row=3, column=1, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(form, text="Model").grid(row=4, column=0, sticky="e", padx=8, pady=6)
        self.ai_model = ctk.CTkEntry(form, width=220)
        self.ai_model.insert(0, cfg.get("model", "gemini-3.8-flash"))
        self.ai_model.grid(row=4, column=1, sticky="w", padx=8, pady=6)

        ctk.CTkLabel(form, text="Live interval (s)").grid(row=5, column=0, sticky="e", padx=8, pady=6)
        self.ai_interval = ctk.CTkEntry(form, width=220)
        self.ai_interval.insert(0, str(cfg.get("live_interval_sec", 180)))
        self.ai_interval.grid(row=5, column=1, sticky="w", padx=8, pady=6)

        self.ai_post = ctk.BooleanVar(value=bool(cfg.get("post_to_chat", True)))
        ctk.CTkSwitch(form, text="Post AI comments to live chat", variable=self.ai_post).grid(
            row=6, column=0, columnspan=2, sticky="w", padx=8, pady=6
        )
        self.ai_auto = ctk.BooleanVar(value=bool(cfg.get("auto_report", True)))
        ctk.CTkSwitch(form, text="Auto report when stream ends", variable=self.ai_auto).grid(
            row=7, column=0, columnspan=2, sticky="w", padx=8, pady=6
        )

        ctk.CTkButton(form, text="Apply settings", command=self._apply_ai).grid(
            row=8, column=0, columnspan=2, pady=(10, 4)
        )
        btns = ctk.CTkFrame(form, fg_color="transparent")
        btns.grid(row=9, column=0, columnspan=2, pady=4)
        ctk.CTkButton(btns, text="Start", width=90, command=lambda: self.send("ai_start")).grid(row=0, column=0, padx=3)
        ctk.CTkButton(btns, text="Stop", width=90, command=lambda: self.send("ai_stop")).grid(row=0, column=1, padx=3)
        ctk.CTkButton(btns, text="Report", width=90, command=lambda: self.send("ai_report")).grid(row=0, column=2, padx=3)
        ctk.CTkLabel(
            form,
            text="Gemini key also read from GEMINI_API_KEY env var. Ollama runs locally — no key needed.",
            text_color="#9aa0a6",
            justify="left",
            wraplength=300,
        ).grid(row=10, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 0))

        right = ctk.CTkFrame(root, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", pady=4)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=3)
        right.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(right, text="Guidance / report", anchor="w").grid(row=0, column=0, sticky="ew")
        self.ai_log = ctk.CTkTextbox(right, state="disabled")
        self.ai_log.grid(row=1, column=0, sticky="nsew", pady=(2, 8))
        ctk.CTkLabel(right, text="Posted comments", anchor="w").grid(row=2, column=0, sticky="ew")
        self.ai_comments = ctk.CTkTextbox(right, state="disabled", height=120)
        self.ai_comments.grid(row=3, column=0, sticky="nsew", pady=(2, 0))

    def _build_ten(self, root) -> None:
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(0, weight=1)
        cfg = self.cfg.get("ten", {})

        form = ctk.CTkFrame(root)
        form.grid(row=0, column=0, sticky="nw", padx=(0, 10), pady=4)

        fields = [
            ("server_url", "TEN server URL", str(cfg.get("server_url", "http://localhost:8080")), None),
            ("graph_name", "Graph name", cfg.get("graph_name", "va_openai_azure"), None),
            ("channel_name", "RTC channel", cfg.get("channel_name", ""), None),
            ("user_uid", "User UID", str(cfg.get("user_uid", 0)), None),
            ("bot_uid", "Bot UID", str(cfg.get("bot_uid", 0)), None),
            ("timeout", "Timeout (s, -1 = none)", str(cfg.get("timeout", -1)), None),
            ("agora_app_id", "Agora App ID", cfg.get("agora_app_id", ""), None),
            ("agora_app_certificate", "Agora App Certificate", cfg.get("agora_app_certificate", ""), "•"),
            ("token_expire_sec", "Token expiry (s)", str(cfg.get("token_expire_sec", 3600)), None),
        ]
        self.ten_entries = {}
        for i, (key, label, value, show) in enumerate(fields):
            ctk.CTkLabel(form, text=label).grid(row=i, column=0, sticky="e", padx=8, pady=6)
            entry = ctk.CTkEntry(form, width=240, show=show)
            entry.insert(0, value)
            entry.grid(row=i, column=1, sticky="w", padx=8, pady=6)
            self.ten_entries[key] = entry

        ctk.CTkButton(form, text="Apply settings", command=self._apply_ten).grid(
            row=len(fields), column=0, columnspan=2, pady=(10, 4)
        )
        btns = ctk.CTkFrame(form, fg_color="transparent")
        btns.grid(row=len(fields) + 1, column=0, columnspan=2, pady=4)
        ctk.CTkButton(btns, text="Start agent", width=100, command=lambda: self.send("ten_start")).grid(row=0, column=0, padx=3)
        ctk.CTkButton(btns, text="Stop", width=80, command=lambda: self.send("ten_stop")).grid(row=0, column=1, padx=3)
        ctk.CTkButton(btns, text="Ping", width=80, command=lambda: self.send("ten_ping")).grid(row=0, column=2, padx=3)
        ctk.CTkLabel(
            form,
            text="Needs a local TEN Agent server (default :8080).\nPaste your Agora App ID + Certificate for token security.",
            text_color="#9aa0a6",
            justify="left",
        ).grid(row=len(fields) + 2, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 0))

        right = ctk.CTkFrame(root, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", pady=4)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=3)
        right.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(right, text="Agent log", anchor="w").grid(row=0, column=0, sticky="ew")
        self.ten_log = ctk.CTkTextbox(right, state="disabled")
        self.ten_log.grid(row=1, column=0, sticky="nsew", pady=(2, 8))
        ctk.CTkLabel(right, text="Last Agora RTC token", anchor="w").grid(row=2, column=0, sticky="ew")
        self.ten_token = ctk.CTkTextbox(right, state="disabled", height=120)
        self.ten_token.grid(row=3, column=0, sticky="nsew", pady=(2, 0))

    def _build_settings(self, root) -> None:
        root.grid_columnconfigure(1, weight=1)
        obs = self.cfg["obs"]

        ctk.CTkLabel(root, text="OBS WebSocket", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 4)
        )
        self.set_host = self._labeled_entry(root, 1, "Host", obs.get("host", "localhost"))
        self.set_port = self._labeled_entry(root, 2, "Port", str(obs.get("port", 4455)))
        self.set_pass = self._labeled_entry(root, 3, "Password", obs.get("password", ""), show="•")
        ctk.CTkButton(root, text="Connect OBS", command=self._connect_obs).grid(
            row=4, column=1, sticky="w", padx=8, pady=6
        )

        ctk.CTkLabel(root, text="YouTube", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=5, column=0, columnspan=2, sticky="w", padx=8, pady=(14, 4)
        )
        self.set_region = self._labeled_entry(root, 6, "Region code", self.cfg["youtube"].get("region_code", "US"))
        ctk.CTkLabel(
            root,
            text=f"OAuth client secrets must live at:\n{CLIENT_SECRET_PATH}",
            justify="left",
            text_color="#9aa0a6",
        ).grid(row=7, column=1, sticky="w", padx=8, pady=4)

        ctk.CTkButton(root, text="Save settings", command=self._save_settings).grid(
            row=8, column=1, sticky="w", padx=8, pady=14
        )

    def _labeled_entry(self, root, row, label, value, show=None) -> ctk.CTkEntry:
        ctk.CTkLabel(root, text=label).grid(row=row, column=0, sticky="e", padx=8, pady=6)
        entry = ctk.CTkEntry(root, show=show)
        entry.insert(0, value)
        entry.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        return entry

    # -------------------------------------------------------------- actions ---
    def send(self, name, *args) -> None:
        self.service.cmds.put((name,) + args)

    def _on_scene_pick(self, name) -> None:
        if name and name != "—":
            self.send("set_scene", name)

    def _load_video_id(self) -> None:
        raw = self.entry_video.get().strip()
        if not raw:
            return
        self.send("set_video", self._extract_video_id(raw))

    @staticmethod
    def _extract_video_id(raw: str) -> str:
        if "v=" in raw:
            return raw.split("v=")[1].split("&")[0]
        if "youtu.be/" in raw:
            return raw.split("youtu.be/")[1].split("?")[0]
        return raw

    def _save_video(self) -> None:
        cat_title = self.cat_menu.get()
        fields = {
            "title": self.entry_title.get(),
            "description": self.box_desc.get("1.0", "end").strip(),
            "tags": self.entry_tags.get().split(","),
            "category_id": self._cat_ids.get(cat_title, ""),
        }
        self.send("update_video", fields)

    def _send_chat(self) -> None:
        text = self.entry_chat.get().strip()
        if text:
            self.send("send_chat", text)
            self.entry_chat.delete(0, "end")

    def _apply_alerts(self) -> None:
        def num(key, cast):
            try:
                return cast(self.alert_entries[key].get())
            except ValueError:
                return self.cfg["alerts"].get(key)

        self.cfg["alerts"] = {
            "min_bitrate_kbps": num("min_bitrate_kbps", float),
            "max_dropped_pct": num("max_dropped_pct", float),
            "min_viewers": num("min_viewers", int),
            "max_congestion": num("max_congestion", float),
            "cooldown_sec": num("cooldown_sec", float),
            "sound": bool(self.alert_sound.get()),
        }
        save_config(self.cfg)
        self.send("update_alert_settings", self.cfg["alerts"])
        self._log("Alert settings applied")

    def _apply_ai(self) -> None:
        try:
            interval = int(self.ai_interval.get())
        except ValueError:
            interval = 180
        provider = "ollama" if self.ai_provider.get() == "Ollama" else "gemini"
        default_model = "llama3.1" if provider == "ollama" else "gemini-3.8-flash"
        self.cfg["ai"] = {
            "enabled": bool(self.ai_enabled.get()),
            "provider": provider,
            "api_key": self.ai_key.get().strip(),
            "base_url": self.ai_base_url.get().strip(),
            "model": self.ai_model.get().strip() or default_model,
            "live_interval_sec": interval,
            "post_to_chat": bool(self.ai_post.get()),
            "auto_report": bool(self.ai_auto.get()),
            "comment_prefix": self.cfg.get("ai", {}).get("comment_prefix", "[AI] "),
        }
        save_config(self.cfg)
        self.send("ai_apply_settings", self.cfg["ai"])
        self._log("AI settings applied")

    def _apply_ten(self) -> None:
        def text(key):
            return self.ten_entries[key].get().strip()

        def number(key, cast, default):
            try:
                return cast(text(key))
            except ValueError:
                return default

        self.cfg["ten"] = {
            "server_url": text("server_url") or "http://localhost:8080",
            "graph_name": text("graph_name"),
            "channel_name": text("channel_name"),
            "user_uid": number("user_uid", int, 0),
            "bot_uid": number("bot_uid", int, 0),
            "timeout": number("timeout", int, -1),
            "agora_app_id": text("agora_app_id"),
            "agora_app_certificate": text("agora_app_certificate"),
            "token_expire_sec": number("token_expire_sec", int, 3600),
            "enabled": True,
        }
        save_config(self.cfg)
        self.send("ten_apply_settings", self.cfg["ten"])
        self._log("TEN settings applied")

    def _connect_obs(self) -> None:
        try:
            port = int(self.set_port.get())
        except ValueError:
            self._log("OBS port must be a number", "error")
            return
        self.send("connect_obs", self.set_host.get(), port, self.set_pass.get())

    def _save_settings(self) -> None:
        self.cfg["obs"] = {
            "host": self.set_host.get(),
            "port": int(self.set_port.get() or 4455),
            "password": self.set_pass.get(),
        }
        self.cfg["youtube"]["region_code"] = self.set_region.get() or "US"
        self.send("save_config", self.cfg)

    def _on_close(self) -> None:
        self.send("shutdown")
        self.after(150, self.destroy)

    # ----------------------------------------------------------- rendering ---
    def _log(self, msg: str, level: str = "info") -> None:
        self.lbl_status.configure(text=msg, text_color="#e06666" if level == "error" else "#9aa0a6")

    def _append_alert(self, alert: dict) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {alert['msg']}\n"
        self.alert_log.configure(state="normal")
        self.alert_log.insert("end", line)
        self.alert_log.see("end")
        self.alert_log.configure(state="disabled")
        if self.cfg["alerts"].get("sound", True):
            play_alert_sound()

    @staticmethod
    def _ai_write(box, text: str) -> None:
        box.configure(state="normal")
        box.insert("end", text)
        box.see("end")
        box.configure(state="disabled")

    def _set_scenes(self, data: dict) -> None:
        scenes = data.get("scenes", []) or ["—"]
        self.scene_menu.configure(values=scenes)
        current = data.get("current")
        if current:
            self.scene_menu.set(current)

    def _set_inputs(self, inputs: list) -> None:
        for child in self.sources_frame.winfo_children():
            child.destroy()
        for row, item in enumerate(inputs):
            if item.get("muted") is None:
                continue
            var = ctk.BooleanVar(value=item["muted"])
            name = item["name"]
            ctk.CTkSwitch(
                self.sources_frame,
                text=name,
                variable=var,
                command=lambda n=name, v=var: self.send("set_mute", n, bool(v.get())),
            ).grid(row=row, column=0, sticky="w", padx=8, pady=4)

    def _set_video(self, data: dict) -> None:
        self.entry_title.delete(0, "end")
        self.entry_title.insert(0, data.get("title", ""))
        self.box_desc.delete("1.0", "end")
        self.box_desc.insert("1.0", data.get("description", ""))
        self.entry_tags.delete(0, "end")
        self.entry_tags.insert(0, ", ".join(data.get("tags", [])))
        cat = data.get("category_id", "")
        for title, cid in self._cat_ids.items():
            if cid == cat:
                self.cat_menu.set(title)
                break
        self.metrics["viewers"][0].configure(
            text=f"{data['viewers']:,}" if data.get("viewers") is not None else "—"
        )

    def _set_categories(self, categories: list) -> None:
        self._cat_ids = {c["title"]: c["id"] for c in categories}
        titles = list(self._cat_ids.keys()) or ["—"]
        self.cat_menu.configure(values=titles)

    def _add_chat_row(self, item: dict) -> None:
        msg_id = item.get("id") or f"m{time.time()}"
        row = ctk.CTkFrame(self.chat_feed, fg_color="#2b2b2b", corner_radius=6)
        row.grid(sticky="ew", padx=4, pady=2)
        row.grid_columnconfigure(0, weight=1)
        tag = " (mod)" if item.get("is_mod") else " (owner)" if item.get("is_owner") else ""
        text = f"{item.get('author', '?')}{tag}: {item.get('message', '')}"
        ctk.CTkLabel(row, text=text, anchor="w", wraplength=760, justify="left").grid(
            row=0, column=0, sticky="ew", padx=8, pady=4
        )
        ctk.CTkButton(row, text="Delete", width=58, height=24,
                      command=lambda: self.send("delete_chat", item.get("id"))).grid(row=0, column=1, padx=2, pady=2)
        ctk.CTkButton(row, text="Timeout", width=64, height=24,
                      command=lambda c=item.get("channel_id"): self.send("ban_user", c, 300)).grid(row=0, column=2, padx=2, pady=2)
        ctk.CTkButton(row, text="Ban", width=48, height=24, fg_color="#8b2c2c", hover_color="#a13a3a",
                      command=lambda c=item.get("channel_id"): self.send("ban_user", c, 0)).grid(row=0, column=3, padx=2, pady=2)
        self.chat_rows[msg_id] = row
        while len(self.chat_rows) > MAX_CHAT_ROWS:
            oldest_id = next(iter(self.chat_rows))
            self.chat_rows.pop(oldest_id).destroy()

    # --------------------------------------------------------- event pump ---
    def _drain_events(self) -> None:
        try:
            while True:
                event = self.service.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        self.after(80, self._drain_events)

    def _handle_event(self, event: dict) -> None:
        kind = event.get("t")
        if kind == "log":
            self._log(event.get("msg", ""), event.get("level", "info"))
        elif kind == "obs_conn":
            self.obs_connected = bool(event.get("connected"))
            self.lbl_conn.configure(
                text="OBS: connected" if self.obs_connected else "OBS: disconnected",
                text_color="#6cc070" if self.obs_connected else "#e06666",
            )
        elif kind == "obs_status":
            self._update_metrics(event["data"])
        elif kind == "scenes":
            self._set_scenes(event["data"])
        elif kind == "inputs":
            self._set_inputs(event["data"])
        elif kind == "channel":
            self.lbl_channel.configure(text=f"channel: {event['data']['title']}")
        elif kind == "categories":
            self._set_categories(event["data"])
        elif kind == "video":
            self._set_video(event["data"])
        elif kind == "chat":
            for item in event["data"]:
                self._add_chat_row(item)
        elif kind == "chat_deleted":
            row = self.chat_rows.pop(event["data"]["id"], None)
            if row is not None:
                row.destroy()
        elif kind == "alert":
            self._append_alert(event["data"])
        elif kind == "ai_status":
            state = "running" if event.get("running") else "stopped"
            self._ai_write(self.ai_log, f"[{time.strftime('%H:%M:%S')}] AI assistant {state}\n")
        elif kind == "ai_guidance":
            data = event["data"]
            header = "=== LIVE GUIDANCE ===" if data.get("live") else "=== END-OF-STREAM REPORT ==="
            self._ai_write(self.ai_log, f"\n{header}  {time.strftime('%H:%M:%S')}\n")
            for point in data.get("guidance", []):
                self._ai_write(self.ai_log, f"• {point}\n")
        elif kind == "ai_comment":
            data = event["data"]
            tag = "posted" if data.get("posted") else f"failed: {data.get('error', '')}"
            self._ai_write(self.ai_comments, f"[{tag}] {data.get('text', '')}\n")
        elif kind == "ten_status":
            if event.get("active"):
                self._ai_write(self.ten_log, f"[{time.strftime('%H:%M:%S')}] agent active on '{event.get('channel', '')}'\n")
            else:
                self._ai_write(self.ten_log, f"[{time.strftime('%H:%M:%S')}] agent stopped\n")
        elif kind == "ten_token":
            data = event["data"]
            self.ten_token.delete("1.0", "end")
            self.ten_token.configure(state="normal")
            self.ten_token.insert("1.0", data.get("token", ""))
            self.ten_token.configure(state="disabled")
            self._ai_write(self.ten_log, f"[{time.strftime('%H:%M:%S')}] token minted for '{data.get('channel', '')}'\n")
        elif kind == "task":
            if event.get("ok"):
                self._log(event.get("message", "done"))
            else:
                self._log(event.get("error", "error"), "error")

    def _update_metrics(self, data: dict) -> None:
        self.streaming = data.get("streaming", False)
        self.recording = data.get("recording", False)
        for key, (label, fmt) in self.metrics.items():
            if key == "viewers":
                continue
            value = data.get(key)
            if value is None:
                continue
            try:
                label.configure(text=fmt(float(value)))
            except (TypeError, ValueError):
                label.configure(text="—")
