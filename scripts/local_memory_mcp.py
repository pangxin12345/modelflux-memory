#!/usr/bin/env python3
"""Zero-dependency stdio MCP server for modelflux-memory `local-bge` mode.

Supports BOTH newline-delimited JSON-RPC and `Content-Length:` framed JSON-RPC
on stdin/stdout so it works cleanly across Claude Code, Codex, Antigravity,
WorkBuddy, and DSH. Diagnostic logs go strictly to stderr (never stdout).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from local_memory_engine import (  # noqa: E402
    DEFAULT_CONFIG_PATH,
    ENGINE_VERSION,
    LocalMemoryStore,
    MemoryEngineError,
    load_runtime_settings,
)

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_NAME = "modelflux-memory-local-bge"

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "search_memory_facts",
        "description": (
            "Search the local bi-temporal SQLite memory graph using Model Flux bge-m3 embeddings "
            "and bge-reranker-v2-m3 reranking. Pass concise keywords (2-5 terms). "
            "Use optional `as_of` ISO timestamp to query historical state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Concise search query (2-5 entity/topic words)."},
                "top_k": {"type": "integer", "default": 8, "minimum": 1, "maximum": 50},
                "as_of": {"type": ["string", "null"], "description": "Optional ISO timestamp for historical lookup."},
                "use_rerank": {"type": "boolean", "default": True},
            },
            "required": ["query"],
        },
    },
    {
        "name": "add_triplet",
        "description": (
            "[PREFERRED] Directly store a structured (subject, relation, object, fact) memory in the "
            "local bi-temporal SQLite graph. Agents with their own LLM (WorkBuddy DeepSeek, Claude Code, "
            "Codex, Antigravity) should extract the triplet themselves and call this tool — ZERO cloud "
            "LLM calls are made; only Model Flux bge-m3 embedding is called. Automatically supersedes "
            "conflicting active facts with the same (subject, relation) while preserving history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_node_name": {"type": "string", "description": "Fact subject entity."},
                "edge_name": {"type": "string", "description": "Concise relation label (e.g. USES_DATABASE)."},
                "target_node_name": {"type": "string", "description": "Fact object entity."},
                "fact": {"type": "string", "description": "1-3 sentence durable fact (<=2000 chars, no secrets)."},
                "tags": {"type": "string", "default": ""},
                "valid_at": {"type": ["string", "null"], "description": "Optional ISO effective timestamp."},
            },
            "required": ["source_node_name", "edge_name", "target_node_name", "fact"],
        },
    },
    {
        "name": "add_memory",
        "description": (
            "Store a concise memory note (<=2000 chars, no secrets). By default stores directly and "
            "indexes with Model Flux bge-m3 (ZERO cloud LLM calls). Set use_llm_fallback=true ONLY "
            "when the client has no LLM of its own and wants cloud triplet extraction."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short topic/title for the note."},
                "episode_body": {"type": "string", "description": "1-3 concise durable sentences (no secrets/logs)."},
                "tags": {"type": "string", "default": ""},
                "use_llm_fallback": {"type": "boolean", "default": False},
            },
            "required": ["name", "episode_body"],
        },
    },
    {
        "name": "list_all_memories",
        "description": "List stored memories ordered newest-first with pagination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_invalid": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200},
                "offset": {"type": "integer", "default": 0, "minimum": 0},
            },
        },
    },
    {
        "name": "delete_entity_edge",
        "description": "Forget a memory fact by ID (soft-invalidates history by default; hard_delete removes row).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "uuid": {"type": "string", "description": "Fact ID to invalidate or delete."},
                "hard_delete": {"type": "boolean", "default": False},
            },
            "required": ["uuid"],
        },
    },
    {
        "name": "get_status",
        "description": "Return local-bge DB counts, models, endpoint, and masked key status.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "export_memories",
        "description": "Export local memories as portable Markdown or JSON.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["markdown", "json"], "default": "markdown"},
                "include_invalid": {"type": "boolean", "default": True},
            },
        },
    },
]


def _read_message(stream: BinaryIO) -> tuple[dict[str, Any] | None, str]:
    """Read one JSON-RPC message; return `(obj, framing)` where framing is 'content-length' or 'ndjson'."""
    while True:
        line = stream.readline()
        if not line:
            return None, "ndjson"
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                content_length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            while True:
                header_line = stream.readline()
                if not header_line or header_line in (b"\r\n", b"\n"):
                    break
            body = stream.read(content_length)
            if not body:
                return None, "content-length"
            return json.loads(body.decode("utf-8")), "content-length"
        return json.loads(stripped.decode("utf-8")), "ndjson"


def _write_message(stream: BinaryIO, payload: dict[str, Any], framing: str) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if framing == "content-length":
        header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
        stream.write(header + raw)
    else:
        stream.write(raw + b"\n")
    stream.flush()


def _text_result(data: Any, is_error: bool = False) -> dict[str, Any]:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _dispatch_tool(store: LocalMemoryStore, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "search_memory_facts":
            res = store.search_memory_facts(
                query=str(arguments.get("query") or ""),
                top_k=int(arguments.get("top_k", 8)),
                as_of=arguments.get("as_of"),
                use_rerank=bool(arguments.get("use_rerank", True)),
            )
            return _text_result(res)
        if name == "add_triplet":
            res = store.add_triplet(
                subject=str(arguments.get("source_node_name") or ""),
                relation=str(arguments.get("edge_name") or ""),
                obj=str(arguments.get("target_node_name") or ""),
                fact=str(arguments.get("fact") or ""),
                tags=str(arguments.get("tags") or ""),
                valid_at=arguments.get("valid_at"),
                source="agent-triplet",
            )
            return _text_result(res)
        if name == "add_memory":
            res = store.add_memory(
                name=str(arguments.get("name") or ""),
                episode_body=str(arguments.get("episode_body") or ""),
                tags=str(arguments.get("tags") or ""),
                use_llm_fallback=bool(arguments.get("use_llm_fallback", False)),
            )
            return _text_result(res)
        if name == "list_all_memories":
            res = store.list_all_memories(
                include_invalid=bool(arguments.get("include_invalid", False)),
                limit=int(arguments.get("limit", 50)),
                offset=int(arguments.get("offset", 0)),
            )
            return _text_result(res)
        if name == "delete_entity_edge":
            res = store.delete_entity_edge(
                fact_id=str(arguments.get("uuid") or ""),
                hard_delete=bool(arguments.get("hard_delete", False)),
            )
            return _text_result(res)
        if name == "get_status":
            return _text_result(store.get_status())
        if name == "export_memories":
            out = store.export_memories(
                fmt=str(arguments.get("format") or "markdown"),
                include_invalid=bool(arguments.get("include_invalid", True)),
            )
            return _text_result(out)
        return _text_result({"error": "unknown_tool", "message": f"Unknown tool: {name}"}, is_error=True)
    except MemoryEngineError as exc:
        return _text_result(exc.to_dict(), is_error=True)
    except Exception as exc:
        return _text_result({"error": "internal_error", "message": str(exc)}, is_error=True)


def handle_request(store: LocalMemoryStore, msg: dict[str, Any]) -> dict[str, Any] | None:
    method = str(msg.get("method") or "")
    msg_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications have no id and expect no response.
    if msg_id is None and method.startswith("notifications/"):
        return None
    if method == "notifications/initialized":
        return None

    if method == "initialize":
        core_summary = store.get_core_memory_summary(max_chars=4000)
        instructions = (
            "modelflux-memory local-bge mode: You already have your own LLM, so extract concise "
            "(subject, relation, object, fact) triplets yourself and prefer `add_triplet` "
            "(zero cloud LLM calls; Model Flux only provides bge-m3 embedding and bge-reranker-v2-m3 reranking). "
            "Recall facts first with `search_memory_facts` before architecture/debugging work. "
            "Never store secrets or raw logs."
        )
        if core_summary:
            instructions = f"{instructions}\n\n{core_summary}"
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": ENGINE_VERSION},
                "instructions": instructions,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS_SCHEMA}}
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": _dispatch_tool(store, tool_name, arguments),
        }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(store: LocalMemoryStore, stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer
    while True:
        try:
            msg, framing = _read_message(in_stream)
        except json.JSONDecodeError as exc:
            print(f"[{SERVER_NAME}] JSON parse error: {exc}", file=sys.stderr)
            continue
        except Exception as exc:
            print(f"[{SERVER_NAME}] Read error: {exc}", file=sys.stderr)
            break
        if msg is None:
            break
        try:
            resp = handle_request(store, msg)
        except Exception as exc:
            print(f"[{SERVER_NAME}] Handler error: {exc}", file=sys.stderr)
            resp = {
                "jsonrpc": "2.0",
                "id": msg.get("id"),
                "error": {"code": -32603, "message": str(exc)},
            }
        if resp is not None:
            _write_message(out_stream, resp, framing)
    return 0


def main() -> int:
    config_path = DEFAULT_CONFIG_PATH
    settings = load_runtime_settings(config_path=config_path)
    store = LocalMemoryStore(
        db_path=settings["db_path"],
        api_base_url=settings["api_base_url"],
        api_key=settings["api_key"],
        embed_model=settings["embed_model"],
        rerank_model=settings["rerank_model"],
        fallback_llm_model=settings["llm_model"],
        timeout=settings["timeout"],
    )
    try:
        return serve_stdio(store)
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
