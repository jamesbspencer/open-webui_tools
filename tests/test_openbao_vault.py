import json
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

# Ensure test suite runs even on clean environments without external httpx installed
try:
    import httpx
except ImportError:
    mock_httpx = types.ModuleType("httpx")

    class DummyResponse:
        def __init__(self, status_code=200, json_data=None):
            self.status_code = status_code
            self._json_data = json_data or {}

        def json(self):
            return self._json_data

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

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

from tools.openbao_vault import Tools


class MockResponse:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeAsyncClient:
    def __init__(self, get_side_effect=None, post_side_effect=None, request_side_effect=None):
        self.get = AsyncMock(side_effect=get_side_effect)
        self.post = AsyncMock(side_effect=post_side_effect)
        self.request = AsyncMock(side_effect=request_side_effect)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return False


class TestOpenBaoVault(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.tool = Tools()
        self.tool.valves.OPENBAO_ADDR = "https://vault.example.com/"
        self.tool.valves.OPENBAO_USERNAME = "svc-user"
        self.tool.valves.OPENBAO_PASSWORD = "svc-password"
        self.tool.valves.SECRETS_MOUNT = "kv"

    def test_clean_path(self):
        self.assertEqual(self.tool._clean_path("/apps/myapp/"), "apps/myapp")
        self.assertEqual(self.tool._clean_path("kv/apps/myapp"), "apps/myapp")
        self.assertEqual(self.tool._clean_path(""), "")

        with self.assertRaises(ValueError):
            self.tool._clean_path("../secret")
        with self.assertRaises(ValueError):
            self.tool._clean_path("apps/../../etc/passwd")

    def test_credentials_and_namespace_precedence(self):
        # 1. Fallback to Valves
        self.tool.valves.OPENBAO_NAMESPACE = "team-a/"
        cred_key, user, pwd = self.tool._resolve_credentials()
        self.assertEqual((cred_key, user, pwd), ("valve:svc-user", "svc-user", "svc-password"))
        self.assertEqual(self.tool._namespace(), "team-a")
        self.assertEqual(self.tool._base_headers(), {"X-Vault-Namespace": "team-a"})

        # 2. UserValves overrides Valves
        class UserValvesMock:
            OPENBAO_USERNAME = "alice"
            OPENBAO_PASSWORD = "alice-password"
            OPENBAO_NAMESPACE = "/personal/"

        user_ctx = {"id": "u1", "valves": UserValvesMock()}
        cred_key, user, pwd = self.tool._resolve_credentials(user_ctx)
        self.assertEqual((cred_key, user, pwd), ("user:alice", "alice", "alice-password"))
        self.assertEqual(self.tool._namespace(user_ctx), "personal")

        # 3. Missing credentials raises RuntimeError
        self.tool.valves.OPENBAO_USERNAME = ""
        self.tool.valves.OPENBAO_PASSWORD = ""
        with self.assertRaises(RuntimeError):
            self.tool._resolve_credentials()

    async def test_vault_status(self):
        fake_client = FakeAsyncClient(
            get_side_effect=[
                MockResponse(
                    200,
                    {
                        "initialized": True,
                        "sealed": False,
                        "standby": False,
                        "version": "2.1.0",
                        "cluster_name": "homelab-bao",
                    },
                )
            ]
        )
        events = []

        async def emitter(evt):
            events.append(evt)

        with patch.object(self.tool, "_client", return_value=fake_client):
            raw = await self.tool.vault_status(__event_emitter__=emitter)

        parsed = json.loads(raw)
        self.assertEqual(parsed["addr"], "https://vault.example.com")
        self.assertTrue(parsed["initialized"])
        self.assertFalse(parsed["sealed"])
        self.assertEqual(parsed["version"], "2.1.0")
        self.assertEqual(len(events), 2)
        self.assertTrue(events[-1]["data"]["done"])

    async def test_request_refreshes_token_on_403(self):
        fake_client = FakeAsyncClient(
            post_side_effect=[
                MockResponse(200, {"auth": {"client_token": "tok-1"}}),
                MockResponse(200, {"auth": {"client_token": "tok-2"}}),
            ],
            request_side_effect=[
                MockResponse(403, {"errors": ["permission denied"]}),
                MockResponse(200, {"data": {"keys": ["a"]}}),
            ],
        )

        with patch.object(self.tool, "_client", return_value=fake_client):
            resp = await self.tool._request("LIST", "/v1/kv/metadata")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(fake_client.post.await_count, 2)
        self.assertEqual(fake_client.request.await_count, 2)
        second_headers = fake_client.request.await_args_list[1].kwargs["headers"]
        self.assertEqual(second_headers["X-Vault-Token"], "tok-2")

    async def test_list_secrets_and_404(self):
        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(200, {"data": {"keys": ["apps/", "router"]}})),
        ):
            res = json.loads(await self.tool.list_secrets(""))
            self.assertEqual(res["path"], "/")
            self.assertEqual(res["keys"], ["apps/", "router"])

        # Leaf secret path: LIST returns 404, GET /data/{path} returns 200 with key names only
        async def fake_leaf_request(method, url, **kwargs):
            if method == "LIST" and url == "/v1/kv/metadata/servers":
                return MockResponse(404, {})
            if method == "GET" and url == "/v1/kv/data/servers":
                return MockResponse(
                    200,
                    {"data": {"data": {"tower1_ip": "10.0.0.2", "mini1_ip": "10.0.0.3"}}},
                )
            return MockResponse(404, {})

        with patch.object(self.tool, "_request", new=AsyncMock(side_effect=fake_leaf_request)):
            res = json.loads(await self.tool.list_secrets("servers"))
            self.assertEqual(res["type"], "secret")
            self.assertEqual(res["path"], "servers")
            self.assertEqual(res["keys"], ["mini1_ip", "tower1_ip"])
            self.assertNotIn("10.0.0.2", json.dumps(res))
            self.assertIn("get_secret", res["note"])

        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(404, {})),
        ):
            res = json.loads(await self.tool.list_secrets("missing"))
            self.assertEqual(res["keys"], [])

    async def test_get_secret_full_and_single_key(self):
        secret_payload = {
            "data": {
                "data": {"username": "admin", "password": "secret"},
                "metadata": {"version": 3, "created_time": "2026-01-01T00:00:00Z"},
            }
        }
        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(200, secret_payload)),
        ):
            full = json.loads(await self.tool.get_secret("apps/demo"))
            self.assertEqual(full["version"], 3)
            self.assertEqual(full["data"]["username"], "admin")

            single = json.loads(await self.tool.get_secret("apps/demo", key="username"))
            self.assertEqual(single["value"], "admin")

            missing_key = json.loads(await self.tool.get_secret("apps/demo", key="nope"))
            self.assertIn("error", missing_key)
            self.assertEqual(missing_key["available_keys"], ["password", "username"])

        empty_res = json.loads(await self.tool.get_secret(""))
        self.assertIn("error", empty_res)

    async def test_put_secret_merge_and_overwrite(self):
        mock_req = AsyncMock(
            side_effect=[
                MockResponse(200, {"data": {"data": {"old_key": "keep"}}}),
                MockResponse(200, {"data": {"version": 2}}),
            ]
        )
        with patch.object(self.tool, "_request", new=mock_req):
            res = json.loads(await self.tool.put_secret("apps/demo", {"new_key": "val"}, merge=True))

        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["version"], 2)
        self.assertEqual(res["keys"], ["new_key", "old_key"])
        post_kwargs = mock_req.await_args_list[1].kwargs
        self.assertEqual(post_kwargs["json"], {"data": {"old_key": "keep", "new_key": "val"}})

        # Overwrite mode skips GET
        mock_req_overwrite = AsyncMock(return_value=MockResponse(200, {"data": {"version": 3}}))
        with patch.object(self.tool, "_request", new=mock_req_overwrite):
            res = json.loads(await self.tool.put_secret("apps/demo", {"only": "this"}, merge=False))
        self.assertEqual(res["keys"], ["only"])
        self.assertEqual(mock_req_overwrite.await_count, 1)

    async def test_delete_secret(self):
        with patch.object(
            self.tool,
            "_request",
            new=AsyncMock(return_value=MockResponse(204, {})),
        ):
            res = json.loads(await self.tool.delete_secret("apps/demo"))
        self.assertEqual(res, {"status": "deleted", "path": "apps/demo"})

        err = json.loads(await self.tool.delete_secret(""))
        self.assertIn("error", err)

    async def test_search_secrets_recursive(self):
        async def fake_request(method, url, **kwargs):
            if url == "/v1/kv/metadata":
                return MockResponse(200, {"data": {"keys": ["apps/", "router"]}})
            if url == "/v1/kv/metadata/apps":
                return MockResponse(200, {"data": {"keys": ["gitea", "grafana"]}})
            return MockResponse(404, {})

        with patch.object(self.tool, "_request", new=AsyncMock(side_effect=fake_request)):
            res = json.loads(await self.tool.search_secrets("git"))

        self.assertEqual(res["matches"], ["apps/gitea"])


if __name__ == "__main__":
    unittest.main()
