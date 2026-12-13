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

from tools.ntfy_api import Tools


class MockResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data if json_data is not None else {}
        self.text = text

    def json(self):
        return self._json_data


class FakeAsyncClient:
    def __init__(self, get_side_effect=None, post_side_effect=None):
        self.get = AsyncMock(side_effect=get_side_effect)
        self.post = AsyncMock(side_effect=post_side_effect)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return False


class TestNtfyApi(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.tool = Tools()
        self.tool.valves.NTFY_URL = "https://ntfy.example.com/"
        self.tool.valves.DEFAULT_TOPIC = "homelab-alerts"

    def test_topic_resolution_and_validation(self):
        self.assertEqual(self.tool._resolve_topic(), "homelab-alerts")
        self.assertEqual(self.tool._resolve_topic("custom_topic-1"), "custom_topic-1")

        class UserValvesMock:
            DEFAULT_TOPIC = "personal-topic"
            NTFY_TOKEN = ""
            NTFY_USERNAME = ""
            NTFY_PASSWORD = ""

        user_ctx = {"id": "u1", "valves": UserValvesMock()}
        self.assertEqual(self.tool._resolve_topic("", __user__=user_ctx), "personal-topic")

        with self.assertRaises(ValueError):
            self.tool._resolve_topic("../admin")
        with self.assertRaises(ValueError):
            self.tool._resolve_topic("bad topic/name")

        self.tool.valves.DEFAULT_TOPIC = ""
        with self.assertRaises(ValueError):
            self.tool._resolve_topic()

    def test_auth_headers_precedence(self):
        # 1. No auth configured
        self.assertEqual(self.tool._auth_headers(), {})

        # 2. Global Basic Auth
        self.tool.valves.NTFY_USERNAME = "alice"
        self.tool.valves.NTFY_PASSWORD = "secret"
        expected_basic = base64.b64encode(b"alice:secret").decode("ascii")
        self.assertEqual(self.tool._auth_headers(), {"Authorization": f"Basic {expected_basic}"})

        # 3. Global Bearer token takes precedence over Basic Auth
        self.tool.valves.NTFY_TOKEN = "tk_global123"
        self.assertEqual(self.tool._auth_headers(), {"Authorization": "Bearer tk_global123"})

        # 4. UserValves token overrides global token
        class UserValvesMock:
            DEFAULT_TOPIC = ""
            NTFY_TOKEN = "tk_user999"
            NTFY_USERNAME = ""
            NTFY_PASSWORD = ""

        self.assertEqual(
            self.tool._auth_headers({"id": "u1", "valves": UserValvesMock()}),
            {"Authorization": "Bearer tk_user999"},
        )

    def test_priority_and_click_url_validation(self):
        self.assertEqual(self.tool._normalize_priority("urgent"), 5)
        self.assertEqual(self.tool._normalize_priority("2"), 2)
        with self.assertRaises(ValueError):
            self.tool._normalize_priority("critical")

        self.assertEqual(self.tool._validate_click_url("https://example.com/alert"), "https://example.com/alert")
        with self.assertRaises(ValueError):
            self.tool._validate_click_url("javascript:alert(1)")

    async def test_ntfy_health(self):
        fake_client = FakeAsyncClient(get_side_effect=[MockResponse(200, {"healthy": True})])
        with patch.object(self.tool, "_client", return_value=fake_client):
            res = json.loads(await self.tool.ntfy_health())
        self.assertTrue(res["healthy"])
        self.assertEqual(res["addr"], "https://ntfy.example.com")

    async def test_send_notification_and_schedule(self):
        self.tool.valves.NTFY_TOKEN = "tk_test"
        fake_client = FakeAsyncClient(
            post_side_effect=[
                MockResponse(200, {"id": "msg123", "topic": "homelab-alerts", "time": 1700000000, "priority": 4, "title": "Disk Full"}),
                MockResponse(200, {"id": "msg124", "topic": "homelab-alerts", "time": 1700003600, "priority": 3}),
            ]
        )
        with patch.object(self.tool, "_client", return_value=fake_client):
            res = json.loads(
                await self.tool.send_notification(
                    message="Root partition at 92%",
                    title="Disk Full",
                    priority="high",
                    tags="warning,floppy_disk",
                    click_url="https://grafana.example.com",
                    markdown=True,
                )
            )
            self.assertEqual(res["status"], "sent")
            self.assertEqual(res["id"], "msg123")
            sent_payload = fake_client.post.await_args_list[0].kwargs["json"]
            self.assertEqual(sent_payload["priority"], 4)
            self.assertEqual(sent_payload["tags"], ["warning", "floppy_disk"])
            self.assertTrue(sent_payload["markdown"])
            self.assertEqual(
                fake_client.post.await_args_list[0].kwargs["headers"]["Authorization"],
                "Bearer tk_test",
            )

            sched = json.loads(
                await self.tool.send_notification(message="Check backups", delay="30m")
            )
            self.assertEqual(sched["status"], "scheduled")
            self.assertEqual(fake_client.post.await_args_list[1].kwargs["json"]["delay"], "30m")

        empty_err = json.loads(await self.tool.send_notification(message="   "))
        self.assertIn("error", empty_err)

    async def test_read_recent_messages(self):
        ndjson = "\n".join(
            [
                json.dumps({"id": "open1", "event": "open", "topic": "homelab-alerts"}),
                json.dumps({"id": "m1", "event": "message", "time": 100, "title": "First", "message": "Hello", "priority": 3, "tags": ["wave"]}),
                json.dumps({"id": "m2", "event": "message", "time": 200, "title": "Second", "message": "Alert", "priority": 5, "tags": ["warning"]}),
            ]
        )
        fake_client = FakeAsyncClient(get_side_effect=[MockResponse(200, text=ndjson)])
        with patch.object(self.tool, "_client", return_value=fake_client):
            res = json.loads(await self.tool.read_recent_messages(since="2h", limit=1))

        self.assertEqual(res["count"], 1)
        self.assertEqual(res["messages"][0]["id"], "m2")
        self.assertEqual(fake_client.get.await_args.kwargs["params"], {"poll": "1", "since": "2h"})


if __name__ == "__main__":
    unittest.main()
