import base64
import json
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

# Ensure test suite runs on clean environments without external httpx/pydantic installed
try:
    import httpx
except ImportError:
    mock_httpx = types.ModuleType("httpx")

    class DummyResponse:
        def __init__(self, status_code=200, json_data=None, text=""):
            self.status_code = status_code
            self._json_data = json_data if json_data is not None else {}
            self.text = text

        def json(self):
            return self._json_data

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return False

    mock_httpx.Response = DummyResponse
    mock_httpx.AsyncClient = DummyAsyncClient
    sys.modules["httpx"] = mock_httpx

try:
    import pydantic
except ImportError:
    mock_pydantic = types.ModuleType("pydantic")

    class DummyBaseModel:
        def __init__(self, **kwargs):
            for key in dir(self.__class__):
                if not key.startswith("_"):
                    setattr(self, key, getattr(self.__class__, key))
            for k, v in kwargs.items():
                setattr(self, k, v)

    def DummyField(default=None, **kwargs):
        return default

    mock_pydantic.BaseModel = DummyBaseModel
    mock_pydantic.Field = DummyField
    sys.modules["pydantic"] = mock_pydantic

from tools.gitea_api import Tools


class MockResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        self.text = text

    def json(self):
        return self._json_data


class TestGiteaApi(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.tool = Tools()
        self.tool.valves.GITEA_URL = "https://git.example.com/"
        self.tool.valves.GITEA_TOKEN = "pat-global-token"
        self.tool.valves.DEFAULT_OWNER = "homelab"

    def test_api_base_normalization(self):
        self.assertEqual(self.tool._api_base(), "https://git.example.com/api/v1")
        self.tool.valves.GITEA_URL = "https://git.example.com/api/v1/"
        self.assertEqual(self.tool._api_base(), "https://git.example.com/api/v1")

    def test_token_and_owner_precedence(self):
        self.assertEqual(self.tool._resolve_token(), "pat-global-token")
        self.assertEqual(self.tool._resolve_owner_repo("my-repo"), ("homelab", "my-repo"))
        self.assertEqual(self.tool._resolve_owner_repo("alice/demo"), ("alice", "demo"))

        class UserValvesMock:
            GITEA_TOKEN = "pat-user-token"
            DEFAULT_OWNER = "alice"

        user_ctx = {"id": "u1", "valves": UserValvesMock()}
        self.assertEqual(self.tool._resolve_token(user_ctx), "pat-user-token")
        self.assertEqual(self.tool._resolve_owner_repo("my-repo", __user__=user_ctx), ("alice", "my-repo"))

        self.tool.valves.GITEA_TOKEN = ""
        with self.assertRaises(RuntimeError):
            self.tool._resolve_token()

    def test_clean_filepath_blocks_traversal(self):
        self.assertEqual(self.tool._clean_filepath("/docs/readme.md/"), "docs/readme.md")
        with self.assertRaises(ValueError):
            self.tool._clean_filepath("../secret.txt")
        with self.assertRaises(ValueError):
            self.tool._clean_filepath("docs/../../etc/passwd")

    async def test_get_current_user(self):
        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(
                return_value=MockResponse(
                    200,
                    {"id": 1, "login": "admin", "full_name": "Admin User", "email": "a@example.com", "is_admin": True},
                )
            ),
        ):
            res = json.loads(await self.tool.get_current_user())
        self.assertEqual(res["login"], "admin")
        self.assertTrue(res["is_admin"])

    async def test_list_repos_modes(self):
        sample_repo = {
            "full_name": "homelab/tools",
            "description": "Tools",
            "private": True,
            "default_branch": "main",
            "open_issues_count": 2,
            "html_url": "https://git.example.com/homelab/tools",
        }

        # 1. Authenticated user repos
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=MockResponse(200, [sample_repo]))) as m:
            res = json.loads(await self.tool.list_repos())
            self.assertEqual(res["count"], 1)
            self.assertEqual(m.await_args.args[1], "/user/repos")

        # 2. Search query
        with patch.object(
            self.tool, "_request", new=AsyncMock(return_value=MockResponse(200, {"data": [sample_repo]}))
        ) as m:
            res = json.loads(await self.tool.list_repos(query="tools"))
            self.assertEqual(res["count"], 1)
            self.assertEqual(m.await_args.args[1], "/repos/search")

        # 3. Org fallback when /users/{owner}/repos returns 404
        mock_req = AsyncMock(side_effect=[MockResponse(404, {"message": "Not Found"}), MockResponse(200, [sample_repo])])
        with patch.object(self.tool, "_request", new=mock_req):
            res = json.loads(await self.tool.list_repos(owner="my-org"))
            self.assertEqual(res["count"], 1)
            self.assertEqual(mock_req.await_args_list[1].args[1], "/orgs/my-org/repos")

    async def test_create_repo_personal_and_org(self):
        created = {
            "full_name": "homelab/new-repo",
            "private": True,
            "default_branch": "main",
            "clone_url": "https://git.example.com/homelab/new-repo.git",
            "html_url": "https://git.example.com/homelab/new-repo",
        }
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=MockResponse(201, created))) as m:
            res = json.loads(await self.tool.create_repo("new-repo", org="homelab"))
            self.assertEqual(res["status"], "created")
            self.assertEqual(m.await_args.args[1], "/orgs/homelab/repos")

    async def test_get_file_content_file_and_dir(self):
        encoded = base64.b64encode(b"hello gitea\n").decode("ascii")
        file_resp = MockResponse(200, {"path": "README.md", "sha": "abc123", "size": 12, "content": encoded})
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=file_resp)):
            res = json.loads(await self.tool.get_file_content("tools", "README.md", ref="main"))
        self.assertEqual(res["content"], "hello gitea\n")
        self.assertEqual(res["sha"], "abc123")

        dir_resp = MockResponse(200, [{"name": "README.md", "path": "README.md", "type": "file", "size": 12}])
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=dir_resp)):
            res = json.loads(await self.tool.get_file_content("tools", ""))
        self.assertEqual(res["type"], "dir")
        self.assertEqual(len(res["entries"]), 1)

    async def test_create_or_update_file(self):
        # 1. Create (GET returns 404 -> POST)
        mock_create = AsyncMock(
            side_effect=[
                MockResponse(404, {"message": "Not Found"}),
                MockResponse(201, {"commit": {"sha": "commit-new"}}),
            ]
        )
        with patch.object(self.tool, "_request", new=mock_create):
            res = json.loads(await self.tool.create_or_update_file("tools", "notes.md", "hi", "Add notes"))
        self.assertEqual(res["status"], "created")
        self.assertEqual(res["commit_sha"], "commit-new")
        self.assertEqual(mock_create.await_args_list[1].args[0], "POST")

        # 2. Update (GET returns 200 with sha -> PUT)
        mock_update = AsyncMock(
            side_effect=[
                MockResponse(200, {"sha": "old-sha"}),
                MockResponse(200, {"commit": {"sha": "commit-upd"}}),
            ]
        )
        with patch.object(self.tool, "_request", new=mock_update):
            res = json.loads(await self.tool.create_or_update_file("tools", "notes.md", "v2", "Update notes"))
        self.assertEqual(res["status"], "updated")
        self.assertEqual(mock_update.await_args_list[1].args[0], "PUT")
        self.assertEqual(mock_update.await_args_list[1].kwargs["json"]["sha"], "old-sha")

    async def test_issues_and_comments(self):
        issue_list = [
            {
                "number": 7,
                "title": "Bug report",
                "state": "open",
                "user": {"login": "alice"},
                "labels": [{"name": "bug"}],
                "comments": 1,
                "html_url": "https://git.example.com/homelab/tools/issues/7",
            }
        ]
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=MockResponse(200, issue_list))):
            res = json.loads(await self.tool.list_issues("tools"))
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["issues"][0]["labels"], ["bug"])

        bad_state = json.loads(await self.tool.list_issues("tools", state="invalid"))
        self.assertIn("error", bad_state)

        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(201, {"number": 8, "title": "New", "html_url": "https://x/8"})),
        ):
            res = json.loads(await self.tool.create_issue("tools", "New", "Details"))
        self.assertEqual(res["number"], 8)

        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(201, {"id": 99, "html_url": "https://x/8#c99"})),
        ):
            res = json.loads(await self.tool.add_issue_comment("tools", 8, "LGTM"))
        self.assertEqual(res["comment_id"], 99)

    async def test_pull_requests_and_merge(self):
        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(
                return_value=MockResponse(
                    201, {"number": 4, "title": "Feat", "state": "open", "html_url": "https://x/pulls/4"}
                )
            ),
        ):
            res = json.loads(await self.tool.create_pull_request("tools", "Feat", head="feat/x", base="main"))
        self.assertEqual(res["number"], 4)

        bad_style = json.loads(await self.tool.merge_pull_request("tools", 4, merge_style="force"))
        self.assertIn("error", bad_style)

        with patch.object(self.tool, "_request", new=AsyncMock(return_value=MockResponse(200, {}))) as m:
            res = json.loads(await self.tool.merge_pull_request("tools", 4, merge_style="squash", delete_branch=True))
        self.assertEqual(res["status"], "merged")
        self.assertEqual(m.await_args.kwargs["json"]["Do"], "squash")
        self.assertTrue(m.await_args.kwargs["json"]["delete_branch_after_merge"])

    async def test_list_releases(self):
        releases = [
            {
                "tag_name": "v1.0.0",
                "name": "Initial",
                "draft": False,
                "prerelease": False,
                "published_at": "2026-01-01T00:00:00Z",
                "html_url": "https://x/releases/v1.0.0",
            }
        ]
        with patch.object(self.tool, "_request", new=AsyncMock(return_value=MockResponse(200, releases))):
            res = json.loads(await self.tool.list_releases("tools"))
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["releases"][0]["tag_name"], "v1.0.0")


if __name__ == "__main__":
    unittest.main()
