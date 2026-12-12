# Blender MCP

## Overview

A lightweight MCP (Model Context Protocol) server for Blender.
It offers a natural language interface with Blender's Python API,
improving access to documentation, and allowing users to explore
and understand complex setups.

Read the documentation at [blender.org/lab/mcp-server](https://www.blender.org/lab/mcp-server/)

----

The project is deliberately small, maintainable, and does no more than
necessary. The shared `blmcp` package owns tool discovery, tool-code, prompts,
and documentation. The Blender add-on wraps that package with a local HTTP
transport and schedules tool execution on Blender's main thread.

The data flow is:
```
MCP Client  ⇐ Streamable HTTP ⇒  Blender Add-on HTTP MCP Server
```


## Blender Add-on

Located in ``addon/blender_mcp_addon/``.

A Blender extension that exposes `blmcp` over Streamable HTTP and executes
shared tool-code in a running Blender instance. It must be installed and
enabled for the MCP tools to work.

The add-on provides a preferences panel for configuring the host, port,
and an optional auto-start setting.

### MCP Client Configuration

Start Blender, enable the add-on, and start its HTTP MCP server from the
Preferences panel or with the Blender CLI command. The default endpoint is:

```
http://127.0.0.1:9876
```

Configure an MCP client that supports Streamable HTTP with the following
entry:

```json
{
  "mcpServers": {
    "blander-mcp-http": {
      "tools": ["*"],
      "type": "http",
      "url": "http://127.0.0.1:9876"
    }
  }
}
```

This configuration exposes every tool from the Blender add-on to the client.
The host and port must match the values configured in Blender preferences.
Only use a non-loopback host when the endpoint is intentionally reachable
from another machine.

### Functionality Overview

Note that this is intended to be a fairly minimal add-on.

Connectivity
   - Auto-start (optional), is non-blocking any issues can be viewed from the preferences.
   - Configurable polling intervals (active and idle rates) from preferences to avoid excessive overhead.
   - Client timeout protection - stalled connections are evicted.
   - Start/stop operators accessible from the preferences panel.
   - Deferred responses are supported only by the interactive add-on server;
     background mode requires requests to complete synchronously and rejects deferred results.




## Shared MCP Package

Located in ``mcp/blmcp/``. This package is the source of tool definitions,
tool-code, prompts, API documentation, and manual search. It provides both
the standalone MCP entry point and the add-on HTTP transport wrapper.

``mcp/blmcp/data/``
   Data files bundled with the package.

   - ``prompts.yml`` provides instructions sent to the LLM at
     connection time.
   - ``api/`` contains Blender Python API reference in RST format.
   - ``manual/`` contains Blender user manual excerpts in RST format.

``mcp/blmcp/tools/``
   Each tool is a single module, auto-discovered at startup.
   Modules ending in ``_toolcode`` contain code that runs inside
   Blender (sent to the add-on for execution) and are skipped during
   discovery.

``mcp/blmcp/tools_helpers/``
   Shared utilities used by tools. Tools should not import from each
   other; shared logic lives here instead.


### Tools

See [readme_tools.rst](readme_tools.rst) for the tools the MCP server exposes.
