"""Tests for the MCP server: tool functions and JSON-RPC protocol."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402
import mock_server  # noqa: E402

from factoryio_scene import mcp_server  # noqa: E402


class TestTools(unittest.TestCase):
    def setUp(self):
        self.scene = helpers.scene_copy()

    def test_read_scene(self):
        result = mcp_server.tool_read_scene(self.scene)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["emitters"]), 2)
        self.assertEqual(result["forced_count"], 0)
        self.assertEqual(result["target_driver"], "SiemensS7PLCSIM")

    def test_validate_scene(self):
        ok = mcp_server.tool_validate_scene(self.scene)
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["error_count"], 0)

        bad = mcp_server.tool_validate_scene(helpers.scene_copy(helpers.with_forced_tag))
        self.assertFalse(bad["ok"])
        self.assertIn("TAG_FORCED", {i["code"] for i in bad["issues"]})

    def test_list_tags(self):
        result = mcp_server.tool_list_tags(self.scene)
        self.assertEqual(result["count"], 28)
        by = {t["name"]: t for t in result["tags"]}
        self.assertEqual(by["Lids emitter"]["plc"], "%Q0.4")
        self.assertTrue(by["Lids emitter"]["bound"])

    def test_detect_loaded_scene(self):
        result = mcp_server.tool_detect_loaded_scene()
        self.assertIn("identical", result)
        self.assertIn("workspace", result)

    def test_patch_scene_dry_run(self):
        result = mcp_server.tool_patch_scene(
            [{"op": "emitter", "index": 1, "min": 6, "max": 7}], path=self.scene, dry_run=True
        )
        self.assertTrue(result["changed"])
        self.assertIsNone(result["backup"])

    def test_patch_scene_apply(self):
        result = mcp_server.tool_patch_scene(
            [{"op": "emitter", "index": 1, "min": 6, "max": 7}], path=self.scene, dry_run=False
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["verify_ok"])
        self.assertIsNotNone(result["backup"])

    def test_read_values_with_mock(self):
        server = mock_server.start()
        try:
            result = mcp_server.tool_read_values(base=mock_server.base_url(server), check=True)
            self.assertTrue(result["ok"])
            self.assertEqual(result["count"], len(mock_server.TAGS))
            self.assertEqual(result["forced"], [])
        finally:
            server.shutdown()
            server.server_close()

    def test_read_values_unreachable(self):
        result = mcp_server.tool_read_values(base="http://127.0.0.1:1")
        self.assertFalse(result["ok"])
        self.assertIn("app.web_server", result["hint"])


class TestProtocol(unittest.TestCase):
    def test_initialize(self):
        res = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(res["protocolVersion"], mcp_server.PROTOCOL_VERSION)
        self.assertEqual(res["serverInfo"]["name"], mcp_server.SERVER_NAME)

    def test_notification_returns_none(self):
        self.assertIsNone(mcp_server.handle_request(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list(self):
        res = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(len(res["tools"]), 13)
        names = {t["name"] for t in res["tools"]}
        self.assertIn("validate_scene", names)

    def test_tools_call(self):
        res = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "validate_scene", "arguments": {"path": helpers.EXAMPLE_SCENE}},
        })
        self.assertFalse(res["isError"])
        self.assertIn("issues", res["content"][0]["text"])

    def test_unknown_tool(self):
        res = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "nope", "arguments": {}},
        })
        self.assertTrue(res["isError"])

    def test_ping(self):
        self.assertEqual(mcp_server.handle_request({"jsonrpc": "2.0", "id": 5, "method": "ping"}), {})

    def test_unknown_method(self):
        res = mcp_server.handle_request({"jsonrpc": "2.0", "id": 6, "method": "nope"})
        self.assertIn("error", res)


if __name__ == "__main__":
    unittest.main()
