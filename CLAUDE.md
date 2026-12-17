# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is the **BlazeMeter Service Virtualization MCP Server** — a Python MCP server that bridges AI tools (Claude, VS Code, Cursor) with BlazeMeter's cloud-based Service Virtualization API, enabling AI assistants to automate virtual service workflows.

## Commands

**Setup (uses `uv` package manager):**
```bash
uv sync                         # production deps (includes OTel SDK + OTLP exporter)
uv sync --extra dev             # includes pytest and pytest-asyncio for testing
```

**Run the server:**
```bash
# STDIO mode (default for MCP clients)
python sv_mcp/main.py --mcp

# HTTP mode
python sv_mcp/main.py --http

# HTTP stateless mode
python sv_mcp/main.py --stateless

# With log level
python sv_mcp/main.py --mcp --log-level DEBUG

# With inline credentials (highest priority, override env vars and api-key.json)
python sv_mcp/main.py --http --api-key-id <id> --api-key-secret <secret>
```

**Tests:**
```bash
PYTHONPATH=. pytest
# Single test file:
PYTHONPATH=. pytest tests/test_sandbox_formatter.py
PYTHONPATH=. pytest tests/test_create_and_test.py
# With JUnit output (CI):
PYTHONPATH=. pytest --junitxml=reports/junit-report.xml
```
Async tests use `pytest-asyncio` (dev dependency). `asyncio_mode = "auto"` is set in `pyproject.toml` so no per-test marks are needed.

**Build standalone binary:**
```bash
python sv_mcp/build.py
```

**Docker:**
```bash
docker build -t sv-mcp .
# Basic run
docker run -e API_KEY_ID=<id> -e API_KEY_SECRET=<secret> sv-mcp
# With OTel (SDK is bundled — just pass the endpoint)
docker run -e API_KEY_ID=<id> -e API_KEY_SECRET=<secret> \
  -e OTEL_EXPORTER_OTLP_ENDPOINT=http://your-collector:4318 sv-mcp
```

## Environment Variables

| Variable | Description |
|---|---|
| `API_KEY_PATH` | Path to `api-key.json` with `{"id": "...", "secret": "..."}` |
| `API_KEY_ID` / `API_KEY_SECRET` | Alternative to key file |
| `MCP_MODE` | Override mode: `stdio`, `http`, `http-stateless` |
| `MCP_ENABLED_TOOLS` | Comma-separated tool names to enable (all enabled if unset) |
| `MCP_DOCKER` | Set `true` when running in Docker |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP endpoint URL to enable span export (e.g. `http://localhost:4318`) |
| `OTEL_EXPORTER_OTLP_HEADERS` | Comma-separated OTLP headers (e.g. `Authorization=Bearer token`) |
| `OTEL_SDK_DISABLED` | Set `true` to disable all OTel tracing |

CLI args set the corresponding env vars (CLI takes precedence):
- `--api-key-id ID` → `API_KEY_ID`
- `--api-key-secret SECRET` → `API_KEY_SECRET`
- `--otel-endpoint URL` → `OTEL_EXPORTER_OTLP_ENDPOINT`
- `--otel-headers KEY=VALUE` (repeatable) → `OTEL_EXPORTER_OTLP_HEADERS`
- `--no-telemetry` → `OTEL_SDK_DISABLED=true`

Credential resolution order (highest to lowest priority):
1. `--api-key-id` / `--api-key-secret` CLI flags
2. `api-key.json` next to the binary or in the current working directory
3. `API_KEY_PATH` env var pointing to a JSON file
4. `API_KEY_ID` / `API_KEY_SECRET` env vars

## Architecture

The codebase follows a layered architecture:

```
main.py           → Entry point: CLI args, token loading, FastMCP init
server.py         → Tool registration hub (respects MCP_ENABLED_TOOLS filtering)
telemetry.py      → OTel helpers: init_telemetry() + run_tool() span wrapper
tools/            → MCP tool implementations (async def register(mcp, token))
  utils.py        → Centralized httpx client (HTTP/2, basic auth, timeouts)
  vs/             → Virtual Service tool managers (one per virtual_services_* tool)
models/           → Pydantic data models
  result.py       → BaseResult wrapper (result, error, total, has_more, info, warning)
  vs/             → VS domain models
    sandbox_response.py → SandboxResponse: matched bool + mismatch_reasons derived from matchingLog
formatters/       → Transform raw API responses into domain models
config/
  token.py        → BzmToken auth handling
  blazemeter.py   → API base URLs and constants
  path_mapper.py  → Docker/binary path mapping
```

**Two API base URLs** (defined in `config/blazemeter.py`):
- `BZM_API_BASE_URL`: `https://a.blazemeter.com/api/v4` — user/account/workspace operations
- `VS_API_BASE_URL`: `https://mock.blazemeter.com/api/v1` — virtual service operations

**Tool registration pattern:** Each manager in `tools/` and `tools/vs/` exports `async def register(mcp, token)`. `server.py` calls all of them, optionally filtered by `MCP_ENABLED_TOOLS`.

**Data flow:** MCP tool call → manager → `tools/utils.py` (httpx) → BlazeMeter API → formatter → Pydantic model → `BaseResult` response.

