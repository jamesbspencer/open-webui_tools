"""
title: OpenBao Vault
author: Open WebUI Community
version: 1.1.1
description: Native async OpenBao KV v2 tool for connecting to a local or remote OpenBao server with username/password (userpass) authentication via the HTTP API.
required_open_webui_version: 0.14.0
"""

import json
from typing import Any, Callable, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field


class Tools:
    class Valves(BaseModel):
        OPENBAO_ADDR: str = Field(
            default="http://openbao:8200",
            description="Remote or local OpenBao base URL (e.g. https://vault.example.com or http://openbao:8200).",
        )
        OPENBAO_NAMESPACE: str = Field(
            default="",
            description="(Optional) OpenBao namespace sent via X-Vault-Namespace header (leave blank for root namespace).",
        )
        OPENBAO_USERNAME: str = Field(
            default="",
            description="OpenBao userpass username.",
        )
        OPENBAO_PASSWORD: str = Field(
            default="",
            description="OpenBao userpass password.",
        )
        SECRETS_MOUNT: str = Field(
            default="kv",
            description="KV v2 secrets engine mount path (default: kv).",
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
        OPENBAO_NAMESPACE: str = Field(
            default="",
            description="(Optional) Per-user OpenBao namespace override.",
        )
        OPENBAO_USERNAME: str = Field(
            default="",
            description="(Optional) Per-user OpenBao userpass username override.",
        )
        OPENBAO_PASSWORD: str = Field(
            default="",
            description="(Optional) Per-user OpenBao userpass password override.",
        )

    def __init__(self) -> None:
        self.valves = self.Valves()
        self._cached_tokens: Dict[str, str] = {}

    def _base_url(self) -> str:
        return self.valves.OPENBAO_ADDR.rstrip("/")

    def _mount(self) -> str:
        return self.valves.SECRETS_MOUNT.strip("/")

    def _clean_path(self, path: str) -> str:
        cleaned = (path or "").strip().strip("/")
        if ".." in cleaned.split("/"):
            raise ValueError("Invalid secret path: '..' traversal is not permitted.")
        mount_prefix = f"{self._mount()}/"
        if cleaned.startswith(mount_prefix):
            cleaned = cleaned[len(mount_prefix) :]
        return cleaned

    def _resolve_credentials(self, __user__: Optional[dict] = None) -> tuple:
        user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
        if user_valves is not None:
            u_user = (getattr(user_valves, "OPENBAO_USERNAME", "") or "").strip()
            u_pass = (getattr(user_valves, "OPENBAO_PASSWORD", "") or "").strip()
            if u_user and u_pass:
                return f"user:{u_user}", u_user, u_pass

        username = (self.valves.OPENBAO_USERNAME or "").strip()
        password = (self.valves.OPENBAO_PASSWORD or "").strip()
        if not username or not password:
            raise RuntimeError(
                "OpenBao credentials are not configured. Set OPENBAO_USERNAME and OPENBAO_PASSWORD in tool Valves."
            )
        return f"valve:{username}", username, password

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

    def _namespace(self, __user__: Optional[dict] = None) -> str:
        user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
        if user_valves is not None:
            u_ns = (getattr(user_valves, "OPENBAO_NAMESPACE", "") or "").strip().strip("/")
            if u_ns:
                return u_ns
        return (self.valves.OPENBAO_NAMESPACE or "").strip().strip("/")

    def _base_headers(self, __user__: Optional[dict] = None) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        ns = self._namespace(__user__)
        if ns:
            headers["X-Vault-Namespace"] = ns
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url(),
            verify=self.valves.VERIFY_TLS,
            timeout=self.valves.TIMEOUT_SECONDS,
        )

    async def _login_userpass(
        self,
        client: httpx.AsyncClient,
        __user__: Optional[dict] = None,
        force_refresh: bool = False,
    ) -> str:
        cred_key, username, password = self._resolve_credentials(__user__)
        ns = self._namespace(__user__)
        cache_key = f"{self._base_url()}|{ns}|{cred_key}"
        if not force_refresh and cache_key in self._cached_tokens:
            return self._cached_tokens[cache_key]

        resp = await client.post(
            f"/v1/auth/userpass/login/{username}",
            headers=self._base_headers(__user__),
            json={"password": password},
        )
        resp.raise_for_status()
        token = resp.json()["auth"]["client_token"]
        self._cached_tokens[cache_key] = token
        return token

    async def _request(
        self,
        method: str,
        url: str,
        __user__: Optional[dict] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        async with self._client() as client:
            token = await self._login_userpass(client, __user__=__user__)
            headers = self._base_headers(__user__)
            headers.update(dict(kwargs.pop("headers", {})))
            headers["X-Vault-Token"] = token
            resp = await client.request(method, url, headers=headers, **kwargs)
            if resp.status_code == 403:
                token = await self._login_userpass(client, __user__=__user__, force_refresh=True)
                headers["X-Vault-Token"] = token
                resp = await client.request(method, url, headers=headers, **kwargs)
            return resp

    async def vault_status(
        self,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Check the remote OpenBao server health, version, initialization, and seal state.

        :return: JSON string containing OpenBao health metadata.
        """
        await self._emit(__event_emitter__, "Checking OpenBao status...")
        try:
            async with self._client() as client:
                resp = await client.get("/v1/sys/health")
                data = resp.json()
            await self._emit(__event_emitter__, "OpenBao status retrieved", done=True)
            return json.dumps(
                {
                    "addr": self._base_url(),
                    "initialized": data.get("initialized"),
                    "sealed": data.get("sealed"),
                    "standby": data.get("standby"),
                    "version": data.get("version"),
                    "cluster_name": data.get("cluster_name"),
                    "http_status": resp.status_code,
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao status failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_secrets(
        self,
        path: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List secret names and subfolders at a KV v2 path in OpenBao.

        :param path: Relative path under the KV mount (e.g. '' for root, 'gitea', 'credentials').
        :return: JSON string with the list of keys and subfolders.
        """
        cleaned = self._clean_path(path)
        await self._emit(__event_emitter__, f"Listing OpenBao secrets at '{cleaned or '/'}'...")
        try:
            url = f"/v1/{self._mount()}/metadata/{cleaned}" if cleaned else f"/v1/{self._mount()}/metadata"
            resp = await self._request("LIST", url, __user__=__user__)
            if resp.status_code == 404:
                if cleaned:
                    # OpenBao returns 404 on LIST for leaf secrets (not folders).
                    # Check if this path is a secret and return its key names (without values).
                    data_resp = await self._request(
                        "GET", f"/v1/{self._mount()}/data/{cleaned}", __user__=__user__
                    )
                    if data_resp.status_code == 200:
                        secret_keys = sorted(
                            (data_resp.json().get("data", {}).get("data", {}) or {}).keys()
                        )
                        await self._emit(
                            __event_emitter__,
                            f"'{cleaned}' is a secret with {len(secret_keys)} key(s)",
                            done=True,
                        )
                        return json.dumps(
                            {
                                "mount": self._mount(),
                                "path": cleaned,
                                "type": "secret",
                                "keys": secret_keys,
                                "note": f"'{cleaned}' is a secret, not a folder. Call get_secret(path='{cleaned}') to read its values.",
                            },
                            indent=2,
                        )
                await self._emit(__event_emitter__, "No secrets found at path", done=True)
                return json.dumps({"mount": self._mount(), "path": cleaned or "/", "keys": []})
            resp.raise_for_status()
            keys = resp.json().get("data", {}).get("keys", [])
            await self._emit(__event_emitter__, f"Found {len(keys)} entries", done=True)
            return json.dumps({"mount": self._mount(), "path": cleaned or "/", "keys": keys}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao list failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def get_secret(
        self,
        path: str,
        key: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Fetch key-value pairs (or a single key) from an OpenBao KV v2 secret path.

        :param path: Secret path relative to the KV mount (e.g. 'router' or 'gitea/user').
        :param key: Optional single key name to return instead of all key-value pairs.
        :return: JSON string containing the secret key-value pairs and version metadata.
        """
        cleaned = self._clean_path(path)
        if not cleaned:
            return json.dumps({"error": "A non-empty secret path is required."})
        await self._emit(__event_emitter__, f"Reading OpenBao secret '{cleaned}'...")
        try:
            resp = await self._request("GET", f"/v1/{self._mount()}/data/{cleaned}", __user__=__user__)
            if resp.status_code == 404:
                await self._emit(__event_emitter__, f"Secret '{cleaned}' not found", done=True)
                return json.dumps({"error": f"Secret '{cleaned}' not found."})
            resp.raise_for_status()
            payload = resp.json().get("data", {})
            secret_data = payload.get("data", {})
            meta = payload.get("metadata", {})
            await self._emit(__event_emitter__, f"Loaded '{cleaned}' (v{meta.get('version')})", done=True)
            if key:
                if key not in secret_data:
                    return json.dumps(
                        {
                            "error": f"Key '{key}' not found in '{cleaned}'.",
                            "available_keys": sorted(secret_data.keys()),
                        }
                    )
                return json.dumps(
                    {"path": cleaned, "key": key, "value": secret_data[key], "version": meta.get("version")},
                    indent=2,
                )
            return json.dumps(
                {
                    "path": cleaned,
                    "version": meta.get("version"),
                    "created_time": meta.get("created_time"),
                    "data": secret_data,
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao read failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def put_secret(
        self,
        path: str,
        data: Dict[str, Any],
        merge: bool = True,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Write or update key-value pairs at an OpenBao KV v2 secret path.

        :param path: Secret path relative to the KV mount (e.g. 'apps/myapp').
        :param data: Dictionary of key-value pairs to store.
        :param merge: If True (default), merges into existing keys instead of replacing the entire secret.
        :return: JSON string confirming the saved path and new version number.
        """
        cleaned = self._clean_path(path)
        if not cleaned:
            return json.dumps({"error": "A non-empty secret path is required."})
        if not isinstance(data, dict) or not data:
            return json.dumps({"error": "'data' must be a non-empty JSON object."})
        await self._emit(__event_emitter__, f"Writing OpenBao secret '{cleaned}'...")
        try:
            payload_data = dict(data)
            if merge:
                existing = await self._request("GET", f"/v1/{self._mount()}/data/{cleaned}", __user__=__user__)
                if existing.status_code == 200:
                    current = existing.json().get("data", {}).get("data", {}) or {}
                    current.update(payload_data)
                    payload_data = current

            resp = await self._request(
                "POST",
                f"/v1/{self._mount()}/data/{cleaned}",
                __user__=__user__,
                json={"data": payload_data},
            )
            resp.raise_for_status()
            meta = resp.json().get("data", {})
            await self._emit(__event_emitter__, f"Saved '{cleaned}' (v{meta.get('version')})", done=True)
            return json.dumps(
                {
                    "status": "ok",
                    "path": cleaned,
                    "version": meta.get("version"),
                    "keys": sorted(payload_data.keys()),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao write failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def delete_secret(
        self,
        path: str,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Soft-delete the latest version of a secret in OpenBao KV v2 storage.

        :param path: Secret path relative to the KV mount to soft-delete.
        :return: JSON string confirming deletion.
        """
        cleaned = self._clean_path(path)
        if not cleaned:
            return json.dumps({"error": "A non-empty secret path is required."})
        await self._emit(__event_emitter__, f"Soft-deleting OpenBao secret '{cleaned}'...")
        try:
            resp = await self._request("DELETE", f"/v1/{self._mount()}/data/{cleaned}", __user__=__user__)
            resp.raise_for_status()
            await self._emit(__event_emitter__, f"Soft-deleted '{cleaned}'", done=True)
            return json.dumps({"status": "deleted", "path": cleaned})
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao delete failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def search_secrets(
        self,
        query: str,
        root_path: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Recursively search KV v2 secret paths in OpenBao matching a case-insensitive substring.

        :param query: Substring to match against secret paths (e.g. 'gitea', 'dns', 'router').
        :param root_path: Optional starting subfolder under the KV mount.
        :return: JSON string listing all matching secret paths.
        """
        q = (query or "").strip().lower()
        start = self._clean_path(root_path)
        await self._emit(__event_emitter__, f"Searching OpenBao paths for '{q}'...")
        matches: List[str] = []
        queue = [start]
        visited = set()

        try:
            while queue:
                current = queue.pop(0)
                if current in visited:
                    continue
                visited.add(current)
                url = f"/v1/{self._mount()}/metadata/{current}" if current else f"/v1/{self._mount()}/metadata"
                resp = await self._request("LIST", url, __user__=__user__)
                if resp.status_code != 200:
                    continue
                for entry in resp.json().get("data", {}).get("keys", []):
                    full = f"{current}/{entry}".strip("/") if current else entry
                    if entry.endswith("/"):
                        queue.append(full.rstrip("/"))
                    elif not q or q in full.lower():
                        matches.append(full)
            matches.sort()
            await self._emit(__event_emitter__, f"Found {len(matches)} matching path(s)", done=True)
            return json.dumps({"query": query, "matches": matches}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"OpenBao search failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})
