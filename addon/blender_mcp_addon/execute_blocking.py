# SPDX-FileCopyrightText: 2026 Blender Authors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Blocking execution loop for the MCP server.

Polls the shared HTTP MCP queue in ``blender --background`` mode where
``bpy.app.timers`` do not fire.

Background mode does not support deferred responses; requests must complete
before returning.
"""

__all__ = (
    "run",
)

import time

from . import mcp_http_server


def run() -> None:
    """
    Block polling client connections until the server stops.

    Catches ``KeyboardInterrupt`` so that Ctrl+C exits cleanly.
    """
    try:
        while mcp_http_server.is_running():
            mcp_http_server.poll()
            time.sleep(mcp_http_server.TIMER_INTERVAL_ACTIVE)
    except KeyboardInterrupt:
        pass
