"""Client for a locally running TEN Agent server plus Agora RTC token helper.

TEN Agent exposes a small HTTP API that launches an agent process which joins an
Agora RTC channel (the "media" side of Cutupe AI). This module wraps that API:

    POST /start   launch an agent on a channel
    POST /stop    stop the agent
    POST /ping    keepalive so the agent does not time out

It also builds the Agora RTC access tokens (the "security" side) used to join a
channel safely, using the official ``agora_token_builder`` package.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid

ROLE_PUBLISHER = 1
ROLE_SUBSCRIBER = 2


class TenError(Exception):
    pass


class TenAgentClient:
    def __init__(self, base_url: str = "http://localhost:8080"):
        self.base_url = (base_url or "http://localhost:8080").rstrip("/")

    # -- plumbing --------------------------------------------------------------
    def _post(self, path: str, payload: dict) -> dict:
        url = f"{self.base_url}{path}"
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as resp:
                body = resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")
            raise TenError(f"TEN HTTP {exc.code}: {detail[:300]}") from exc
        except urllib.error.URLError as exc:
            raise TenError(f"Cannot reach TEN Agent at {self.base_url}: {exc.reason}") from exc
        try:
            return json.loads(body) if body.strip() else {}
        except json.JSONDecodeError:
            return {"raw": body}

    # -- agent management ------------------------------------------------------
    def start(
        self,
        channel_name: str,
        user_uid: int,
        graph_name: str,
        properties: dict | None = None,
        bot_uid: int | None = None,
        timeout: int = -1,
    ) -> dict:
        payload = {
            "request_id": str(uuid.uuid4()),
            "channel_name": channel_name,
            "user_uid": int(user_uid),
            "graph_name": graph_name,
            "timeout": int(timeout),
        }
        if bot_uid is not None:
            payload["bot_uid"] = int(bot_uid)
        if properties:
            payload["properties"] = properties
        return self._post("/start", payload)

    def stop(self, channel_name: str) -> dict:
        return self._post("/stop", {"request_id": str(uuid.uuid4()), "channel_name": channel_name})

    def ping(self, channel_name: str) -> dict:
        return self._post("/ping", {"request_id": str(uuid.uuid4()), "channel_name": channel_name})


def build_rtc_token(
    app_id: str,
    app_certificate: str,
    channel_name: str,
    uid: int,
    expire_sec: int = 3600,
    role: int = ROLE_PUBLISHER,
) -> str:
    """Build an Agora RTC access token for a channel/uid (security)."""
    if not app_id or not app_certificate:
        raise TenError("Agora App ID and App Certificate are required to build a token.")
    if not channel_name:
        raise TenError("A channel name is required to build a token.")
    try:
        from agora_token_builder import RtcTokenBuilder
    except ImportError as exc:
        raise TenError(
            "agora-token-builder is not installed. Run: pip install agora-token-builder"
        ) from exc

    expire_ts = int(time.time()) + int(expire_sec)
    return RtcTokenBuilder.buildTokenWithUid(
        app_id, app_certificate, channel_name, int(uid), int(role), expire_ts
    )
