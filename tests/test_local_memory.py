#!/usr/bin/env python3
"""Unit and stdio MCP protocol tests for modelflux-memory local-bge engine."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import local_memory_engine as eng  # noqa: E402


def _fake_embed(text: str) -> list[float]:
    t = text.lower()
    return [
        2.0 if ("postgres" in t or "数据库" in t or "db" in t) else 0.1,
        2.0 if "17" in t else 0.0,
        2.0 if "15" in t else 0.0,
        2.0 if ("auth" in t or "bearer" in t or "鉴权" in t) else 0.1,
    ]


class _MockBGEHandler(BaseHTTPRequestHandler):
    auth_ok = True
    embed_calls = 0
    rerank_calls = 0
    llm_calls = 0

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802
        auth = self.headers.get("Authorization", "")
        if not self.auth_ok or auth != "Bearer sk-local-bge-test":
            self._send_json(401, {"error": {"message": "Unauthorized"}})
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))

        if self.path == "/v1/embeddings":
            _MockBGEHandler.embed_calls += 1
            inputs = body.get("input") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            data = [
                {"object": "embedding", "index": i, "embedding": _fake_embed(str(txt))}
                for i, txt in enumerate(inputs)
            ]
            self._send_json(200, {"object": "list", "model": body.get("model"), "data": data})
            return

        if self.path == "/v1/rerank":
            _MockBGEHandler.rerank_calls += 1
            query = str(body.get("query") or "").lower()
            docs = body.get("documents") or []
            top_n = int(body.get("top_n", len(docs)))
            scored = []
            for idx, doc in enumerate(docs):
                d = str(doc).lower()
                score = 0.1
                if ("17" in query and "17" in d) or ("数据库" in query and "postgres" in d) or ("db" in query and "postgres" in d):
                    score += 0.8
                if "17" in d:
                    score += 0.08
                if "auth" in query and "bearer" in d:
                    score += 0.85
                scored.append({"index": idx, "relevance_score": round(score, 4)})
            scored.sort(key=lambda x: x["relevance_score"], reverse=True)
            self._send_json(200, {"results": scored[:top_n]})
            return

        if self.path == "/v1/chat/completions":
            _MockBGEHandler.llm_calls += 1
            triplets = [
                {
                    "subject": "billing-api",
                    "relation": "USES_AUTH",
                    "object": "Bearer JWT",
                    "fact": "billing-api requires Bearer JWT authentication on all public endpoints.",
                }
            ]
            self._send_json(
                200,
                {
                    "choices": [
                        {"message": {"role": "assistant", "content": json.dumps(triplets, ensure_ascii=False)}}
                    ]
                },
            )
            return

        self._send_json(404, {"error": "not found"})


class LocalMemoryEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockBGEHandler)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}/v1"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        _MockBGEHandler.auth_ok = True
        _MockBGEHandler.embed_calls = 0
        _MockBGEHandler.rerank_calls = 0
        _MockBGEHandler.llm_calls = 0

    def test_bitemporal_triplet_supersede_and_zero_llm_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            store = eng.LocalMemoryStore(
                db_path=db,
                api_base_url=self.base_url,
                api_key="sk-local-bge-test",
            )
            try:
                old = store.add_triplet(
                    subject="project-api",
                    relation="USES_DATABASE",
                    obj="PostgreSQL 15",
                    fact="project-api production DB uses PostgreSQL 15.",
                    valid_at="2026-11-01T00:00:00Z",
                )
                new = store.add_triplet(
                    subject="project-api",
                    relation="USES_DATABASE",
                    obj="PostgreSQL 17",
                    fact="project-api production DB upgraded to PostgreSQL 17.",
                    valid_at="2027-01-02T00:00:00Z",
                )
                self.assertIn(old["id"], new["superseded_ids"])
                self.assertEqual(_MockBGEHandler.llm_calls, 0)

                # Add a second active fact so rerank is triggered (>1 candidate)
                store.add_triplet(
                    subject="project-api",
                    relation="USES_AUTH",
                    obj="Bearer Token",
                    fact="project-api uses Bearer token auth for external requests.",
                    valid_at="2026-12-01T00:00:00Z",
                )
                res_now = store.search_memory_facts("project-api 数据库 db")
                self.assertTrue(res_now["reranked"])
                self.assertEqual(res_now["facts"][0]["object"], "PostgreSQL 17")
                self.assertEqual(_MockBGEHandler.llm_calls, 0)
                self.assertGreater(_MockBGEHandler.embed_calls, 0)
                self.assertGreater(_MockBGEHandler.rerank_calls, 0)

                # Historical as_of query must return PostgreSQL 15
                res_hist = store.search_memory_facts("project-api db", as_of="2026-12-15T00:00:00Z")
                objs = [f["object"] for f in res_hist["facts"]]
                self.assertIn("PostgreSQL 15", objs)
                self.assertNotIn("PostgreSQL 17", objs)
            finally:
                store.close()

    def test_add_memory_default_vs_llm_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            store = eng.LocalMemoryStore(
                db_path=db,
                api_base_url=self.base_url,
                api_key="sk-local-bge-test",
            )
            try:
                direct = store.add_memory("deploy-note", "Use rolling deploy for staging.")
                self.assertFalse(direct["llm_called"])
                self.assertEqual(_MockBGEHandler.llm_calls, 0)

                fb = store.add_memory(
                    "billing-auth",
                    "billing-api requires Bearer JWT auth.",
                    use_llm_fallback=True,
                )
                self.assertTrue(fb["llm_called"])
                self.assertEqual(_MockBGEHandler.llm_calls, 1)
                self.assertEqual(fb["facts"][0]["subject"], "billing-api")
                self.assertEqual(fb["facts"][0]["source"], "llm-fallback")
            finally:
                store.close()

    def test_secret_guard_and_length_limit_block_before_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            store = eng.LocalMemoryStore(
                db_path=db,
                api_base_url=self.base_url,
                api_key="sk-local-bge-test",
            )
            try:
                fake_secret = "sk-" + "1234567890abcdefghij"
                with self.assertRaises(eng.MemoryEngineError) as ctx1:
                    store.add_triplet("svc", "HAS_KEY", "prod", f"token is {fake_secret}")
                self.assertEqual(ctx1.exception.code, "secret_detected")
                self.assertEqual(_MockBGEHandler.embed_calls, 0)

                with self.assertRaises(eng.MemoryEngineError) as ctx2:
                    store.add_memory("too-long", "a" * (eng.MAX_FACT_CHARS + 1))
                self.assertEqual(ctx2.exception.code, "limit_exceeded")
                self.assertEqual(_MockBGEHandler.embed_calls, 0)

                self.assertEqual(store.list_all_memories()["total"], 0)
            finally:
                store.close()

    def test_list_pagination_forget_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            store = eng.LocalMemoryStore(
                db_path=db,
                api_base_url=self.base_url,
                api_key="sk-local-bge-test",
            )
            try:
                f1 = store.add_triplet("svc-a", "ROLE", "gateway", "svc-a is API gateway")
                f2 = store.add_triplet("svc-b", "ROLE", "worker", "svc-b is background worker")
                page = store.list_all_memories(limit=1, offset=0)
                self.assertEqual(page["total"], 2)
                self.assertEqual(len(page["items"]), 1)

                del_soft = store.delete_entity_edge(f1["id"], hard_delete=False)
                self.assertTrue(del_soft["deleted"])
                self.assertEqual(store.list_all_memories(include_invalid=False)["total"], 1)
                self.assertEqual(store.list_all_memories(include_invalid=True)["total"], 2)

                md = store.export_memories(fmt="markdown", include_invalid=True)
                self.assertIn("Active Facts", md)
                self.assertIn("Superseded / Expired History", md)
                self.assertIn("svc-b", md)
                self.assertIn("svc-a", md)

                js = json.loads(store.export_memories(fmt="json", include_invalid=False))
                self.assertEqual(js["total"], 1)

                del_hard = store.delete_entity_edge(f2["id"], hard_delete=True)
                self.assertEqual(del_hard["mode"], "hard")
                self.assertEqual(store.list_all_memories(include_invalid=True)["total"], 1)
            finally:
                store.close()

    def test_check_bge_connectivity_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.db"
            _MockBGEHandler.auth_ok = True
            code, lines = eng.check_bge_connectivity(self.base_url, "sk-local-bge-test", db_path=db)
            self.assertEqual(code, 0)
            self.assertTrue(any("Embedding API ready" in l for l in lines))
            self.assertTrue(any("Rerank API ready" in l for l in lines))

            _MockBGEHandler.auth_ok = False
            code_bad, _ = eng.check_bge_connectivity(self.base_url, "sk-bad", db_path=db)
            self.assertEqual(code_bad, 3)

            code_missing, _ = eng.check_bge_connectivity(self.base_url, None, db_path=db)
            self.assertEqual(code_missing, 3)

    def test_stdio_mcp_server_ndjson_and_content_length(self) -> None:
        mcp_script = str(SCRIPT_DIR / "local_memory_mcp.py")
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mcp.db"
            env = {
                **os.environ,
                "MODELFLUX_API_BASE_URL": self.base_url,
                "MODELFLUX_API_KEY": "sk-local-bge-test",
                "MODELFLUX_MEMORY_DB": str(db),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            # 1) Newline-delimited JSON-RPC
            reqs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "add_triplet",
                        "arguments": {
                            "source_node_name": "[铁律规则] repo",
                            "edge_name": "AUTH_RULE",
                            "target_node_name": "Bearer",
                            "fact": "[铁律规则] All public routes require Bearer auth.",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "search_memory_facts", "arguments": {"query": "auth bearer"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "get_status", "arguments": {}},
                },
            ]
            payload = ("\n".join(json.dumps(r) for r in reqs) + "\n").encode("utf-8")
            proc = subprocess.run([sys.executable, mcp_script], input=payload, capture_output=True, env=env, check=True)
            lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), 5)  # notification sends no response
            self.assertIn("add_triplet", lines[0]["result"]["instructions"])
            tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
            self.assertEqual(len(tool_names), 7)
            self.assertFalse(lines[2]["result"]["isError"])
            self.assertIn("All public routes require Bearer auth", lines[3]["result"]["content"][0]["text"])
            status_obj = json.loads(lines[4]["result"]["content"][0]["text"])
            self.assertEqual(status_obj["active_count"], 1)
            self.assertEqual(_MockBGEHandler.llm_calls, 0)

            # 2) Content-Length framing (initialize should now include pinned core memory!)
            init_bytes = json.dumps({"jsonrpc": "2.0", "id": 10, "method": "initialize", "params": {}}).encode("utf-8")
            framed = f"Content-Length: {len(init_bytes)}\r\n\r\n".encode("ascii") + init_bytes
            proc2 = subprocess.run([sys.executable, mcp_script], input=framed, capture_output=True, env=env, check=True)
            out = proc2.stdout
            self.assertTrue(out.startswith(b"Content-Length:"))
            _, body = out.split(b"\r\n\r\n", 1)
            resp = json.loads(body.decode("utf-8"))
            self.assertIn("[铁律规则]", resp["result"]["instructions"])


if __name__ == "__main__":
    unittest.main()