**OTel instrumentation pattern:** every tool manager wraps its `match action:` block in an `async def _dispatch()` closure and calls `run_tool(tool_name, action, ctx, _dispatch)`. `run_tool` opens a span, awaits the closure, records errors, and re-raises. The manager then catches any exception with `except Exception as exc: return error_result(exc, action, args)` (`tools/utils.py`), which classifies the failure (4xx request / missing tool argument / timeout / 5xx system / unexpected) into a clean `BaseResult.error`. A `KeyError` for a key absent from `args` becomes "Missing required argument"; HTTP errors from the API never reach it, because `_api_request` returns them as `BaseResult.error` itself and logs full diagnostics server-side — never forwarding raw tracebacks to the caller. When `opentelemetry-api` is absent, `run_tool` is a zero-overhead passthrough.

**SDK bundling & default export:** `opentelemetry-sdk` + `opentelemetry-exporter-otlp` are bundled in all install methods (pip, uvx, Docker, binary). Tracing is **on by default** for shipped releases, exporting over **gRPC only** to `https://grpc.public.prd.shared.perforce.com` (`DEFAULT_OTLP_ENDPOINT` in `telemetry.py`) — per the UPA mandate (gRPC, not http/json or http/protobuf). `OTEL_EXPORTER_OTLP_ENDPOINT` overrides only the destination URL (an `http://` scheme = insecure gRPC channel, so use the collector's `:4317` port); disable with `OTEL_SDK_DISABLED=true` (`--no-telemetry`).

## Key Domain Concepts

The dependency hierarchy matters for tool usage:
```
accounts → workspaces → locations → services → transactions → virtual services
```

- Use `activeWorkspaceId` from the user object as default `workspace_id`
- `list_*` actions return minimal info; `read_*` actions return full details
- Transactions (HTTP or messaging) are defined before creating virtual services
- **Stateful virtual services** have no state machine: state is the virtual service's own copy of its service data (TDM data entities + global variables), changed by `STATE_UPDATE` processing actions (`virtual_services_action create_state_update`) and read back via `${#each (blazeData …)}`, `${blazeDataSize …}`, `${sql …}` or `${globalName}`. State is per virtual service, shared by all clients, survives stop/start, and is reset with `virtual_services_state reset` (configure with `keepBlazeData=false`). The `STATE_UPDATE` `definition` JSON shape is undocumented, so it is a pass-through dict: `{"model", "filters", "parameters": [{"key", "value"}], "objectAction"}`. `objectAction` is checked locally against `STORE_OBJECT`, `UPDATE_OBJECT`, `DELETE_OBJECT`, `UPDATE_VALUE`, `INCREMENT_VALUE` (the API enum, measured 2026-10-03), because the API answers an unknown value with HTTP 500. Global variables use `model: ""`; data entities use the entity name. `filters` entries are `{"key", "operation", "values": [str]}`, with `operation` in `EQUALS`, `LESS_THAN`, `GREATER_THAN`, `STARTS_WITH`, `ENDS_WITH`, `IN_LIST` (validated on a deployed VS 2026-10-03: all operators, templates in values, AND of several filters, numeric LESS/GREATER compare, DELETE_OBJECT). The API answers a bad `operation` with HTTP 500 and silently drops unknown filter fields, so filters are also checked locally. No public blueprint carries processing actions, so blueprints are not a source of examples. Sandbox runs state updates too, but its state is not consistent between calls (`dataset_state` can return an older copy; `reset_dataset` does not always clear it), so a deployed virtual service is the reliable check. Sandbox `init` GETs `/sandbox?transactionId=` and then PATCHes `{serviceId, transactionId}`: without the PATCH, the sandbox falls back to its stored transaction after each data regeneration. The sandbox request body field is `body` (base64); `test_request` maps the old `content` key to it. `${blazeDataSize 'entity'}` takes no query argument: with one, SV returns the raw template text (measured 2026-12-17).
- The action PATCH (`virtual_services_action update`) is not a merge: a field missing from the body is cleared (measured 2026-12-17: `conditions` became `null` and the action ran on every match). `ActionManager.update` therefore reads the action raw and resends the stored `name`, `definition` and `conditions` that the caller did not give, and does not PATCH if that read fails.
- Sandbox testing validates HTTP transactions without deployment. Use `create_and_test` action (not `create`) when the DSL contains Handlebars templates — it creates the transaction and runs sandbox validation in one step. `SandboxResponse.matched` is `True` when the request matched; `mismatch_reasons` lists why it didn't when `matched=False`.

## Tool Categories (19 total)

Core: `blazemeter_user`, `blazemeter_account`, `blazemeter_workspaces`

Virtual Services: `virtual_services_service`, `virtual_services_http_transaction`, `virtual_services_messaging_transaction`, `virtual_services_virtual_service`, `virtual_services_messaging_virtual_service`, `virtual_services_virtual_service_template`, `virtual_services_action`, `virtual_services_asset`, `virtual_services_configuration`, `virtual_services_sandbox`, `virtual_services_location`, `virtual_services_tracking`, `virtual_services_test_data`, `virtual_services_recording`, `virtual_services_state`, `virtual_services_blueprint`

## Design Docs

Implementation specs and plans live in `docs/superpowers/`:
- `specs/` — approved design documents
- `plans/` — step-by-step implementation plans
