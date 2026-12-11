"""AI-powered streaming coach for Cutupe AI.

Given a snapshot of the broadcast (OBS encoder health, YouTube live stats and
recent chat) this module asks an AI model to:
  * write short comments that can be posted into the YouTube live chat, and
  * produce detailed, actionable guidance on how the stream is going.

Two backends are supported: Google Gemini (cloud, Generative Language REST API)
and a local Ollama server. Both are called through ``urllib`` so the app needs
no extra SDK dependency. The provider is chosen in the config; Gemini reads its
API key from the config or the ``GEMINI_API_KEY`` environment variable.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
OLLAMA_BASE_URL = "http://localhost:11434"

SYSTEM_PROMPT = (
    "You are Cutupe AI, a live broadcast coach for a YouTube streamer. "
    "You receive a snapshot of the stream: OBS encoder health, audience stats "
    "and recent chat messages. "
    "Reply with ONLY a compact JSON object, with no markdown fences, shaped as:\n"
    '{"comments": ["short chat messages, max 120 chars each"], '
    '"guidance": ["detailed, actionable observations on how the stream is going"]}\n'
    "comments: 0-3 short messages addressed to the live chat (only when it helps). "
    "guidance: 2-6 detailed bullet points for the streamer covering technical "
    "health, audience engagement and concrete next actions. Keep a calm, "
    "professional tone and never invent data that is not in the snapshot."
)


class AIError(Exception):
    pass


def _extract_json(text: str) -> dict:
    """Parse a JSON object out of a model reply, tolerating code fences."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1] if text.count("```") >= 2 else text.strip("`")
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    text = text.strip().strip("`").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


class AICoach:
    def __init__(
        self,
        api_key: str,
        model: str = "",
        provider: str = "gemini",
        base_url: str = "",
    ):
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.provider = (provider or "gemini").strip().lower()
        self.base_url = (base_url or OLLAMA_BASE_URL).strip().rstrip("/")

    @property
    def ready(self) -> bool:
        """Ollama runs locally (no key); Gemini needs an API key."""
        if self.provider == "ollama":
            return bool(self.model)
        return bool(self.api_key)

    # -- prompt building -------------------------------------------------------
    def _build_prompt(self, obs_status, video, chat_lines, report: bool) -> str:
        lines: list[str] = []
        if report:
            lines.append(
                "TASK: Write a detailed end-of-stream report on how the broadcast "
                "went overall, then up to 2 short thank-you remarks for the chat."
            )
        else:
            lines.append("TASK: Give live guidance on how the stream is going right now.")

        lines.append("\nOBS / ENCODER HEALTH:")
        if obs_status:
            for key in (
                "streaming", "recording", "bitrate_kbps", "dropped_pct", "fps",
                "cpu", "memory_mb", "congestion", "duration_sec",
            ):
                if obs_status.get(key) is not None:
                    lines.append(f"  - {key}: {obs_status.get(key)}")
        else:
            lines.append("  - (no OBS data available)")

        lines.append("\nYOUTUBE / AUDIENCE:")
        if video:
            for key in ("title", "live", "viewers", "views", "likes"):
                if video.get(key) is not None:
                    lines.append(f"  - {key}: {video.get(key)}")
        else:
            lines.append("  - (no video data available)")

        lines.append("\nRECENT CHAT:")
        if chat_lines:
            for entry in chat_lines[-25:]:
                lines.append(f"  - {entry}")
        else:
            lines.append("  - (no recent chat)")

        return "\n".join(lines)

    # -- API call --------------------------------------------------------------
    def analyze(self, obs_status=None, video=None, chat_lines=None, report: bool = False) -> dict:
        if not self.ready:
            if self.provider == "ollama":
                raise AIError("Missing Ollama model name (AI Coach tab).")
            raise AIError(
                "Missing Gemini API key. Add it in the AI Coach tab or set GEMINI_API_KEY."
            )

        prompt = self._build_prompt(obs_status, video, chat_lines, report)
        if self.provider == "ollama":
            text = self._call_ollama(prompt)
        else:
            text = self._call_gemini(prompt)

        parsed = _extract_json(text)
        comments = [str(c).strip() for c in parsed.get("comments", []) if str(c).strip()]
        guidance = [str(g).strip() for g in parsed.get("guidance", []) if str(g).strip()]
        return {"comments": comments, "guidance": guidance}

    def _call_gemini(self, prompt: str) -> str:
        model = self.model or "gemini-3.8-flash"
        url = f"{API_ROOT}/{model}:generateContent?key={self.api_key}"
        body = {
            "contents": [{"role": "user", "parts": [{"text": SYSTEM_PROMPT + "\n\n" + prompt}]}],
            "generationConfig": {
                "temperature": 0.5,
                "responseMimeType": "application/json",
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")
            raise AIError(f"Gemini HTTP {exc.code}: {detail[:300]}") from exc
        except urllib.error.URLError as exc:
            raise AIError(f"Gemini network error: {exc.reason}") from exc

        try:
            return payload["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise AIError(f"Unexpected Gemini response: {json.dumps(payload)[:300]}") from exc

    def _call_ollama(self, prompt: str) -> str:
        model = self.model or "llama3.1"
        url = f"{self.base_url}/api/chat"
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.5},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")
            raise AIError(f"Ollama HTTP {exc.code}: {detail[:300]}") from exc
        except urllib.error.URLError as exc:
            raise AIError(f"Ollama network error: {exc.reason}") from exc

        try:
            return payload["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise AIError(f"Unexpected Ollama response: {json.dumps(payload)[:300]}") from exc
