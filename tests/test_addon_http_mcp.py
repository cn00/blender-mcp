# SPDX-FileCopyrightText: 2026 Blender Authors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests for the add-on adapter around the shared blmcp server."""

import importlib.util
import json
import os
import sys
import types
import time
import unittest
import urllib.request


_REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ADDON_DIR = os.path.join(_REPO_DIR, "addon")
_MCP_DIR = os.path.join(_REPO_DIR, "mcp")
if _ADDON_DIR not in sys.path:
    sys.path.insert(0, _ADDON_DIR)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)


class TestAddonHTTPMCP(unittest.TestCase):
    def setUp(self) -> None:
        package = types.ModuleType("blender_mcp_addon")
        package.__path__ = [os.path.join(_REPO_DIR, "addon", "blender_mcp_addon")]
        sys.modules["blender_mcp_addon"] = package
        path = os.path.join(_REPO_DIR, "addon", "blender_mcp_addon", "mcp_http_server.py")
        spec = importlib.util.spec_from_file_location("blender_mcp_addon.mcp_http_server", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)

        self.module = module
        self.port = 19880
        self.module.start("127.0.0.1", self.port)
        time.sleep(0.1)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self) -> None:
        self.module.stop()

    def _post(self, payload: dict[str, object]) -> dict[str, object]:
        request = urllib.request.Request(
            "http://127.0.0.1:{:d}/".format(self.port),
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.opener.open(request, timeout=5) as response:
            value = json.loads(response.read().decode("utf-8"))
        assert isinstance(value, dict)
        return value

    def test_initialize_and_shared_tool_listing(self) -> None:
        initialized = self._post({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {},
        })
        self.assertEqual(initialized["result"]["serverInfo"]["name"], "blender-mcp-addon")

        listed = self._post({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        })
        names = {tool["name"] for tool in listed["result"]["tools"]}
        self.assertIn("execute_blender_code", names)
        self.assertIn("get_objects_summary", names)
        self.assertFalse(any(name.endswith("_for_cli") for name in names))

    def test_shared_api_document_search(self) -> None:
        response = self._post({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "search_api_docs",
                "arguments": {"query": "bpy.types.Object", "max_results": 3},
            },
        })
        self.assertFalse(response["result"].get("isError", False))


if __name__ == "__main__":
    unittest.main()
