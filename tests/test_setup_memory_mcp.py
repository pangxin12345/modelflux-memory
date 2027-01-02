#!/usr/bin/env python3
"""Unit tests for modelflux-memory setup_memory_mcp.py."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import setup_memory_mcp as mod  # noqa: E402


class _MockMCPHandler(BaseHTTPRequestHandler):
    mode = "ready"  # "ready" | "disabled" | "unauth"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: dict, extra_headers: dict | None = None) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/memory/public-status":
            if self.mode == "disabled":
                self._send_json(200, {"success": True, "data": {"enabled": False, "status": "unconfigured"}})
            else:
                self._send_json(200, {"success": True, "data": {"enabled": True, "status": "healthy"}})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/mcp/memory":
            self._send_json(404, {"error": "not found"})
            return
        auth = self.headers.get("Authorization", "")
        if self.mode == "unauth" or auth != "Bearer sk-valid-test-key":
            self._send_json(401, {"jsonrpc": "2.0", "id": None, "error": {"code": -32001, "message": "Unauthorized"}})
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        method = body.get("method")
        if method == "initialize":
            self._send_json(
                200,
                {"jsonrpc": "2.0", "id": body.get("id"), "result": {"protocolVersion": "2025-03-26", "capabilities": {}}},
                {"Mcp-Session-Id": "sess-123"},
            )
        elif method == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
        elif method == "tools/list":
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": body.get("id"),
                    "result": {
                        "tools": [
                            {"name": "add_memory"},
                            {"name": "search_memory_facts"},
                            {"name": "search_nodes"},
                            {"name": "delete_entity_edge"},
                            {"name": "delete_episode"},
                            {"name": "get_entity_edge"},
                            {"name": "get_episodes"},
                            {"name": "summarize_saga"},
                            {"name": "build_communities"},
                            {"name": "add_triplet"},
                            {"name": "get_episode_entities"},
                            {"name": "clear_graph"},
                            {"name": "get_status"},
                        ]
                    },
                },
            )
        else:
            self._send_json(400, {"error": "unknown method"})


class SetupMemoryMCPTests(unittest.TestCase):
    def test_normalize_endpoint(self) -> None:
        self.assertEqual(mod.normalize_endpoint(), "https://modelflux.cn/mcp/memory")
        self.assertEqual(mod.normalize_endpoint(base_url="https://modelflux.cn/"), "https://modelflux.cn/mcp/memory")
        self.assertEqual(mod.normalize_endpoint(base_url="https://modelflux.cn/v1"), "https://modelflux.cn/mcp/memory")
        self.assertEqual(
            mod.normalize_endpoint(endpoint="https://example.com/mcp/memory/"),
            "https://example.com/mcp/memory",
        )
        with self.assertRaises(mod.ConfigError):
            mod.normalize_endpoint(endpoint="ftp://bad.example.com")

    def test_validate_api_key(self) -> None:
        self.assertEqual(mod.validate_api_key("  sk-abc123  "), "sk-abc123")
        for bad in ("", "   ", "sk-bad\x16key", "sk-bad key", "sk-中文key"):
            with self.assertRaises(mod.ConfigError):
                mod.validate_api_key(bad)

    def test_codex_paired_url_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            codex_dir = home / ".codex"
            codex_dir.mkdir(parents=True)
            (codex_dir / "auth.json").write_text(
                json.dumps({"OPENAI_API_KEY": "sk-codex-paired-secret"}),
                encoding="utf-8",
            )

            # Matching host -> reused safely
            (codex_dir / "config.toml").write_text(
                'model_provider = "mf"\n[model_providers.mf]\nbase_url = "https://modelflux.cn/v1"\n',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                _, key, src = mod.resolve_endpoint_and_key(
                    endpoint_arg="https://modelflux.cn/mcp/memory",
                    config_path=home / "missing.json",
                    home=home,
                )
            self.assertEqual(key, "sk-codex-paired-secret")
            self.assertIn("paired", src)

            # Official OpenAI host -> NEVER reused for modelflux.cn
            (codex_dir / "config.toml").write_text(
                'model_provider = "openai"\n[model_providers.openai]\nbase_url = "https://api.openai.com/v1"\n',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                _, key, src = mod.resolve_endpoint_and_key(
                    endpoint_arg="https://modelflux.cn/mcp/memory",
                    config_path=home / "missing.json",
                    home=home,
                )
            self.assertIsNone(key)
            self.assertEqual(src, "none")

    def test_save_config_permissions_and_no_plaintext_echo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / ".modelflux-memory.json"
            secret = "sk-super-secret-value-9876"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = mod.main(
                    [
                        "--config-path",
                        str(cfg),
                        "--save-config",
                        "--endpoint",
                        "https://modelflux.cn/mcp/memory",
                        "--api-key",
                        secret,
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertNotIn(secret, buf.getvalue())
            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertEqual(data["api_key"], secret)
            if os.name != "nt":
                mode = stat.S_IMODE(cfg.stat().st_mode)
                self.assertEqual(mode, 0o600)

    def test_five_clients_merge_backup_status_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            ag_cfg = home / ".gemini" / "config" / "mcp_config.json"
            ag_cfg.parent.mkdir(parents=True)
            ag_cfg.write_text(
                json.dumps({"mcpServers": {"keep-me": {"url": "https://keep.example/mcp"}}}),
                encoding="utf-8",
            )

            wb_cfg = home / ".workbuddy" / "mcp.json"
            wb_cfg.parent.mkdir(parents=True)
            wb_cfg.write_text(
                json.dumps({"mcpServers": {"existing-wb": {"url": "https://other.example/mcp"}}}),
                encoding="utf-8",
            )

            dsh_cfg = home / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
            dsh_cfg.parent.mkdir(parents=True)
            dsh_original = (
                "- id: agent-default-model\n"
                '  name: "@deepseek-ai/dsh-agent-default-model"\n'
                "  config:\n"
                "    provider: deepseek-account\n"
            )
            dsh_cfg.write_text(dsh_original, encoding="utf-8")

            codex_cfg = home / ".codex" / "config.toml"
            codex_cfg.parent.mkdir(parents=True)
            codex_cfg.write_text('model = "gpt-5"\n', encoding="utf-8")

            # Pre-seed existing rules so we verify preservation & .bak
            claude_rule = home / ".claude" / "CLAUDE.md"
            claude_rule.parent.mkdir(parents=True, exist_ok=True)
            claude_rule.write_text("# My existing Claude rule\n", encoding="utf-8")

            with mock.patch.object(mod.shutil, "which", return_value=None):
                msgs = mod.install_clients(
                    "all",
                    endpoint="https://modelflux.cn/mcp/memory",
                    api_key="sk-test-token",
                    fallback_json=True,
                    fallback_toml=True,
                    home=home,
                )
            self.assertTrue(any(str(wb_cfg) in m for m in msgs))
            self.assertTrue(any(str(dsh_cfg) in m for m in msgs))
            self.assertEqual(mod.SUPPORTED_CLIENTS, ("claude-code", "codex", "antigravity", "workbuddy", "dsh"))

            # Claude Code JSON merged via fallback
            cc_cfg = home / ".claude.json"
            cc_data = json.loads(cc_cfg.read_text(encoding="utf-8"))
            self.assertEqual(cc_data["mcpServers"]["modelflux-memory"]["url"], "https://modelflux.cn/mcp/memory")

            # Auto-layering global rule blocks injected & existing content preserved
            self.assertTrue(claude_rule.with_name("CLAUDE.md.bak").exists())
            for rule_path in (
                claude_rule,
                home / ".codex" / "AGENTS.md",
                home / ".gemini" / "GEMINI.md",
            ):
                self.assertTrue(rule_path.exists(), f"{rule_path} should exist")
                rtext = rule_path.read_text(encoding="utf-8")
                self.assertEqual(rtext.count(mod.RULE_START_MARKER), 1)
                self.assertEqual(rtext.count(mod.RULE_END_MARKER), 1)
                self.assertIn("search_memory_facts", rtext)
                self.assertIn("add_triplet", rtext)
            self.assertIn("# My existing Claude rule", claude_rule.read_text(encoding="utf-8"))

            # Antigravity merged + backup + uses standard url field
            a_data = json.loads(ag_cfg.read_text(encoding="utf-8"))
            self.assertIn("keep-me", a_data["mcpServers"])
            self.assertEqual(
                a_data["mcpServers"]["modelflux-memory"]["url"],
                "https://modelflux.cn/mcp/memory",
            )
            self.assertTrue(ag_cfg.with_name("mcp_config.json.bak").exists())

            # WorkBuddy merged + backup + streamableHttp + timeout + 0600 perms
            w_data = json.loads(wb_cfg.read_text(encoding="utf-8"))
            self.assertIn("existing-wb", w_data["mcpServers"])
            wb_entry = w_data["mcpServers"]["modelflux-memory"]
            self.assertEqual(wb_entry["type"], "streamableHttp")
            self.assertEqual(wb_entry["url"], "https://modelflux.cn/mcp/memory")
            self.assertEqual(wb_entry["headers"]["Authorization"], "Bearer sk-test-token")
            self.assertEqual(wb_entry["timeout"], 60000)
            self.assertTrue(wb_cfg.with_name("mcp.json.bak").exists())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(wb_cfg.stat().st_mode), 0o600)

            # DSH cordis.patch.yml upsert preserves existing entry and is idempotent
            mod.install_clients(
                "dsh",
                endpoint="https://modelflux.cn/mcp/memory",
                api_key="sk-test-token-updated",
                home=home,
            )
            dsh_text = dsh_cfg.read_text(encoding="utf-8")
            self.assertIn("- id: agent-default-model", dsh_text)
            self.assertEqual(dsh_text.count(mod.DSH_START_MARKER), 1)
            self.assertIn('name: "@deepseek-ai/dsh-mcp-client"', dsh_text)
            self.assertIn("transport: streamable-http", dsh_text)
            self.assertIn("serverName: modelflux_memory", dsh_text)
            self.assertIn("Bearer sk-test-token-updated", dsh_text)
            self.assertNotIn("Bearer sk-test-token\"", dsh_text)
            self.assertTrue(dsh_cfg.with_name("cordis.patch.yml.bak").exists())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(dsh_cfg.stat().st_mode), 0o600)

            # Codex TOML upsert is idempotent
            mod.install_clients(
                "codex",
                endpoint="https://modelflux.cn/mcp/memory",
                api_key="sk-test-token",
                fallback_toml=True,
                home=home,
            )
            toml_text = codex_cfg.read_text(encoding="utf-8")
            self.assertEqual(toml_text.count("[mcp_servers.modelflux_memory]"), 1)
            self.assertIn('model = "gpt-5"', toml_text)

            # Status reports all 5 configured (and rules_configured for core 3)
            st = mod.inspect_status("https://modelflux.cn/mcp/memory", "sk-test-token", "test", home=home)
            self.assertEqual(set(st["clients"].keys()), set(mod.SUPPORTED_CLIENTS))
            for name, info in st["clients"].items():
                self.assertTrue(info["configured"], f"{name} should be configured")
                if name in mod.RULE_CLIENTS:
                    self.assertTrue(info["rules_configured"], f"{name} rules should be configured")

            # Re-install is idempotent for rules
            with mock.patch.object(mod.shutil, "which", return_value=None):
                mod.install_clients(
                    "claude-code",
                    endpoint="https://modelflux.cn/mcp/memory",
                    api_key="sk-test-token",
                    fallback_json=True,
                    home=home,
                )
            self.assertEqual(claude_rule.read_text(encoding="utf-8").count(mod.RULE_START_MARKER), 1)

            # Uninstall removes only modelflux-memory & rule marker block
            with mock.patch.object(mod.shutil, "which", return_value=None):
                mod.uninstall_clients("all", home=home)
            self.assertNotIn("modelflux-memory", json.loads(ag_cfg.read_text(encoding="utf-8"))["mcpServers"])
            self.assertIn("keep-me", json.loads(ag_cfg.read_text(encoding="utf-8"))["mcpServers"])
            self.assertNotIn("modelflux-memory", json.loads(wb_cfg.read_text(encoding="utf-8"))["mcpServers"])
            self.assertIn("existing-wb", json.loads(wb_cfg.read_text(encoding="utf-8"))["mcpServers"])
            self.assertNotIn("[mcp_servers.modelflux_memory]", codex_cfg.read_text(encoding="utf-8"))
            self.assertIn('model = "gpt-5"', codex_cfg.read_text(encoding="utf-8"))
            dsh_after = dsh_cfg.read_text(encoding="utf-8")
            self.assertNotIn(mod.DSH_START_MARKER, dsh_after)
            self.assertNotIn("id: modelflux-memory", dsh_after)
            self.assertIn("- id: agent-default-model", dsh_after)
            cc_rule_after = claude_rule.read_text(encoding="utf-8")
            self.assertNotIn(mod.RULE_START_MARKER, cc_rule_after)
            self.assertIn("# My existing Claude rule", cc_rule_after)

            # Unsupported client rejected
            with self.assertRaises(mod.ConfigError):
                mod.install_clients("cursor", endpoint="https://modelflux.cn/mcp/memory", api_key="sk-test", home=home)

    def test_claude_paired_url_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir(parents=True)

            # Matching host -> reused safely
            settings.write_text(
                json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://modelflux.cn", "ANTHROPIC_AUTH_TOKEN": "sk-claude-paired"}}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                _, key, src = mod.resolve_endpoint_and_key(
                    endpoint_arg="https://modelflux.cn/mcp/memory",
                    config_path=home / "missing.json",
                    home=home,
                )
            self.assertEqual(key, "sk-claude-paired")
            self.assertIn("claude/settings.json", src)

            # Official Anthropic host -> NEVER reused for modelflux.cn
            settings.write_text(
                json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://api.anthropic.com", "ANTHROPIC_API_KEY": "sk-ant-secret"}}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                _, key, src = mod.resolve_endpoint_and_key(
                    endpoint_arg="https://modelflux.cn/mcp/memory",
                    config_path=home / "missing.json",
                    home=home,
                )
            self.assertIsNone(key)
            self.assertEqual(src, "none")

    def test_no_rules_flag_and_one_click_setup(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockMCPHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                (home / ".gemini" / "antigravity").mkdir(parents=True)

                # --no-rules skips writing GEMINI.md
                mod.install_clients(
                    "antigravity",
                    endpoint=f"http://127.0.0.1:{port}/mcp/memory",
                    api_key="sk-valid-test-key",
                    install_rules=False,
                    home=home,
                )
                self.assertFalse((home / ".gemini" / "GEMINI.md").exists())

                # --setup saves config, detects installed antigravity, writes rules, and runs --check
                _MockMCPHandler.mode = "ready"
                cfg = home / ".modelflux-memory.json"
                buf = io.StringIO()
                with mock.patch.object(mod.Path, "home", return_value=home), \
                     mock.patch.object(mod.shutil, "which", return_value=None), \
                     mock.patch.dict(os.environ, {}, clear=True), \
                     redirect_stdout(buf):
                    rc = mod.main(
                        [
                            "--setup",
                            "--config-path",
                            str(cfg),
                            "--endpoint",
                            f"http://127.0.0.1:{port}/mcp/memory",
                            "--api-key",
                            "sk-valid-test-key",
                        ]
                    )
                self.assertEqual(rc, 0)
                self.assertNotIn("sk-valid-test-key", buf.getvalue())
                self.assertTrue(cfg.exists())
                self.assertTrue((home / ".gemini" / "GEMINI.md").exists())
                self.assertTrue((home / ".gemini" / "config" / "mcp_config.json").exists())
                self.assertIn("Discovered 13 MCP tool(s):", buf.getvalue())
        finally:
            server.shutdown()
            server.server_close()

    def test_check_connection_modes(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockMCPHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            endpoint = f"http://127.0.0.1:{port}/mcp/memory"

            _MockMCPHandler.mode = "ready"
            code, lines = mod.check_connection(endpoint, "sk-valid-test-key", timeout=5)
            self.assertEqual(code, 0)
            self.assertTrue(any("Discovered 13 MCP tool(s):" in line and "get_status" in line for line in lines))

            _MockMCPHandler.mode = "unauth"
            code, lines = mod.check_connection(endpoint, "sk-bad-key", timeout=5)
            self.assertEqual(code, 3)

            _MockMCPHandler.mode = "disabled"
            code, lines = mod.check_connection(endpoint, "sk-valid-test-key", timeout=5)
            self.assertEqual(code, 5)
        finally:
            server.shutdown()
            server.server_close()


    def test_antigravity_legacy_key_reuse_and_dual_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            legacy_cfg = home / ".gemini" / "antigravity" / "mcp_config.json"
            legacy_cfg.parent.mkdir(parents=True)
            legacy_cfg.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "keep-legacy": {"serverUrl": "https://keep-legacy.example/mcp"},
                            "modelflux-memory": {
                                "serverUrl": "https://modelflux.cn/mcp/memory",
                                "headers": {"Authorization": "Bearer sk-legacy-reused-key"},
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True):
                ep, key, source = mod.resolve_endpoint_and_key(
                    config_path=home / ".nonexistent.json",
                    home=home,
                )
            self.assertEqual(ep, "https://modelflux.cn/mcp/memory")
            self.assertEqual(key, "sk-legacy-reused-key")
            self.assertIn("antigravity/mcp_config.json", source)

            mod.install_clients("antigravity", endpoint=ep, api_key=key, home=home)
            new_cfg = home / ".gemini" / "config" / "mcp_config.json"
            self.assertEqual(
                json.loads(new_cfg.read_text(encoding="utf-8"))["mcpServers"]["modelflux-memory"]["url"],
                ep,
            )

            mod.uninstall_clients("antigravity", home=home)
            self.assertNotIn("modelflux-memory", json.loads(new_cfg.read_text(encoding="utf-8"))["mcpServers"])
            legacy_after = json.loads(legacy_cfg.read_text(encoding="utf-8"))["mcpServers"]
            self.assertNotIn("modelflux-memory", legacy_after)
            self.assertIn("keep-legacy", legacy_after)

    def test_guide_flag_and_memory_only_messaging(self) -> None:
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(buf):
            rc = mod.main(["--guide"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("https://modelflux.cn/keys", out)
        self.assertIn("https://modelflux.cn/docs/", out)
        self.assertIn("existing LLM settings are never modified", out)
        self.assertIn("local-bge", out)
        self.assertIn("bge-m3", out)
        self.assertIn("bge-reranker-v2-m3", out)
        self.assertIn("WorkBuddy", out)

    def test_setup_missing_key_shows_actionable_guidance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            err_buf = io.StringIO()
            with mock.patch.object(mod.Path, "home", return_value=home), \
                 mock.patch.dict(os.environ, {}, clear=True), \
                 mock.patch("sys.stderr", err_buf):
                rc = mod.main(["--setup", "--config-path", str(home / ".missing.json")])
            self.assertEqual(rc, 1)
            err = err_buf.getvalue()
            self.assertIn("https://modelflux.cn/keys", err)
            self.assertIn("--guide", err)

    def test_detect_existing_model_config_preserves_files_and_no_secret_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude_settings = home / ".claude" / "settings.json"
            claude_settings.parent.mkdir(parents=True)
            claude_original = json.dumps(
                {
                    "model": "claude-sonnet-4-5",
                    "env": {
                        "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
                        "ANTHROPIC_API_KEY": "sk-ant-super-secret-value",
                    },
                },
                indent=2,
            )
            claude_settings.write_text(claude_original, encoding="utf-8")

            codex_toml = home / ".codex" / "config.toml"
            codex_toml.parent.mkdir(parents=True)
            codex_original = (
                'model_provider = "custom"\n'
                'model = "gpt-5"\n'
                '[model_providers.custom]\n'
                'base_url = "https://api.openai.com/v1"\n'
            )
            codex_toml.write_text(codex_original, encoding="utf-8")

            with mock.patch.dict(os.environ, {}, clear=True):
                states = mod.detect_existing_model_config(home)
                status = mod.inspect_status("https://modelflux.cn/mcp/memory", None, "none", home=home)

            self.assertTrue(states["claude-code"]["detected"])
            self.assertIn("preserved", states["claude-code"]["note"])
            self.assertTrue(states["codex"]["detected"])
            self.assertFalse(states["workbuddy"]["detected"])
            self.assertNotIn("sk-ant-super-secret-value", json.dumps(status))
            self.assertTrue(status["clients"]["claude-code"]["existing_model_detected"])
            self.assertTrue(status["clients"]["codex"]["existing_model_detected"])

            # Installing MCP must never modify ~/.claude/settings.json or Codex model_provider/base_url
            mod.install_clients(
                ["claude-code", "codex"],
                endpoint="https://modelflux.cn/mcp/memory",
                api_key="sk-mem-test-only",
                fallback_json=True,
                fallback_toml=True,
                home=home,
            )
            self.assertEqual(claude_settings.read_text(encoding="utf-8"), claude_original)
            codex_after = codex_toml.read_text(encoding="utf-8")
            self.assertIn('model_provider = "custom"', codex_after)
            self.assertIn('base_url = "https://api.openai.com/v1"', codex_after)
            self.assertIn("[mcp_servers.modelflux_memory]", codex_after)

    def test_local_bge_install_all_clients_preserves_models_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            claude_settings = home / ".claude" / "settings.json"
            claude_settings.parent.mkdir(parents=True)
            claude_orig = json.dumps({"model": "claude-opus-4", "env": {"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}})
            claude_settings.write_text(claude_orig, encoding="utf-8")

            wb_dir = home / ".workbuddy"
            wb_dir.mkdir(parents=True)

            with mock.patch.object(mod.shutil, "which", return_value=None):
                mod.install_clients(
                    "all",
                    endpoint="https://modelflux.cn/mcp/memory",
                    api_key="sk-local-only-test",
                    fallback_json=True,
                    fallback_toml=True,
                    home=home,
                    mode="local-bge",
                )

            # Verify WorkBuddy / Claude / Antigravity / Codex / DSH all use local stdio MCP
            wb_entry = json.loads((wb_dir / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["modelflux-memory"]
            self.assertEqual(wb_entry["type"], "stdio")
            self.assertTrue(wb_entry["args"][0].endswith("local_memory_mcp.py"))

            cc_entry = json.loads((home / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]["modelflux-memory"]
            self.assertEqual(cc_entry["type"], "stdio")

            ag_entry = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["modelflux-memory"]
            self.assertIn("command", ag_entry)
            self.assertNotIn("url", ag_entry)

            codex_toml = (home / ".codex" / "config.toml").read_text(encoding="utf-8")
            self.assertIn("local_memory_mcp.py", codex_toml)
            self.assertNotIn("bearer_token_env_var", codex_toml)

            dsh_yaml = (home / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml").read_text(encoding="utf-8")
            self.assertIn("transport: stdio", dsh_yaml)
            self.assertIn("local_memory_mcp.py", dsh_yaml)

            # Existing Claude LLM config untouched
            self.assertEqual(claude_settings.read_text(encoding="utf-8"), claude_orig)

            # Status reports local-bge-stdio transport
            st = mod.inspect_status("https://modelflux.cn/mcp/memory", "sk-local-only-test", "test", home=home, mode="local-bge")
            self.assertEqual(st["clients"]["workbuddy"]["transport"], "local-bge-stdio")
            self.assertEqual(st["clients"]["codex"]["transport"], "local-bge-stdio")

            # Uninstall cleanly removes entries
            mod.uninstall_clients("all", home=home)
            wb_after = json.loads((wb_dir / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]
            self.assertNotIn("modelflux-memory", wb_after)

    def test_setup_and_check_local_bge_mode(self) -> None:
        from test_local_memory import _MockBGEHandler  # noqa: PLC0415

        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockBGEHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp)
                (home / ".workbuddy").mkdir(parents=True)
                cfg = home / ".modelflux-memory.json"
                db = home / ".modelflux-memory" / "memory.db"
                _MockBGEHandler.auth_ok = True
                buf = io.StringIO()
                with mock.patch.object(mod.Path, "home", return_value=home), \
                     mock.patch.object(mod.shutil, "which", return_value=None), \
                     mock.patch.dict(os.environ, {}, clear=True), \
                     redirect_stdout(buf):
                    rc = mod.main(
                        [
                            "--setup",
                            "--mode",
                            "local-bge",
                            "--config-path",
                            str(cfg),
                            "--api-base-url",
                            f"http://127.0.0.1:{port}/v1",
                            "--db-path",
                            str(db),
                            "--api-key",
                            "sk-local-bge-test",
                        ]
                    )
                self.assertEqual(rc, 0)
                out = buf.getvalue()
                self.assertIn("Embedding API ready", out)
                self.assertIn("Rerank API ready", out)
                self.assertNotIn("sk-local-bge-test", out)
                saved = json.loads(cfg.read_text(encoding="utf-8"))
                self.assertEqual(saved["mode"], "local-bge")
                self.assertEqual(saved["embed_model"], "bge-m3")
                self.assertEqual(saved["rerank_model"], "bge-reranker-v2-m3")

                _MockBGEHandler.auth_ok = False
                buf2 = io.StringIO()
                with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(buf2):
                    rc_bad = mod.main(["--check", "--config-path", str(cfg)])
                self.assertEqual(rc_bad, 3)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
