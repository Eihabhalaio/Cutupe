"""YouTube Data API v3 wrapper: metadata, live chat and moderation."""

from __future__ import annotations

from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


class YouTubeError(Exception):
    pass


def authorize(client_secret_path, token_path, on_status=None):
    """Return valid OAuth credentials, running the browser flow if needed."""
    client_secret_path = Path(client_secret_path)
    token_path = Path(token_path)

    creds = None
    if token_path.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        except Exception:
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except Exception:
            creds = None

    if not client_secret_path.exists():
        raise YouTubeError(
            f"client_secret.json not found at {client_secret_path}. "
            "Download OAuth desktop credentials from Google Cloud Console."
        )

    if on_status:
        on_status("Opening browser for YouTube authorization...")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


class YouTubeClient:
    def __init__(self, creds):
        self.yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

    # --- channel / video discovery -------------------------------------------
    def get_my_channel(self) -> dict | None:
        resp = self.yt.channels().list(part="snippet,statistics", mine=True).execute()
        items = resp.get("items", [])
        if not items:
            return None
        item = items[0]
        return {
            "id": item["id"],
            "title": item["snippet"]["title"],
            "subscribers": int(item.get("statistics", {}).get("subscriberCount", 0) or 0),
        }

    def find_live_video(self, channel_id: str | None = None) -> dict | None:
        try:
            resp = (
                self.yt.liveBroadcasts()
                .list(part="id,snippet,status", mine=True, broadcastStatus="active", maxResults=5)
                .execute()
            )
            for item in resp.get("items", []):
                return {"video_id": item["id"], "title": item["snippet"]["title"]}
        except Exception:
            pass

        if channel_id:
            resp = (
                self.yt.search()
                .list(part="id,snippet", channelId=channel_id, eventType="live", type="video", maxResults=1)
                .execute()
            )
            items = resp.get("items", [])
            if items:
                return {"video_id": items[0]["id"]["videoId"], "title": items[0]["snippet"]["title"]}
        return None

    def get_video(self, video_id: str) -> dict:
        resp = (
            self.yt.videos()
            .list(part="snippet,statistics,liveStreamingDetails", id=video_id)
            .execute()
        )
        items = resp.get("items", [])
        if not items:
            raise YouTubeError(f"Video '{video_id}' not found")
        item = items[0]
        sn = item.get("snippet", {})
        st = item.get("statistics", {})
        ld = item.get("liveStreamingDetails", {})
        viewers = ld.get("concurrentViewers")
        return {
            "id": item["id"],
            "title": sn.get("title", ""),
            "description": sn.get("description", ""),
            "tags": sn.get("tags", []),
            "category_id": sn.get("categoryId", ""),
            "views": int(st.get("viewCount", 0) or 0),
            "likes": int(st.get("likeCount", 0) or 0),
            "viewers": int(viewers) if viewers is not None else None,
            "chat_id": ld.get("activeLiveChatId"),
            "started": ld.get("actualStartTime"),
            "live": sn.get("liveBroadcastContent", "none"),
        }

    def list_categories(self, region_code: str = "US") -> list[dict]:
        resp = (
            self.yt.videoCategories().list(part="snippet", regionCode=region_code).execute()
        )
        out = []
        for item in resp.get("items", []):
            if item.get("snippet", {}).get("assignable"):
                out.append({"id": item["id"], "title": item["snippet"]["title"]})
        return out

    def update_video(self, video_id: str, title: str, description: str, tags: list, category_id: str) -> None:
        snippet = {"title": title, "description": description, "categoryId": category_id}
        if tags:
            snippet["tags"] = tags
        self.yt.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()

    # --- live chat ------------------------------------------------------------
    def list_chat(self, live_chat_id: str, page_token: str | None = None) -> dict:
        return (
            self.yt.liveChatMessages()
            .list(
                liveChatId=live_chat_id,
                part="snippet,authorDetails",
                pageToken=page_token,
                maxResults=200,
            )
            .execute()
        )

    def send_chat(self, live_chat_id: str, text: str) -> dict:
        body = {
            "snippet": {
                "liveChatId": live_chat_id,
                "type": "textMessageEvent",
                "textMessageDetails": {"messageText": text},
            }
        }
        return self.yt.liveChatMessages().insert(part="snippet", body=body).execute()

    def delete_chat(self, message_id: str) -> None:
        self.yt.liveChatMessages().delete(id=message_id).execute()

    def ban_user(self, live_chat_id: str, channel_id: str, duration_seconds: int = 300) -> dict:
        snippet = {
            "liveChatId": live_chat_id,
            "bannedUserDetails": {"channelId": channel_id},
        }
        if duration_seconds:
            snippet["type"] = "temporary"
            snippet["banDurationSeconds"] = duration_seconds
        else:
            snippet["type"] = "permanent"
        return self.yt.liveChatBans().insert(part="snippet", body={"snippet": snippet}).execute()

    def unban_user(self, ban_id: str) -> None:
        self.yt.liveChatBans().delete(id=ban_id).execute()
