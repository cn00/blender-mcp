# SPDX-FileCopyrightText: 2026 Blender Authors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Blender add-on transport and shared MCP tool registry."""

__all__ = (
    "AddonMCPServer",
)

import ast
import json
import os
import queue
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
_REQUEST_TIMEOUT = 300.0


class _Request:
    __slots__ = ("code", "strict_json", "event", "response")

    def __init__(self, code: str, strict_json: bool) -> None:
        self.code = code
        self.strict_json = strict_json
        self.event = threading.Event()
        self.response: dict[str, object] = {}


class _Tool:
    __slots__ = ("name", "description", "input_schema", "annotations")

    def __init__(
            self,
            name: str,
            description: str,
            input_schema: dict[str, object],
            annotations: dict[str, object],
    ) -> None:
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self.annotations = annotations


class AddonMCPServer:
    """Streamable HTTP MCP endpoint that schedules code on Blender's main thread."""

    def __init__(
            self,
            execute_code: Callable[[str, bool], dict[str, object]],
            host: str = DEFAULT_HOST,
            port: int = DEFAULT_PORT,
    ) -> None:
        self.host = host
        self.port = port
        self.execute_code = execute_code
        self._request_queue: queue.Queue[_Request] = queue.Queue()
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self._tools = self._discover_tools()

    def start(self, host: str | None = None, port: int | None = None) -> None:
        if self.is_running():
            raise RuntimeError("HTTP MCP server is already running")
        self.host = host if host is not None else self.host
        self.port = port if port is not None else self.port

        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _send_json(self, status: int, payload: object) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, MCP-Protocol-Version")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
                self.end_headers()
                self.wfile.write(data)

            def do_OPTIONS(self) -> None:
                self._send_json(204, {})

            def do_POST(self) -> None:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    message = json.loads(self.rfile.read(length).decode("utf-8"))
                except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as ex:
                    self._send_json(400, {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": str(ex)},
                    })
                    return

                if isinstance(message, list):
                    responses = []
                    for item in message:
                        if isinstance(item, dict):
                            response = owner._jsonrpc(
                                str(item.get("method", "")),
                                item.get("params") if isinstance(item.get("params"), dict) else None,
                                item.get("id"),
                            )
                            if response:
                                responses.append(response)
                    self._send_json(200, responses)
                    return

                if not isinstance(message, dict):
                    self._send_json(400, {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid Request"},
                    })
                    return

                params = message.get("params")
                response = owner._jsonrpc(
                    str(message.get("method", "")),
                    params if isinstance(params, dict) else None,
                    message.get("id"),
                )
                self._send_json(200, response)

            def do_GET(self) -> None:
                self._send_json(405, {"error": "Streamable HTTP POST endpoint only"})

            def do_DELETE(self) -> None:
                self._send_json(200, {})

            def log_message(self, format: str, *args: object) -> None:
                del format, args

        self._http_server = ThreadingHTTPServer((self.host, self.port), Handler)

        def serve() -> None:
            assert self._http_server is not None
            self._http_server.serve_forever(poll_interval=0.1)

        self._http_thread = threading.Thread(target=serve, name="blender-mcp-http", daemon=True)
        self._http_thread.start()

    def stop(self) -> None:
        server = self._http_server
        self._http_server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if self._http_thread is not None:
            self._http_thread.join(timeout=2.0)
        self._http_thread = None

    def is_running(self) -> bool:
        return self._http_server is not None

    def poll(self) -> bool:
        try:
            request = self._request_queue.get_nowait()
        except queue.Empty:
            return False

        try:
            request.response = self.execute_code(request.code, request.strict_json)
        except Exception:
            request.response = {"status": "error", "message": traceback.format_exc()}
        request.event.set()
        return True

    def execute(self, code: str, strict_json: bool) -> dict[str, object]:
        request = _Request(code, strict_json)
        self._request_queue.put(request)
        if not request.event.wait(_REQUEST_TIMEOUT):
            return {"status": "error", "message": "Timed out waiting for Blender to execute the request"}
        return request.response

    def _discover_tools(self) -> dict[str, _Tool]:
        tools_dir = os.path.join(os.path.dirname(__file__), "tools")
        tools: dict[str, _Tool] = {}
        if not os.path.isdir(tools_dir):
            return tools

        for filename in sorted(os.listdir(tools_dir)):
            if not filename.endswith(".py"):
                continue
            if filename in ("__init__.py",) or filename.endswith("_toolcode.py"):
                continue
            if filename.startswith("_template_"):
                continue
            path = os.path.join(tools_dir, filename)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    tree = ast.parse(fh.read(), filename=path)
            except (OSError, SyntaxError):
                continue

            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef):
                    continue
                if not any(
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "tool"
                    for decorator in node.decorator_list
                ):
                    continue

                properties: dict[str, object] = {}
                required: list[str] = []
                default_count = len(node.args.defaults)
                first_default = len(node.args.args) - default_count
                for index, arg in enumerate(node.args.args):
                    if arg.arg in ("self", "cls"):
                        continue
                    properties[arg.arg] = {"type": self._annotation_type(arg.annotation)}
                    if index >= first_default:
                        continue
                    required.append(arg.arg)

                for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
                    properties[arg.arg] = {"type": self._annotation_type(arg.annotation)}
                    if default is None:
                        required.append(arg.arg)

                if node.name.endswith("_for_cli"):
                    continue

                description = ast.get_docstring(node) or "MCP tool"
                tools[node.name] = _Tool(
                    node.name,
                    description,
                    {
                        "type": "object",
                        "properties": properties,
                        "required": required,
                        "additionalProperties": False,
                    },
                    {"title": node.name.replace("_", " ").title(), "readOnlyHint": True},
                )
        return tools

    @staticmethod
    def _annotation_type(annotation: ast.expr | None) -> str:
        if isinstance(annotation, ast.Name):
            return {
                "str": "string",
                "int": "integer",
                "float": "number",
                "bool": "boolean",
                "dict": "object",
                "list": "array",
            }.get(annotation.id, "string")
        if isinstance(annotation, ast.Subscript):
            if isinstance(annotation.value, ast.Name) and annotation.value.id in ("list", "dict"):
                return "array" if annotation.value.id == "list" else "object"
        return "string"

    def _tool_metadata(self) -> list[dict[str, object]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.input_schema,
                "annotations": tool.annotations,
            }
            for tool in self._tools.values()
        ]

    def _tool_result(self, result: dict[str, object]) -> dict[str, object]:
        if result.get("status") == "error":
            return {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": True,
            }
        payload = result.get("result", result)
        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "structuredContent": payload if isinstance(payload, dict) else {"value": payload},
        }

    def _toolcode(self, name: str, arguments: dict[str, object]) -> str:
        tool_dir = os.path.dirname(__file__)
        path = os.path.join(tool_dir, "tools", name + "_toolcode.py")
        if not os.path.isfile(path):
            return ""
        with open(path, "r", encoding="utf-8") as fh:
            code = fh.read()

        include_prefix = "# @include_begin: "
        include_end = "# @include_end"
        include_dir = os.path.dirname(path)
        lines = code.splitlines(True)
        output: list[str] = []
        skipping = False
        for line in lines:
            if line.startswith(include_prefix):
                include_name = line[len(include_prefix):].strip()
                include_path = os.path.join(include_dir, include_name)
                with open(include_path, "r", encoding="utf-8") as fh:
                    output.append(fh.read())
                skipping = True
            elif skipping:
                if line.startswith(include_end):
                    skipping = False
            else:
                output.append(line)

        code = "".join(output)
        code = code.replace("__BLMCP_PARAMS__", repr(arguments or None))
        return code + (
            "\n_params = None\n"
            "if 'Params' in globals():\n"
            "    _params = Params(**{arguments!r})\n"
            "elif {arguments!r}:\n"
            "    _params = {arguments!r}\n"
            "_rv = main(_params)\n"
            "if callable(_rv):\n"
            "    check_is_finished = _rv\n"
            "    result = {{}}\n"
            "else:\n"
            "    result = _rv._asdict()\n"
        ).format(arguments=arguments)

    def _call_tool(self, name: str, arguments: dict[str, object]) -> dict[str, object]:
        if name == "execute_blender_code":
            code = str(arguments.get("code", ""))
            return self._tool_result(self.execute(code, strict_json=False))

        if name == "get_python_api_docs":
            identifier = str(arguments.get("identifier", ""))
            root = os.path.join(os.path.dirname(__file__), "data", "api")
            candidates = [os.path.join(root, identifier + ".rst"), os.path.join(root, *identifier.split(".")) + ".rst"]
            for path in candidates:
                if os.path.isfile(path):
                    with open(path, "r", encoding="utf-8") as fh:
                        return self._tool_result({"status": "ok", "result": {"identifier": identifier, "text": fh.read()[:20000]}})
            return self._tool_result({"status": "ok", "result": {"identifier": identifier, "error": "Documentation not found"}})

        if name in ("search_api_docs", "search_manual_docs"):
            try:
                from blmcp.tools_helpers.rst_doc_search import search
                scope = "api" if name == "search_api_docs" else "manual"
                result = search(
                    query=str(arguments.get("query", "")),
                    scope=scope,
                    max_results=int(arguments.get("max_results", 20)),
                    context=int(arguments.get("context", 0)),
                    index=arguments.get("index") if isinstance(arguments.get("index"), int) else None,
                )
                return self._tool_result({"status": "ok", "result": result})
            except Exception:
                return self._tool_result({"status": "error", "message": traceback.format_exc()})

        code = self._toolcode(name, arguments)
        if code:
            return self._tool_result(self.execute(code, strict_json=True))
        return self._tool_result({"status": "error", "message": "Unknown tool: " + name})

    def _jsonrpc(self, method: str, params: dict[str, object] | None, request_id: object) -> dict[str, object]:
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "blender-mcp-addon", "version": "1.0.0"},
                "instructions": "You have direct access to the running Blender instance.",
            }
        elif method == "notifications/initialized" or method.startswith("notifications/"):
            return {}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self._tool_metadata()}
        elif method == "tools/call":
            params = params or {}
            name = str(params.get("name", ""))
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict):
                result = {"content": [{"type": "text", "text": "arguments must be an object"}], "isError": True}
            elif name not in self._tools:
                result = {"content": [{"type": "text", "text": "Unknown tool: " + name}], "isError": True}
            else:
                result = self._call_tool(name, arguments)
        else:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found: " + method}}

        if request_id is None:
            return {}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
