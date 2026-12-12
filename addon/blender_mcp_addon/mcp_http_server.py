# SPDX-FileCopyrightText: 2026 Blender Authors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Add-on adapter for the shared blmcp HTTP MCP server."""

__all__ = (
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "TIMER_INTERVAL_ACTIVE",
    "is_running",
    "poll",
    "start",
    "stop",
    "timer_idle_interval",
    "timer_idle_reset",
    "timer_internal_vars_calc",
)

import json
import os
import sys
import traceback

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
TIMER_INTERVAL_ACTIVE = 0.05
_TIMER_INTERVAL_IDLE = 1.0
_idle_countdown_reset = 100
_idle_countdown = 100
use_log = False

_server = None


def _ensure_blmcp_on_path() -> None:
    addon_dir = os.path.dirname(os.path.abspath(__file__))
    vendor_dir = os.path.join(addon_dir, "_vendor")
    if os.path.isdir(vendor_dir) and vendor_dir not in sys.path:
        sys.path.insert(0, vendor_dir)
        return

    addon_root = os.path.dirname(addon_dir)
    repo_root = os.path.dirname(addon_root)
    mcp_dir = os.path.join(repo_root, "mcp")
    if os.path.isdir(mcp_dir) and mcp_dir not in sys.path:
        sys.path.insert(0, mcp_dir)


def _execute_code(code: str, strict_json: bool) -> dict[str, object]:
    from .capture_output import CaptureOutput
    from .weak_sandbox import WeakSandboxForLLM

    namespace: dict[str, object] = {"result": {}}
    with CaptureOutput() as captured, WeakSandboxForLLM():
        try:
            exec(code, namespace)
        except Exception:
            response: dict[str, object] = {"status": "error", "message": traceback.format_exc()}
            if captured.stdout:
                response["stdout"] = captured.stdout
            if captured.stderr:
                response["stderr"] = captured.stderr
            return response

    result = namespace["result"]
    if not isinstance(result, dict):
        response = {
            "status": "error",
            "message": "The `result` variable must be a dict, not {:s}".format(type(result).__name__),
        }
    else:
        if strict_json:
            try:
                json.dumps(result)
            except (TypeError, ValueError) as ex:
                response = {"status": "error", "message": "The `result` value is not JSON-serializable: {:s}".format(str(ex))}
            else:
                response = {"status": "ok", "result": result}
        else:
            result = json.loads(json.dumps(result, default=repr))
            response = {"status": "ok", "result": result}
    if captured.stdout:
        response["stdout"] = captured.stdout
    if captured.stderr:
        response["stderr"] = captured.stderr
    return response


def _get_server():
    global _server
    if _server is None:
        _ensure_blmcp_on_path()
        from blmcp.addon_server import AddonMCPServer  # pylint: disable=import-error,import-outside-toplevel
        _server = AddonMCPServer(_execute_code, DEFAULT_HOST, DEFAULT_PORT)
    return _server


def start(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    _get_server().start(host, port)


def stop() -> None:
    if _server is not None:
        _server.stop()


def is_running() -> bool:
    return _server is not None and _server.is_running()


def poll() -> bool:
    return _server is not None and _server.poll()


def timer_internal_vars_calc(
        active: float | None = None,
        idle: float | None = None,
        idle_delay: float | None = None,
) -> None:
    global TIMER_INTERVAL_ACTIVE, _TIMER_INTERVAL_IDLE, _idle_countdown, _idle_countdown_reset
    if active is not None:
        TIMER_INTERVAL_ACTIVE = active
    if idle is not None:
        _TIMER_INTERVAL_IDLE = idle
    if idle_delay is not None:
        _idle_countdown_reset = max(1, int(idle_delay / (active or TIMER_INTERVAL_ACTIVE)))
    else:
        _idle_countdown_reset = 100
    _idle_countdown = _idle_countdown_reset


def timer_idle_reset() -> None:
    global _idle_countdown
    _idle_countdown = _idle_countdown_reset


def timer_idle_interval() -> float:
    global _idle_countdown
    if _idle_countdown > 0:
        _idle_countdown -= 1
        return TIMER_INTERVAL_ACTIVE
    return _TIMER_INTERVAL_IDLE
