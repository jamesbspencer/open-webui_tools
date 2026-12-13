"""
title: Gitea API Client
author: Open WebUI Community
version: 1.0.0
description: Native async Gitea REST API v1 tool for managing repositories, branches, files, issues, pull requests, and releases without requiring a local CLI.
required_open_webui_version: 0.14.0
"""

import base64
import json
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

VALID_STATES = {"open", "closed", "all"}
VALID_MERGE_STYLES = {"merge", "rebase", "rebase-merge", "squash", "fast-forward-only"}


class Tools:
    class Valves(BaseModel):
        GITEA_URL: str = Field(
            default="http://gitea:3000",
            description="Base URL of the Gitea instance (e.g. https://git.example.com or http://gitea:3000).",
        )
        GITEA_TOKEN: str = Field(
            default="",
            description="(Optional) Fallback Gitea Personal Access Token (PAT).",
        )
        DEFAULT_OWNER: str = Field(
            default="",
            description="(Optional) Default repository owner or organization name when 'owner' is omitted.",
        )
        VERIFY_TLS: bool = Field(
            default=True,
            description="Verify TLS certificates for HTTPS connections (set False for self-signed certs).",
        )
        TIMEOUT_SECONDS: float = Field(
            default=15.0,
            description="HTTP request timeout in seconds.",
        )
        MAX_RESPONSE_CHARS: int = Field(
            default=12000,
            description="Maximum character length returned when reading file contents.",
        )

    class UserValves(BaseModel):
        GITEA_TOKEN: str = Field(
            default="",
            description="(Optional) Per-user Gitea Personal Access Token (PAT) override.",
        )
        DEFAULT_OWNER: str = Field(
            default="",
            description="(Optional) Per-user default repository owner or organization override.",
        )

    def __init__(self) -> None:
        self.valves = self.Valves()

    def _api_base(self) -> str:
        base = self.valves.GITEA_URL.rstrip("/")
        if base.endswith("/api/v1"):
            return base
        return f"{base}/api/v1"

    def _resolve_token(self, __user__: Optional[dict] = None) -> str:
        user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
        if user_valves is not None:
            u_token = (getattr(user_valves, "GITEA_TOKEN", "") or "").strip()
            if u_token:
                return u_token

        token = (self.valves.GITEA_TOKEN or "").strip()
        if not token:
            raise RuntimeError(
                "Gitea token is not configured. Set GITEA_TOKEN in tool Valves or UserValves."
            )
        return token

    def _resolve_owner(self, owner: str = "", __user__: Optional[dict] = None) -> str:
        cleaned = (owner or "").strip()
        if cleaned:
            return cleaned

        user_valves = (__user__ or {}).get("valves") if isinstance(__user__, dict) else None
        if user_valves is not None:
            u_owner = (getattr(user_valves, "DEFAULT_OWNER", "") or "").strip()
            if u_owner:
                return u_owner

        default_owner = (self.valves.DEFAULT_OWNER or "").strip()
        if default_owner:
            return default_owner

        raise ValueError(
            "Repository 'owner' is required (or set DEFAULT_OWNER in Valves / UserValves)."
        )

    def _resolve_owner_repo(
        self,
        repo: str,
        owner: str = "",
        __user__: Optional[dict] = None,
    ) -> tuple:
        repo_clean = (repo or "").strip().strip("/")
        if not repo_clean:
            raise ValueError("A non-empty repository name is required.")
        if "/" in repo_clean and not (owner or "").strip():
            parts = repo_clean.split("/", 1)
            return parts[0].strip(), parts[1].strip()
        return self._resolve_owner(owner, __user__=__user__), repo_clean

    def _clean_filepath(self, filepath: str) -> str:
        cleaned = (filepath or "").strip().strip("/")
        if ".." in cleaned.split("/"):
            raise ValueError("Invalid file path: '..' traversal is not permitted.")
        return cleaned

    def _clamp_limit(self, limit: int, default: int = 20, maximum: int = 50) -> int:
        try:
            val = int(limit)
        except (TypeError, ValueError):
            val = default
        return max(1, min(val, maximum))

    def _truncate(self, text: str) -> str:
        max_chars = max(500, int(self.valves.MAX_RESPONSE_CHARS))
        if len(text) <= max_chars:
            return text
        omitted = len(text) - max_chars
        return f"{text[:max_chars]}\n... [truncated {omitted} characters]"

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
            base_url=self._api_base(),
            verify=self.valves.VERIFY_TLS,
            timeout=self.valves.TIMEOUT_SECONDS,
        )

    async def _request(
        self,
        method: str,
        path: str,
        __user__: Optional[dict] = None,
        **kwargs: Any,
    ) -> httpx.Response:
        token = self._resolve_token(__user__)
        headers = {
            "Authorization": f"token {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(dict(kwargs.pop("headers", {})))
        async with self._client() as client:
            return await client.request(method, path, headers=headers, **kwargs)

    def _format_http_error(self, resp: httpx.Response) -> str:
        try:
            body = resp.json()
            msg = body.get("message") if isinstance(body, dict) else str(body)
        except Exception:
            msg = getattr(resp, "text", "") or f"HTTP {resp.status_code}"
        return json.dumps({"error": f"Gitea API error (HTTP {resp.status_code}): {msg}"})

    # -------------------------------------------------------------------------
    # Public Tool Functions (Exposed to Open WebUI / LLM)
    # -------------------------------------------------------------------------

    async def get_current_user(
        self,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Verify Gitea API authentication and return the authenticated user's profile.

        :return: JSON string containing username, full name, email, and admin status.
        """
        await self._emit(__event_emitter__, "Checking Gitea user profile...")
        try:
            resp = await self._request("GET", "/user", __user__=__user__)
            if resp.status_code >= 400:
                await self._emit(__event_emitter__, f"Gitea auth failed (HTTP {resp.status_code})", done=True)
                return self._format_http_error(resp)
            data = resp.json()
            await self._emit(__event_emitter__, f"Authenticated as {data.get('login')}", done=True)
            return json.dumps(
                {
                    "id": data.get("id"),
                    "login": data.get("login") or data.get("username"),
                    "full_name": data.get("full_name"),
                    "email": data.get("email"),
                    "is_admin": data.get("is_admin"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea user check failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_repos(
        self,
        owner: str = "",
        query: str = "",
        limit: int = 20,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List or search Gitea repositories accessible to the authenticated user.

        :param owner: Optional username or organization name to list repos for (leave blank for authenticated user's repos).
        :param query: Optional search keyword to filter repositories via Gitea's search endpoint.
        :param limit: Maximum number of repositories to return (1-50, default: 20).
        :return: JSON string listing matching repositories.
        """
        lim = self._clamp_limit(limit)
        q = (query or "").strip()
        own = (owner or "").strip()
        await self._emit(__event_emitter__, "Listing Gitea repositories...")
        try:
            if q:
                resp = await self._request(
                    "GET",
                    "/repos/search",
                    __user__=__user__,
                    params={"q": q, "limit": lim},
                )
                if resp.status_code >= 400:
                    return self._format_http_error(resp)
                raw_repos = resp.json().get("data", [])
            elif own:
                resp = await self._request(
                    "GET",
                    f"/users/{quote(own, safe='')}/repos",
                    __user__=__user__,
                    params={"limit": lim},
                )
                if resp.status_code == 404:
                    resp = await self._request(
                        "GET",
                        f"/orgs/{quote(own, safe='')}/repos",
                        __user__=__user__,
                        params={"limit": lim},
                    )
                if resp.status_code >= 400:
                    return self._format_http_error(resp)
                raw_repos = resp.json()
            else:
                resp = await self._request(
                    "GET",
                    "/user/repos",
                    __user__=__user__,
                    params={"limit": lim},
                )
                if resp.status_code >= 400:
                    return self._format_http_error(resp)
                raw_repos = resp.json()

            repos = [
                {
                    "full_name": r.get("full_name"),
                    "description": r.get("description"),
                    "private": r.get("private"),
                    "default_branch": r.get("default_branch"),
                    "open_issues_count": r.get("open_issues_count"),
                    "html_url": r.get("html_url"),
                }
                for r in (raw_repos or [])
            ]
            await self._emit(__event_emitter__, f"Found {len(repos)} repository(ies)", done=True)
            return json.dumps({"count": len(repos), "repositories": repos}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea list_repos failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def get_repo(
        self,
        repo: str,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Get detailed metadata for a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param owner: Repository owner or organization (optional if included in 'repo' or DEFAULT_OWNER is set).
        :return: JSON string with repository details.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        await self._emit(__event_emitter__, f"Fetching Gitea repo '{own}/{rep}'...")
        try:
            resp = await self._request(
                "GET",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}",
                __user__=__user__,
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            r = resp.json()
            await self._emit(__event_emitter__, f"Loaded '{own}/{rep}'", done=True)
            return json.dumps(
                {
                    "full_name": r.get("full_name"),
                    "description": r.get("description"),
                    "private": r.get("private"),
                    "archived": r.get("archived"),
                    "default_branch": r.get("default_branch"),
                    "stars_count": r.get("stars_count"),
                    "forks_count": r.get("forks_count"),
                    "open_issues_count": r.get("open_issues_count"),
                    "open_pr_counter": r.get("open_pr_counter"),
                    "clone_url": r.get("clone_url"),
                    "html_url": r.get("html_url"),
                    "updated_at": r.get("updated_at"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea get_repo failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def create_repo(
        self,
        name: str,
        description: str = "",
        private: bool = True,
        auto_init: bool = True,
        org: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Create a new Gitea repository under the authenticated user or an organization.

        :param name: Name of the new repository.
        :param description: Optional repository description.
        :param private: Whether the repository is private (default: True).
        :param auto_init: Initialize with an empty README commit (default: True).
        :param org: Optional organization name to create the repository under.
        :return: JSON string containing the created repository's metadata.
        """
        repo_name = (name or "").strip()
        if not repo_name:
            return json.dumps({"error": "A non-empty repository name is required."})

        org_clean = (org or "").strip()
        endpoint = f"/orgs/{quote(org_clean, safe='')}/repos" if org_clean else "/user/repos"
        await self._emit(__event_emitter__, f"Creating Gitea repository '{repo_name}'...")
        try:
            resp = await self._request(
                "POST",
                endpoint,
                __user__=__user__,
                json={
                    "name": repo_name,
                    "description": description,
                    "private": bool(private),
                    "auto_init": bool(auto_init),
                },
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            r = resp.json()
            await self._emit(__event_emitter__, f"Created '{r.get('full_name')}'", done=True)
            return json.dumps(
                {
                    "status": "created",
                    "full_name": r.get("full_name"),
                    "private": r.get("private"),
                    "default_branch": r.get("default_branch"),
                    "clone_url": r.get("clone_url"),
                    "html_url": r.get("html_url"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea create_repo failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_branches(
        self,
        repo: str,
        owner: str = "",
        limit: int = 30,
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List branches in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param owner: Repository owner or organization.
        :param limit: Maximum number of branches to return (1-50, default: 30).
        :return: JSON string listing branch names, latest commit SHAs, and protection status.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        lim = self._clamp_limit(limit, default=30)
        await self._emit(__event_emitter__, f"Listing branches for '{own}/{rep}'...")
        try:
            resp = await self._request(
                "GET",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/branches",
                __user__=__user__,
                params={"limit": lim},
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            branches = [
                {
                    "name": b.get("name"),
                    "protected": b.get("protected"),
                    "commit_sha": (b.get("commit") or {}).get("id"),
                    "commit_message": (b.get("commit") or {}).get("message"),
                }
                for b in (resp.json() or [])
            ]
            await self._emit(__event_emitter__, f"Found {len(branches)} branch(es)", done=True)
            return json.dumps({"repo": f"{own}/{rep}", "branches": branches}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea list_branches failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def get_file_content(
        self,
        repo: str,
        filepath: str = "",
        ref: str = "",
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Read a file or list a directory in a Gitea repository via the Contents API.

        :param repo: Repository name (or 'owner/repo').
        :param filepath: Path to file or directory inside the repository (empty string for repo root).
        :param ref: Optional branch name, tag, or commit SHA (defaults to repository default branch).
        :param owner: Repository owner or organization.
        :return: JSON string containing decoded file content or directory entries.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
            clean_path = self._clean_filepath(filepath)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        await self._emit(__event_emitter__, f"Reading '{clean_path or '/'}' from '{own}/{rep}'...")
        try:
            encoded_path = quote(clean_path, safe="/")
            url = (
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/contents/{encoded_path}"
                if encoded_path
                else f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/contents"
            )
            params = {"ref": ref.strip()} if (ref or "").strip() else None
            resp = await self._request("GET", url, __user__=__user__, params=params)
            if resp.status_code >= 400:
                return self._format_http_error(resp)

            data = resp.json()
            if isinstance(data, list):
                entries = [
                    {
                        "name": e.get("name"),
                        "path": e.get("path"),
                        "type": e.get("type"),
                        "size": e.get("size"),
                    }
                    for e in data
                ]
                await self._emit(__event_emitter__, f"Listed {len(entries)} entries", done=True)
                return json.dumps(
                    {"repo": f"{own}/{rep}", "path": clean_path or "/", "type": "dir", "entries": entries},
                    indent=2,
                )

            encoded_content = data.get("content") or ""
            decoded = base64.b64decode(encoded_content).decode("utf-8", errors="replace")
            await self._emit(__event_emitter__, f"Loaded '{clean_path}'", done=True)
            return json.dumps(
                {
                    "repo": f"{own}/{rep}",
                    "path": data.get("path"),
                    "sha": data.get("sha"),
                    "size": data.get("size"),
                    "content": self._truncate(decoded),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea get_file_content failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def create_or_update_file(
        self,
        repo: str,
        filepath: str,
        content: str,
        message: str,
        branch: str = "",
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Create a new file or update an existing file in a Gitea repository via the Contents API.

        :param repo: Repository name (or 'owner/repo').
        :param filepath: File path inside the repository (e.g. 'docs/notes.md').
        :param content: Full text content to write to the file.
        :param message: Commit message describing the change.
        :param branch: Optional target branch name (defaults to repository default branch).
        :param owner: Repository owner or organization.
        :return: JSON string confirming the commit SHA and updated file path.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
            clean_path = self._clean_filepath(filepath)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        if not clean_path:
            return json.dumps({"error": "A non-empty filepath is required."})
        if not (message or "").strip():
            return json.dumps({"error": "A non-empty commit message is required."})

        encoded_path = quote(clean_path, safe="/")
        url = f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/contents/{encoded_path}"
        branch_clean = (branch or "").strip()

        await self._emit(__event_emitter__, f"Saving '{clean_path}' in '{own}/{rep}'...")
        try:
            # Check if file exists to obtain its SHA for updates
            params = {"ref": branch_clean} if branch_clean else None
            existing = await self._request("GET", url, __user__=__user__, params=params)
            sha = None
            if existing.status_code == 200:
                existing_data = existing.json()
                if isinstance(existing_data, dict):
                    sha = existing_data.get("sha")

            payload: Dict[str, Any] = {
                "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                "message": message.strip(),
            }
            if branch_clean:
                payload["branch"] = branch_clean
            if sha:
                payload["sha"] = sha
                resp = await self._request("PUT", url, __user__=__user__, json=payload)
                action = "updated"
            else:
                resp = await self._request("POST", url, __user__=__user__, json=payload)
                action = "created"

            if resp.status_code >= 400:
                return self._format_http_error(resp)

            res_data = resp.json()
            commit_sha = (res_data.get("commit") or {}).get("sha")
            await self._emit(__event_emitter__, f"File '{clean_path}' {action}", done=True)
            return json.dumps(
                {
                    "status": action,
                    "repo": f"{own}/{rep}",
                    "path": clean_path,
                    "commit_sha": commit_sha,
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea file write failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_issues(
        self,
        repo: str,
        state: str = "open",
        labels: str = "",
        limit: int = 20,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List issues in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param state: Issue state filter: 'open', 'closed', or 'all' (default: 'open').
        :param labels: Optional comma-separated label names to filter by.
        :param limit: Maximum number of issues to return (1-50, default: 20).
        :param owner: Repository owner or organization.
        :return: JSON string listing repository issues.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        st = (state or "open").strip().lower()
        if st not in VALID_STATES:
            return json.dumps({"error": f"Invalid state '{state}'. Use one of: open, closed, all."})

        params: Dict[str, Any] = {
            "state": st,
            "type": "issues",
            "limit": self._clamp_limit(limit),
        }
        if (labels or "").strip():
            params["labels"] = labels.strip()

        await self._emit(__event_emitter__, f"Listing {st} issues for '{own}/{rep}'...")
        try:
            resp = await self._request(
                "GET",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/issues",
                __user__=__user__,
                params=params,
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            issues = [
                {
                    "number": i.get("number"),
                    "title": i.get("title"),
                    "state": i.get("state"),
                    "author": (i.get("user") or {}).get("login") or (i.get("user") or {}).get("username"),
                    "labels": [lbl.get("name") for lbl in (i.get("labels") or [])],
                    "comments": i.get("comments"),
                    "html_url": i.get("html_url"),
                }
                for i in (resp.json() or [])
            ]
            await self._emit(__event_emitter__, f"Found {len(issues)} issue(s)", done=True)
            return json.dumps({"repo": f"{own}/{rep}", "count": len(issues), "issues": issues}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea list_issues failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def create_issue(
        self,
        repo: str,
        title: str,
        body: str = "",
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Create a new issue in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param title: Issue title.
        :param body: Optional markdown body for the issue.
        :param owner: Repository owner or organization.
        :return: JSON string containing the created issue number and URL.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        if not (title or "").strip():
            return json.dumps({"error": "A non-empty issue title is required."})

        await self._emit(__event_emitter__, f"Creating issue in '{own}/{rep}'...")
        try:
            resp = await self._request(
                "POST",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/issues",
                __user__=__user__,
                json={"title": title.strip(), "body": body or ""},
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            i = resp.json()
            await self._emit(__event_emitter__, f"Created issue #{i.get('number')}", done=True)
            return json.dumps(
                {
                    "status": "created",
                    "number": i.get("number"),
                    "title": i.get("title"),
                    "html_url": i.get("html_url"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea create_issue failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def add_issue_comment(
        self,
        repo: str,
        issue_number: int,
        body: str,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Post a comment on an existing Gitea issue or pull request.

        :param repo: Repository name (or 'owner/repo').
        :param issue_number: Issue or pull request number.
        :param body: Markdown comment text.
        :param owner: Repository owner or organization.
        :return: JSON string confirming the created comment ID and URL.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        if not (body or "").strip():
            return json.dumps({"error": "A non-empty comment body is required."})

        await self._emit(__event_emitter__, f"Commenting on {own}/{rep}#{issue_number}...")
        try:
            resp = await self._request(
                "POST",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/issues/{int(issue_number)}/comments",
                __user__=__user__,
                json={"body": body},
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            c = resp.json()
            await self._emit(__event_emitter__, f"Comment posted on #{issue_number}", done=True)
            return json.dumps(
                {
                    "status": "commented",
                    "comment_id": c.get("id"),
                    "html_url": c.get("html_url"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea comment failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_pull_requests(
        self,
        repo: str,
        state: str = "open",
        limit: int = 20,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List pull requests in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param state: PR state filter: 'open', 'closed', or 'all' (default: 'open').
        :param limit: Maximum number of PRs to return (1-50, default: 20).
        :param owner: Repository owner or organization.
        :return: JSON string listing pull requests.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        st = (state or "open").strip().lower()
        if st not in VALID_STATES:
            return json.dumps({"error": f"Invalid state '{state}'. Use one of: open, closed, all."})

        await self._emit(__event_emitter__, f"Listing {st} pull requests for '{own}/{rep}'...")
        try:
            resp = await self._request(
                "GET",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/pulls",
                __user__=__user__,
                params={"state": st, "limit": self._clamp_limit(limit)},
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            prs = [
                {
                    "number": p.get("number"),
                    "title": p.get("title"),
                    "state": p.get("state"),
                    "merged": p.get("merged"),
                    "head": (p.get("head") or {}).get("label"),
                    "base": (p.get("base") or {}).get("label"),
                    "author": (p.get("user") or {}).get("login") or (p.get("user") or {}).get("username"),
                    "html_url": p.get("html_url"),
                }
                for p in (resp.json() or [])
            ]
            await self._emit(__event_emitter__, f"Found {len(prs)} pull request(s)", done=True)
            return json.dumps({"repo": f"{own}/{rep}", "count": len(prs), "pull_requests": prs}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea list_pull_requests failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def create_pull_request(
        self,
        repo: str,
        title: str,
        head: str,
        base: str = "main",
        body: str = "",
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Create a new pull request in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param title: Pull request title.
        :param head: Source branch name (e.g. 'feature/my-change').
        :param base: Target branch name (default: 'main').
        :param body: Optional markdown description of the pull request.
        :param owner: Repository owner or organization.
        :return: JSON string containing the created pull request number and URL.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        if not (title or "").strip() or not (head or "").strip():
            return json.dumps({"error": "Both 'title' and 'head' branch are required."})

        await self._emit(__event_emitter__, f"Creating PR '{head}' -> '{base}' in '{own}/{rep}'...")
        try:
            resp = await self._request(
                "POST",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/pulls",
                __user__=__user__,
                json={
                    "title": title.strip(),
                    "head": head.strip(),
                    "base": (base or "main").strip(),
                    "body": body or "",
                },
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            p = resp.json()
            await self._emit(__event_emitter__, f"Created PR #{p.get('number')}", done=True)
            return json.dumps(
                {
                    "status": "created",
                    "number": p.get("number"),
                    "title": p.get("title"),
                    "state": p.get("state"),
                    "html_url": p.get("html_url"),
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea create_pull_request failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def merge_pull_request(
        self,
        repo: str,
        pr_number: int,
        merge_style: str = "squash",
        message: str = "",
        delete_branch: bool = False,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        Merge an open pull request in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param pr_number: Pull request number to merge.
        :param merge_style: Merge method: 'squash', 'merge', 'rebase', 'rebase-merge', or 'fast-forward-only' (default: 'squash').
        :param message: Optional custom merge commit message.
        :param delete_branch: Delete the source branch after merging (default: False).
        :param owner: Repository owner or organization.
        :return: JSON string confirming merge status.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        style = (merge_style or "squash").strip().lower()
        if style not in VALID_MERGE_STYLES:
            return json.dumps(
                {
                    "error": f"Invalid merge_style '{merge_style}'. Allowed: {', '.join(sorted(VALID_MERGE_STYLES))}."
                }
            )

        payload: Dict[str, Any] = {
            "Do": style,
            "delete_branch_after_merge": bool(delete_branch),
        }
        if (message or "").strip():
            payload["MergeMessageField"] = message.strip()

        await self._emit(__event_emitter__, f"Merging PR #{pr_number} ({style}) in '{own}/{rep}'...")
        try:
            resp = await self._request(
                "POST",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/pulls/{int(pr_number)}/merge",
                __user__=__user__,
                json=payload,
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            await self._emit(__event_emitter__, f"Merged PR #{pr_number}", done=True)
            return json.dumps(
                {
                    "status": "merged",
                    "repo": f"{own}/{rep}",
                    "pr_number": int(pr_number),
                    "merge_style": style,
                },
                indent=2,
            )
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea merge_pull_request failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})

    async def list_releases(
        self,
        repo: str,
        limit: int = 10,
        owner: str = "",
        __user__: Optional[dict] = None,
        __event_emitter__: Optional[Callable] = None,
    ) -> str:
        """
        List releases in a Gitea repository.

        :param repo: Repository name (or 'owner/repo').
        :param limit: Maximum number of releases to return (1-50, default: 10).
        :param owner: Repository owner or organization.
        :return: JSON string listing releases, tags, and published timestamps.
        """
        try:
            own, rep = self._resolve_owner_repo(repo, owner, __user__=__user__)
        except ValueError as exc:
            return json.dumps({"error": str(exc)})

        await self._emit(__event_emitter__, f"Listing releases for '{own}/{rep}'...")
        try:
            resp = await self._request(
                "GET",
                f"/repos/{quote(own, safe='')}/{quote(rep, safe='')}/releases",
                __user__=__user__,
                params={"limit": self._clamp_limit(limit, default=10)},
            )
            if resp.status_code >= 400:
                return self._format_http_error(resp)
            releases = [
                {
                    "tag_name": r.get("tag_name"),
                    "name": r.get("name"),
                    "draft": r.get("draft"),
                    "prerelease": r.get("prerelease"),
                    "published_at": r.get("published_at"),
                    "html_url": r.get("html_url"),
                }
                for r in (resp.json() or [])
            ]
            await self._emit(__event_emitter__, f"Found {len(releases)} release(s)", done=True)
            return json.dumps({"repo": f"{own}/{rep}", "count": len(releases), "releases": releases}, indent=2)
        except Exception as exc:
            await self._emit(__event_emitter__, f"Gitea list_releases failed: {exc}", done=True)
            return json.dumps({"error": str(exc)})
