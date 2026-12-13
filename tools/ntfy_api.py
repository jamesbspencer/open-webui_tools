"""
title: ntfy Push Notifications
author: Open WebUI Community
version: 1.0.0
description: Native async ntfy HTTP API tool for sending push notifications, scheduling reminders, and reading recent messages with per-user topic and token isolation.
required_open_webui_version: 0.14.0
"""

import base64
import json
import re
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

TOPIC_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

PRIORITY_MAP = {
    "1": 1,
    "min": 1,
    "2": 2,
    "low": 2,
    "3": 3,
    "default": 3,
    "normal": 3,
    "4": 4,
    "high": 4,
    "5": 5,
    "max": 5,
    "urgent": 5,
}


class Tools:
    class Valves(BaseModel):
        NTFY_URL: str = Field(
            default="http://ntfy",
            description="Base URL of the ntfy server (e.g. https://ntfy.example.com or http://ntfy).",
        )
        DEFAULT_TOPIC: str = Field(
            default="",
            description="(Optional) Default ntfy topic when 'topic' is omitted.",
        )
        NTFY_TOKEN: str = Field(
            default="",
            description="(Optional) Fallback ntfy access token (tk_...) for Bearer authentication.",
        )
        NTFY_USERNAME: str = Field(
            default="",
            description="(Optional) Fallback ntfy username for Basic Auth (used when NTFY_TOKEN is blank).",
        )
        NTFY_PASSWORD: str = Field(
            default="",
            description="(Optional) Fallback ntfy password for Basic Auth (used when NTFY_TOKEN is blank).",
        )
        VERIFY_TLS: bool = Field(
            default=True,
            description="Verify TLS certificates for HTTPS connections (set False for self-signed certs).",
        )
        TIMEOUT_SECONDS: float = Field(
            default=10.0,
            description="HTTP request timeout in seconds.",
        )

    class UserValves(BaseModel):
        DEFAULT_TOPIC: str = Field(
            default="",
            description="(Optional) Per-user default ntfy topic override.",
        )
        NTFY_TOKEN: str = Field(
            default="",
            description="(Optional) Per-user ntfy access token (tk_...) override.",
        )
        NTFY_USERNAME: str = Field(
            default="",
            description="(Optional) Per-user ntfy Basic Auth username override.",
        )
        NTFY_PASSWORD: str = Field(
            default="",
            description="(Optional) Per-user ntfy Basic Auth password override.",
        )

    def __init__(self) -> None:
        self.valves = self.Valves()

    def _base_url(self) -> str:
        return self.valves.NTFY_URL.rstrip("/")

    def _resolve_topic(self, topic: str = "", __user__: Optional[dict] = None) -> str:
        candidate = (topic or "").strip()
        if not candidate:
            user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
            if user_valves is not None:
                candidate = (getattr(user_valves, "DEFAULT_TOPIC", "") or "").strip()
        if not candidate:
            candidate = (self.valves.DEFAULT_TOPIC or "").strip()

        if not candidate:
            raise ValueError(
                "A topic is required (pass 'topic' or set DEFAULT_TOPIC in Valves / UserValves)."
            )
        if not TOPIC_PATTERN.match(candidate):
            raise ValueError(
                f"Invalid topic '{candidate}'. Topics must be 1-64 characters containing only letters, digits, '-' or '_'."
            )
        return candidate

    def _auth_headers(self, __user__: Optional[dict] = None) -> Dict[str, str]:
        user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
        if user_valves is not None:
            u_token = (getattr(user_valves, "NTFY_TOKEN", "") or "").strip()
            if u_token:
                return {"Authorization": f"Bearer {u_token}"}
            u_user = (getattr(user_valves, "NTFY_USERNAME", "") or "").strip()
            u_pass = (getattr(user_valves, "NTFY_PASSWORD", "") or "").strip()
            if u_user and u_pass:
                encoded = base64.b64encode(f"{u_user}:{u_pass}".encode("utf-8")).decode("ascii")
                return {"Authorization": f"Basic {encoded}"}

        token = (self.valves.NTFY_TOKEN or "").strip()
        if token:
            return {"Authorization": f"Bearer {token}"}

        username = (self.valves.NTFY_USERNAME or "").strip()
        password = (self.valves.NTFY_PASSWORD or "").strip()
        if username and password:
            encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {encoded}"}

        return {}

    def _normalize_priority(self, priority: Any) -> int:
        key = str(priority if priority is not None else "default").strip().lower()
        if key not in PRIORITY_MAP:
            raise ValueError(
                f"Invalid priority '{priority}'. Use 1-5 or one of: min, low, default, high, urgent."
            )
        return PRIORITY_MAP[key]

    def _validate_click_url(self, click_url: str) -> str:
        url = (click_url or "").strip()
        if not url:
            return ""
        if not (url.startswith("http://") or url.startswith("https://")):
            raise ValueError("Invalid click_url: only http:// and https:// URLs are allowed.")
        return url

    def _clamp_limit(self, limit: int, default: int = 20, maximum: int = 100) -> int:
        try:
            val = int(limit)
        except (TypeError, ValueError):
            val = default
        return max(1, min(val, maximum))

    async def _emit(
        self,
        emitter: Optional[Callable],
        description: str,
        done: bool = False,
    ) -> None:
        if emitter:
            await emitter(
                {
                    "type": "status",
                    "data": {"description": description, "done": done},
                }
            )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url(),
            verify=self.valves.VERIFY_TLS,
            timeout=self.valves.TIMEOUT_SECONDS,
        )

    def _format_http_error(self, resp: httpx.Response) -> str:
        try:
            body = resp.json()
            msg = body.get("error") if isinstance(body, dict) else str(body)
        except Exception:
            msg = getattr(resp, "text", "") or f"HTTP {resp.status_code}"
        return json.dumps({"error": f"ntfy API error (HTTP {resp.status_code}): {msg}"})

    # -------------------------------------------------------------------------
    # Public Tool Functions (Exposed to Open WebUI / LLM)
    # -------------------------------------------------------------------------

    async def ntfy_health(
        self,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Check the health status of the configured ntfy server.

        :return: JSON string containing server address and health status.
        """
        await self._emit(__event_emitter__, "Checking ntfy server health...")
        try:
            async with self._client() as client:
                resp = await client.get("/v1/health")
                if resp.status_code >= 400:
                    await self._emit(__event_emitter__, f"ntfy health check failed (HTTP {resp.status_code})", done=True)
                    return self._format_http_error(resp)
                data = resp.json()
            await self._emit(__event_emitter__, "ntfy server is healthy", done=True)
            return json.dumps(
                {
                    "addr": self._base_url(),
                    "healthy": data.get("healthy"),
                    "http_status": resp.status_code,
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"ntfy health check failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def send_notification(
        self,
        message: str,
        title: str = "",
        topic: str = "",
        priority: str = "default",
        tags: str = "",
        click_url: str = "",
        delay: str = "",
        markdown: bool = False,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Send a push notification (or schedule a delayed reminder) via ntfy.

        :param message: Notification body text.
        :param title: Optional notification title.
        :param topic: Target ntfy topic (uses DEFAULT_TOPIC Valve/UserValve if omitted).
        :param priority: Priority level: 'min' (1), 'low' (2), 'default' (3), 'high' (4), or 'urgent' (5).
        :param tags: Optional comma-separated emoji/tag shortcodes (e.g. 'warning,computer' or 'white_check_mark').
        :param click_url: Optional http(s) URL opened when the user taps the notification.
        :param delay: Optional scheduled delivery time (e.g. '30m', '2h', 'tomorrow, 9am', or Unix timestamp).
        :param markdown: If True, enables Markdown formatting in the notification body.
        :return: JSON string confirming delivery with message ID, topic, and timestamp.
        """
        if not (message or "").strip():
            return json.dumps({"error": "A non-empty notification 'message' is required."})

        try:
            resolved_topic = self._resolve_topic(topic, __user__=__user__)
            prio = self._normalize_priority(priority)
            valid_click = self._validate_click_url(click_url)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        payload: Dict[str, Any] = {
            "topic": resolved_topic,
            "message": message,
            "priority": prio,
        }
        if (title or "").strip():
            payload["title"] = title.strip()
        tag_list = [t.strip() for t in (tags or "").split(",") if t.strip()]
        if tag_list:
            payload["tags"] = tag_list
        if valid_click:
            payload["click"] = valid_click
        if (delay or "").strip():
            payload["delay"] = delay.strip()
        if markdown:
            payload["markdown"] = True

        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        headers.update(self._auth_headers(__user__))

        await self._emit(__event_emitter__, f"Sending ntfy notification to '{resolved_topic}'...")
        try:
            async with self._client() as client:
                resp = await client.post("/", headers=headers, json=payload)
                if resp.status_code >= 400:
                    await self._emit(__event_emitter__, f"ntfy publish failed (HTTP {resp.status_code})", done=True)
                    return self._format_http_error(resp)
                data = resp.json()

            await self._emit(__event_emitter__, f"Notification sent to '{resolved_topic}'", done=True)
            return json.dumps(
                {
                    "status": "scheduled" if (delay or "").strip() else "sent",
                    "id": data.get("id"),
                    "topic": data.get("topic", resolved_topic),
                    "time": data.get("time"),
                    "priority": data.get("priority", prio),
                    "title": data.get("title"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"ntfy send failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def read_recent_messages(
        self,
        topic: str = "",
        since: str = "1h",
        limit: int = 20,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Read recent cached messages from an ntfy topic without blocking.

        :param topic: Target ntfy topic (uses DEFAULT_TOPIC Valve/UserValve if omitted).
        :param since: Lookback window: duration (e.g. '30m', '1h', '24h'), Unix timestamp, message ID, or 'all' (default: '1h').
        :param limit: Maximum number of most recent messages to return (1-100, default: 20).
        :return: JSON string containing recent messages on the topic.
        """
        try:
            resolved_topic = self._resolve_topic(topic, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        lim = self._clamp_limit(limit)
        since_val = (since or "1h").strip()
        headers = {"Accept": "application/x-ndjson"}
        headers.update(self._auth_headers(__user__))

        await self._emit(__event_emitter__, f"Reading recent ntfy messages from '{resolved_topic}'...")
        try:
            async with self._client() as client:
                resp = await client.get(
                    f"/{quote(resolved_topic, safe='')}/json",
                    headers=headers,
                    params={"poll": "1", "since": since_val},
                )
                if resp.status_code >= 400:
                    await self._emit(__event_emitter__, f"ntfy read failed (HTTP {resp.status_code})", done=True)
                    return self._format_http_error(resp)
                raw_text = resp.text or ""

            messages: List[Dict[str, Any]] = []
            for line in raw_text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    evt = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if evt.get("event") != "message":
                    continue
                messages.append(
                    {
                        "id": evt.get("id"),
                        "time": evt.get("time"),
                        "title": evt.get("title"),
                        "message": evt.get("message"),
                        "priority": evt.get("priority"),
                        "tags": evt.get("tags", []),
                        "click": evt.get("click"),
                    }
                )

            recent = messages[-lim:]
            await self._emit(__event_emitter__, f"Loaded {len(recent)} message(s)", done=True)
            return json.dumps(
                {"topic": resolved_topic, "count": len(recent), "messages": recent},
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"ntfy read failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})
