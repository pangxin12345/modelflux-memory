#!/usr/bin/env python3
"""Configure and verify Model Flux AI Memory MCP across AI coding clients.

Pure Python 3 standard library. Supports macOS, Linux, and Windows.
Never prints plaintext API keys. Zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_ENDPOINT = "https://modelflux.cn/mcp/memory"
DEFAULT_CONFIG_PATH = Path.home() / ".modelflux-memory.json"
DEFAULT_DSH_PROFILE = "desktop"
SERVER_NAME = "modelflux-memory"
TOML_SECTION_NAME = "modelflux_memory"
DSH_START_MARKER = "# >>> modelflux-memory >>>"
DSH_END_MARKER = "# <<< modelflux-memory <<<"
RULE_START_MARKER = "<!-- >>> modelflux-memory >>> -->"
RULE_END_MARKER = "<!-- <<< modelflux-memory <<< -->"
MCP_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_CLIENTS = ("claude-code", "codex", "antigravity", "workbuddy", "dsh")
SUPPORTED_MODES = ("cloud", "local-bge")
RULE_CLIENTS = ("claude-code", "codex", "antigravity")
ENV_KEY_NAME = "MODELFLUX_API_KEY"
SKILL_VERSION = "2.0.1"

DEFAULT_API_BASE_URL = "https://modelflux.cn/v1"
DEFAULT_EMBED_MODEL = "bge-m3"
DEFAULT_RERANK_MODEL = "bge-reranker-v2-m3"
DEFAULT_FALLBACK_LLM_MODEL = "deepseek-flash-nothink"
DEFAULT_DB_PATH = Path.home() / ".modelflux-memory" / "memory.db"

AUTO_LAYERING_RULE_LINES = (
    "### Model Flux AI 记忆自动分层规则（双模 v2.0）",
    "",
    "1. **开工先查记忆**：开始新任务、排障、设计或切换工具前，先用 2–5 个精准关键词调用 `search_memory_facts` 检索已有长期结论。",
    "2. **硬规矩留本地**：已在 `AGENTS.md`、`CLAUDE.md`、`GEMINI.md` 或全局规则中写明的安全红线与流程纪律，不再重复写入记忆库。",
    "3. **自带大模型优先自抽三元组**：你本身已有大模型（如 WorkBuddy 自带 DeepSeek、Claude、GPT、Gemini）时，优先自己提炼 `(主体, 关系, 客体)` 结论并调用 `add_triplet`（`local-bge` 模式下零云端大模型调用，仅调 `bge` 向量/重排；`cloud` 模式下更省费用）。",
    "4. **严禁入库的内容**：绝不写入任何 API Key、密码、私钥、Token、Cookie、原始日志或未验证猜测。",
    "5. **冲突优先级与变更淘汰**：安全与流程红线以本地规则为准；业务偏好、技术选型与结论变更时直接写入新结论，由双时态图谱自动淘汰旧边。",
)

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


class ConfigError(RuntimeError):
    """Raised on invalid input or unsafe configuration."""


def mask_key(key: str | None) -> str:
    """Return a non-secret masked representation of an API key."""
    if not key:
        return "(none)"
    cleaned = key.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:5]}...{cleaned[-4:]}"


def validate_api_key(raw: str) -> str:
    """Strip outer whitespace and reject empty, control, or non-ASCII keys."""
    if raw is None:
        raise ConfigError("API key is required")
    key = raw.strip()
    if not key:
        raise ConfigError("API key is empty")
    for ch in key:
        code = ord(ch)
        if code <= 0x20 or code >= 0x7F:
            raise ConfigError(
                "API key contains invalid whitespace, control, or non-ASCII characters "
                "(tip: avoid Ctrl+V in Windows CMD hidden prompts)"
            )
    return key


def normalize_endpoint(endpoint: str | None = None, base_url: str | None = None) -> str:
    """Normalize an endpoint or base URL into `<scheme>://<host>[:port]/.../mcp/memory`."""
    raw = (endpoint or "").strip() or (base_url or "").strip() or DEFAULT_ENDPOINT
    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raise ConfigError(f"Endpoint must start with http:// or https://: {raw}")
    parsed = urllib.parse.urlsplit(raw)
    if not parsed.netloc:
        raise ConfigError(f"Invalid endpoint URL: {raw}")
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[:-3].rstrip("/")
    if not path.endswith("/mcp/memory"):
        path = f"{path}/mcp/memory" if path else "/mcp/memory"
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))


def endpoint_origin(endpoint: str) -> str:
    parsed = urllib.parse.urlsplit(endpoint)
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc, "", "", ""))


def hosts_match(url_a: str, url_b: str) -> bool:
    """Return True if two URLs share the exact same normalized hostname (case-insensitive)."""
    try:
        host_a = (urllib.parse.urlsplit(url_a).hostname or "").lower()
        host_b = (urllib.parse.urlsplit(url_b).hostname or "").lower()
    except ValueError:
        return False
    return bool(host_a) and host_a == host_b


def _read_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Expected JSON object in {path}")
    return data


def _backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    backup_path = path.with_name(f"{path.name}.bak")
    shutil.copy2(path, backup_path)
    return backup_path


def _atomic_write_text(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        if mode is not None and os.name != "nt":
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        if mode is not None and os.name != "nt":
            os.chmod(path, mode)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def load_saved_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    try:
        return _read_json_file(config_path)
    except ConfigError:
        return {}


def save_config(
    endpoint: str,
    api_key: str,
    config_path: Path = DEFAULT_CONFIG_PATH,
    mode: str | None = None,
    api_base_url: str | None = None,
    embed_model: str | None = None,
    rerank_model: str | None = None,
    llm_model: str | None = None,
    db_path: str | Path | None = None,
) -> Path:
    clean_endpoint = normalize_endpoint(endpoint=endpoint)
    clean_key = validate_api_key(api_key)
    existing = load_saved_config(config_path)
    data: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    data["endpoint"] = clean_endpoint
    data["api_key"] = clean_key
    if mode is not None:
        if mode not in SUPPORTED_MODES:
            raise ConfigError(f"Unsupported mode '{mode}'. Expected one of: {', '.join(SUPPORTED_MODES)}")
        data["mode"] = mode
    if api_base_url is not None:
        data["api_base_url"] = api_base_url.strip().rstrip("/")
    elif "api_base_url" not in data:
        data["api_base_url"] = f"{endpoint_origin(clean_endpoint)}/v1"
    if embed_model is not None:
        data["embed_model"] = embed_model.strip()
    if rerank_model is not None:
        data["rerank_model"] = rerank_model.strip()
    if llm_model is not None:
        data["llm_model"] = llm_model.strip()
    if db_path is not None:
        data["db_path"] = str(Path(db_path).expanduser())
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    _atomic_write_text(config_path, payload, mode=0o600)
    return config_path


def _local_mcp_command() -> tuple[str, list[str]]:
    python_bin = sys.executable or "python3"
    mcp_script = str((Path(__file__).resolve().parent / "local_memory_mcp.py").resolve())
    return python_bin, [mcp_script]


def _derive_api_base_url(
    endpoint: str,
    api_base_url_arg: str | None = None,
    saved: dict[str, Any] | None = None,
) -> str:
    if api_base_url_arg and api_base_url_arg.strip():
        raw = api_base_url_arg.strip().rstrip("/")
        return raw if raw.endswith("/v1") else f"{raw}/v1"
    if saved and _as_str(saved.get("api_base_url")):
        raw = _as_str(saved.get("api_base_url")) or DEFAULT_API_BASE_URL
        return raw.rstrip("/")
    return f"{endpoint_origin(endpoint)}/v1"


def _parse_codex_paired_config(target_endpoint: str, home: Path) -> tuple[str | None, str | None]:
    """Read paired base_url + API key from Codex config ONLY if host matches target_endpoint."""
    codex_dir = home / ".codex"
    config_toml = codex_dir / "config.toml"
    auth_json = codex_dir / "auth.json"

    base_url: str | None = None
    env_key_name: str | None = None
    inline_key: str | None = None

    if config_toml.exists():
        raw_text = config_toml.read_text(encoding="utf-8", errors="replace")
        if tomllib is not None:
            try:
                data = tomllib.loads(raw_text)
                provider_name = data.get("model_provider")
                providers = data.get("model_providers") or {}
                if isinstance(provider_name, str) and isinstance(providers, dict):
                    selected = providers.get(provider_name)
                    if isinstance(selected, dict):
                        base_url = _as_str(selected.get("base_url"))
                        env_key_name = _as_str(selected.get("env_key"))
                        inline_key = _as_str(selected.get("experimental_bearer_token"))
                if not base_url:
                    base_url = _as_str(data.get("openai_base_url"))
            except Exception:
                pass
        if not base_url:
            match = re.search(r'^\s*base_url\s*=\s*"([^"]+)"', raw_text, re.MULTILINE)
            if match:
                base_url = match.group(1).strip()

    # Check OPENAI_BASE_URL + OPENAI_API_KEY env pair first
    env_base = (os.environ.get("OPENAI_BASE_URL") or "").strip()
    env_openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if env_base and env_openai_key and hosts_match(env_base, target_endpoint):
        try:
            return validate_api_key(env_openai_key), "env:OPENAI_API_KEY (paired)"
        except ConfigError:
            pass

    if not base_url or not hosts_match(base_url, target_endpoint):
        return None, None

    if env_key_name:
        val = (os.environ.get(env_key_name) or "").strip()
        if val:
            try:
                return validate_api_key(val), f"env:{env_key_name} (codex paired)"
            except ConfigError:
                pass

    if inline_key:
        try:
            return validate_api_key(inline_key), "~/.codex/config.toml (paired)"
        except ConfigError:
            pass

    if auth_json.exists():
        try:
            auth_data = _read_json_file(auth_json)
            auth_key = _as_str(auth_data.get("OPENAI_API_KEY"))
            if auth_key:
                return validate_api_key(auth_key), "~/.codex/auth.json (paired)"
        except ConfigError:
            pass

    if env_openai_key:
        try:
            return validate_api_key(env_openai_key), "env:OPENAI_API_KEY (codex paired)"
        except ConfigError:
            pass

    return None, None


def _parse_claude_paired_config(target_endpoint: str, home: Path) -> tuple[str | None, str | None]:
    """Read paired base_url + API key from Claude settings ONLY if host matches target_endpoint."""
    settings_path = home / ".claude" / "settings.json"
    if not settings_path.exists():
        return None, None
    try:
        data = _read_json_file(settings_path)
    except ConfigError:
        return None, None
    env_map = data.get("env")
    if not isinstance(env_map, dict):
        return None, None
    base_url = _as_str(env_map.get("ANTHROPIC_BASE_URL"))
    if not base_url or not hosts_match(base_url, target_endpoint):
        return None, None
    for env_key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        val = _as_str(env_map.get(env_key))
        if val:
            try:
                return validate_api_key(val), f"~/.claude/settings.json:{env_key} (paired)"
            except ConfigError:
                continue
    return None, None


def _parse_existing_mcp_paired_key(target_endpoint: str, home: Path) -> tuple[str | None, str | None]:
    """Reuse existing Bearer key from modelflux-memory MCP entries ONLY if host matches target_endpoint."""
    candidates = (
        ("~/.claude.json", home / ".claude.json", "url"),
        ("~/.gemini/config/mcp_config.json", home / ".gemini" / "config" / "mcp_config.json", "url"),
        ("~/.gemini/antigravity/mcp_config.json", home / ".gemini" / "antigravity" / "mcp_config.json", "serverUrl"),
    )
    for label, path, url_field in candidates:
        if not path.exists():
            continue
        try:
            data = _read_json_file(path)
        except ConfigError:
            continue
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            continue
        entry = servers.get(SERVER_NAME)
        if not isinstance(entry, dict):
            continue
        url = _as_str(entry.get(url_field)) or _as_str(entry.get("url")) or _as_str(entry.get("serverUrl"))
        if not url or not hosts_match(url, target_endpoint):
            continue
        headers = entry.get("headers")
        if not isinstance(headers, dict):
            continue
        auth = _as_str(headers.get("Authorization")) or _as_str(headers.get("authorization"))
        if not auth:
            continue
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
            if token and token != "sk-YOUR_API_KEY":
                try:
                    return validate_api_key(token), f"{label} (paired)"
                except ConfigError:
                    continue
    return None, None


def _as_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return None


def resolve_endpoint_and_key(
    endpoint_arg: str | None = None,
    base_url_arg: str | None = None,
    api_key_arg: str | None = None,
    config_path: Path = DEFAULT_CONFIG_PATH,
    home: Path | None = None,
) -> tuple[str, str | None, str]:
    """Resolve endpoint and API key following strict priority and paired-host rules."""
    resolved_home = home or Path.home()
    saved = load_saved_config(config_path)

    if endpoint_arg or base_url_arg:
        endpoint = normalize_endpoint(endpoint=endpoint_arg, base_url=base_url_arg)
    elif _as_str(saved.get("endpoint")):
        endpoint = normalize_endpoint(endpoint=_as_str(saved.get("endpoint")))
    else:
        endpoint = DEFAULT_ENDPOINT

    if api_key_arg:
        return endpoint, validate_api_key(api_key_arg), "cli:--api-key"

    env_key = (os.environ.get(ENV_KEY_NAME) or "").strip()
    if env_key:
        return endpoint, validate_api_key(env_key), f"env:{ENV_KEY_NAME}"

    saved_key = _as_str(saved.get("api_key"))
    if saved_key:
        return endpoint, validate_api_key(saved_key), str(config_path)

    for parser in (_parse_codex_paired_config, _parse_claude_paired_config, _parse_existing_mcp_paired_key):
        paired_key, paired_source = parser(endpoint, resolved_home)
        if paired_key and paired_source:
            return endpoint, paired_key, paired_source

    return endpoint, None, "none"


def _client_paths(home: Path, dsh_profile: str = DEFAULT_DSH_PROFILE) -> dict[str, Path]:
    clean_profile = (dsh_profile or DEFAULT_DSH_PROFILE).strip() or DEFAULT_DSH_PROFILE
    if "/" in clean_profile or "\\" in clean_profile or clean_profile in (".", ".."):
        raise ConfigError(f"Invalid --dsh-profile name: {dsh_profile}")
    return {
        "claude-code": home / ".claude.json",
        "codex": home / ".codex" / "config.toml",
        "antigravity": home / ".gemini" / "config" / "mcp_config.json",
        "workbuddy": home / ".workbuddy" / "mcp.json",
        "dsh": home / ".dsh" / "profiles" / clean_profile / "cordis.patch.yml",
    }


def _client_rule_paths(home: Path) -> dict[str, Path]:
    return {
        "claude-code": home / ".claude" / "CLAUDE.md",
        "codex": home / ".codex" / "AGENTS.md",
        "antigravity": home / ".gemini" / "GEMINI.md",
    }


_RULE_BLOCK_RE = re.compile(
    rf"^{re.escape(RULE_START_MARKER)}\n.*?^{re.escape(RULE_END_MARKER)}\s*$",
    re.MULTILINE | re.DOTALL,
)


def _render_rule_block() -> str:
    return "\n".join([RULE_START_MARKER, *AUTO_LAYERING_RULE_LINES, RULE_END_MARKER])


def _upsert_rule_block(path: Path, dry_run: bool = False) -> str:
    block = _render_rule_block()
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    match = _RULE_BLOCK_RE.search(existing)
    if match:
        prefix = existing[: match.start()].rstrip("\n")
        suffix = existing[match.end() :].lstrip("\n")
        parts = [p for p in (prefix, block, suffix) if p]
        updated = "\n\n".join(parts) + "\n"
    else:
        prefix = existing.rstrip("\n")
        updated = f"{prefix}\n\n{block}\n" if prefix else f"{block}\n"

    if dry_run:
        return f"[dry-run] Would upsert auto-layering rule block in {path}"
    backup = _backup_file(path)
    _atomic_write_text(path, updated)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Configured auto-layering rules in {path}{note}"


def _remove_rule_block(path: Path, dry_run: bool = False) -> str:
    if not path.exists():
        return f"[skip] {path} does not exist"
    existing = path.read_text(encoding="utf-8")
    match = _RULE_BLOCK_RE.search(existing)
    if not match:
        return f"[skip] auto-layering rule block not found in {path}"
    if dry_run:
        return f"[dry-run] Would remove auto-layering rule block from {path}"
    prefix = existing[: match.start()].rstrip("\n")
    suffix = existing[match.end() :].lstrip("\n")
    parts = [p for p in (prefix, suffix) if p]
    updated = ("\n\n".join(parts) + "\n") if parts else ""
    backup = _backup_file(path)
    _atomic_write_text(path, updated)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Removed auto-layering rules from {path}{note}"


def detect_installed_clients(home: Path, dsh_profile: str = DEFAULT_DSH_PROFILE) -> list[str]:
    """Detect clients present on the local machine; fallback to the core three if none found."""
    paths = _client_paths(home, dsh_profile=dsh_profile)
    detected: list[str] = []
    if shutil.which("claude") or (home / ".claude").exists() or paths["claude-code"].exists():
        detected.append("claude-code")
    if shutil.which("codex") or (home / ".codex").exists():
        detected.append("codex")
    if (home / ".gemini" / "antigravity").exists() or (home / ".gemini").exists():
        detected.append("antigravity")
    if (home / ".workbuddy").exists():
        detected.append("workbuddy")
    if (home / ".dsh").exists():
        detected.append("dsh")
    return detected or list(RULE_CLIENTS)


def _merge_json_mcp_server(
    path: Path,
    entry: dict[str, Any],
    dry_run: bool = False,
    mode: int | None = None,
) -> str:
    data = _read_json_file(path)
    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
    elif not isinstance(servers, dict):
        raise ConfigError(f"Expected 'mcpServers' object in {path}")
    servers[SERVER_NAME] = entry
    data["mcpServers"] = servers
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if dry_run:
        return f"[dry-run] Would write '{SERVER_NAME}' into {path}"
    backup = _backup_file(path)
    _atomic_write_text(path, rendered, mode=mode)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Configured '{SERVER_NAME}' in {path}{note}"


def _remove_json_mcp_server(path: Path, dry_run: bool = False) -> str:
    if not path.exists():
        return f"[skip] {path} does not exist"
    data = _read_json_file(path)
    servers = data.get("mcpServers")
    if not isinstance(servers, dict) or SERVER_NAME not in servers:
        return f"[skip] '{SERVER_NAME}' not found in {path}"
    if dry_run:
        return f"[dry-run] Would remove '{SERVER_NAME}' from {path}"
    backup = _backup_file(path)
    del servers[SERVER_NAME]
    data["mcpServers"] = servers
    _atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Removed '{SERVER_NAME}' from {path}{note}"


_TOML_HEADER_RE = re.compile(
    rf"^\s*\[mcp_servers\.{re.escape(TOML_SECTION_NAME)}\]\s*$",
    re.MULTILINE,
)
_ANY_TOML_HEADER_RE = re.compile(r"^\s*\[[^\]]+\]\s*$", re.MULTILINE)


def _upsert_codex_toml(
    path: Path,
    endpoint: str,
    dry_run: bool = False,
    mode: str = "cloud",
) -> str:
    if mode == "local-bge":
        py_bin, py_args = _local_mcp_command()
        block = (
            f"[mcp_servers.{TOML_SECTION_NAME}]\n"
            f"command = {json.dumps(py_bin, ensure_ascii=False)}\n"
            f"args = {json.dumps(py_args, ensure_ascii=False)}\n"
        )
    else:
        block = (
            f"[mcp_servers.{TOML_SECTION_NAME}]\n"
            f'url = "{endpoint}"\n'
            f'bearer_token_env_var = "{ENV_KEY_NAME}"\n'
        )
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    match = _TOML_HEADER_RE.search(existing)
    if match:
        next_header = _ANY_TOML_HEADER_RE.search(existing, match.end())
        end_pos = next_header.start() if next_header else len(existing)
        prefix = existing[: match.start()].rstrip("\n")
        suffix = existing[end_pos:].lstrip("\n")
        parts = [p for p in (prefix, block.rstrip("\n"), suffix) if p]
        updated = "\n\n".join(parts) + "\n"
    else:
        prefix = existing.rstrip("\n")
        updated = f"{prefix}\n\n{block}" if prefix else block

    if dry_run:
        return f"[dry-run] Would upsert [mcp_servers.{TOML_SECTION_NAME}] ({mode}) in {path}"
    backup = _backup_file(path)
    _atomic_write_text(path, updated)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Configured [mcp_servers.{TOML_SECTION_NAME}] ({mode}) in {path}{note}"


def _remove_codex_toml(path: Path, dry_run: bool = False) -> str:
    if not path.exists():
        return f"[skip] {path} does not exist"
    existing = path.read_text(encoding="utf-8")
    match = _TOML_HEADER_RE.search(existing)
    if not match:
        return f"[skip] [mcp_servers.{TOML_SECTION_NAME}] not found in {path}"
    if dry_run:
        return f"[dry-run] Would remove [mcp_servers.{TOML_SECTION_NAME}] from {path}"
    next_header = _ANY_TOML_HEADER_RE.search(existing, match.end())
    end_pos = next_header.start() if next_header else len(existing)
    prefix = existing[: match.start()].rstrip("\n")
    suffix = existing[end_pos:].lstrip("\n")
    parts = [p for p in (prefix, suffix) if p]
    updated = ("\n\n".join(parts) + "\n") if parts else ""
    backup = _backup_file(path)
    _atomic_write_text(path, updated)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Removed [mcp_servers.{TOML_SECTION_NAME}] from {path}{note}"


_DSH_BLOCK_RE = re.compile(
    rf"^{re.escape(DSH_START_MARKER)}\n.*?^{re.escape(DSH_END_MARKER)}\s*$",
    re.MULTILINE | re.DOTALL,
)


def _render_dsh_block(endpoint: str, api_key: str | None, mode: str = "cloud") -> str:
    if mode == "local-bge":
        py_bin, py_args = _local_mcp_command()
        escaped_cmd = json.dumps(py_bin, ensure_ascii=False)
        args_lines = "\n".join(f"          - {json.dumps(a, ensure_ascii=False)}" for a in py_args)
        return (
            f"{DSH_START_MARKER}\n"
            "- insert:\n"
            f"    - id: {SERVER_NAME}\n"
            '      name: "@deepseek-ai/dsh-mcp-client"\n'
            "      config:\n"
            f"        serverName: {TOML_SECTION_NAME}\n"
            "        transport: stdio\n"
            f"        command: {escaped_cmd}\n"
            "        args:\n"
            f"{args_lines}\n"
            "        failOnStartupError: false\n"
            f"{DSH_END_MARKER}"
        )
    escaped_url = json.dumps(endpoint, ensure_ascii=False)
    escaped_auth = json.dumps(f"Bearer {api_key or ''}", ensure_ascii=False)
    return (
        f"{DSH_START_MARKER}\n"
        "- insert:\n"
        f"    - id: {SERVER_NAME}\n"
        '      name: "@deepseek-ai/dsh-mcp-client"\n'
        "      config:\n"
        f"        serverName: {TOML_SECTION_NAME}\n"
        "        transport: streamable-http\n"
        f"        url: {escaped_url}\n"
        "        headers:\n"
        f"          Authorization: {escaped_auth}\n"
        "        failOnStartupError: false\n"
        f"{DSH_END_MARKER}"
    )


def _upsert_dsh_yaml(
    path: Path,
    endpoint: str,
    api_key: str | None,
    dry_run: bool = False,
    mode: str = "cloud",
) -> str:
    block = _render_dsh_block(endpoint, api_key, mode=mode)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    match = _DSH_BLOCK_RE.search(existing)
    if match:
        prefix = existing[: match.start()].rstrip("\n")
        suffix = existing[match.end() :].lstrip("\n")
        parts = [p for p in (prefix, block, suffix) if p]
        updated = "\n\n".join(parts) + "\n"
    else:
        stripped = existing.strip()
        if stripped == "[]":
            updated = block + "\n"
        elif existing.rstrip("\n"):
            updated = f"{existing.rstrip(chr(10))}\n\n{block}\n"
        else:
            updated = block + "\n"

    if dry_run:
        return f"[dry-run] Would upsert '{SERVER_NAME}' patch block in {path}"
    backup = _backup_file(path)
    _atomic_write_text(path, updated, mode=0o600)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Configured '{SERVER_NAME}' in {path}{note}"


def _remove_dsh_yaml(path: Path, dry_run: bool = False) -> str:
    if not path.exists():
        return f"[skip] {path} does not exist"
    existing = path.read_text(encoding="utf-8")
    match = _DSH_BLOCK_RE.search(existing)
    if not match:
        return f"[skip] '{SERVER_NAME}' patch block not found in {path}"
    if dry_run:
        return f"[dry-run] Would remove '{SERVER_NAME}' patch block from {path}"
    prefix = existing[: match.start()].rstrip("\n")
    suffix = existing[match.end() :].lstrip("\n")
    parts = [p for p in (prefix, suffix) if p]
    updated = ("\n\n".join(parts) + "\n") if parts else ""
    backup = _backup_file(path)
    _atomic_write_text(path, updated, mode=0o600)
    note = f" (backup: {backup})" if backup else ""
    return f"[OK] Removed '{SERVER_NAME}' from {path}{note}"


def _expand_targets(target: str) -> list[str]:
    if target == "all":
        return list(SUPPORTED_CLIENTS)
    if target not in SUPPORTED_CLIENTS:
        raise ConfigError(f"Unsupported client '{target}'. Expected one of: {', '.join(SUPPORTED_CLIENTS)}, all")
    return [target]


def install_clients(
    target: str | list[str],
    endpoint: str,
    api_key: str | None,
    dry_run: bool = False,
    fallback_json: bool = False,
    fallback_toml: bool = False,
    dsh_profile: str = DEFAULT_DSH_PROFILE,
    install_rules: bool = True,
    home: Path | None = None,
    mode: str = "cloud",
) -> list[str]:
    if mode not in SUPPORTED_MODES:
        raise ConfigError(f"Unsupported mode '{mode}'. Expected one of: {', '.join(SUPPORTED_MODES)}")
    resolved_home = home or Path.home()
    paths = _client_paths(resolved_home, dsh_profile=dsh_profile)
    rule_paths = _client_rule_paths(resolved_home)
    targets = list(target) if isinstance(target, list) else _expand_targets(target)
    py_bin, py_args = _local_mcp_command()
    messages: list[str] = []

    for client in targets:
        if client == "claude-code":
            if mode == "cloud" and not api_key:
                messages.append(
                    "[WARN] claude-code requires an API key. Run --save-config or pass --api-key first."
                )
                continue
            claude_bin = shutil.which("claude")
            if claude_bin:
                if mode == "local-bge":
                    cmd_display = f'claude mcp add --transport stdio --scope user {SERVER_NAME} -- "{py_bin}" "{py_args[0]}"'
                    cmd = [claude_bin, "mcp", "add", "--transport", "stdio", "--scope", "user", SERVER_NAME, "--", py_bin, *py_args]
                else:
                    cmd_display = (
                        f'claude mcp add --transport http --scope user {SERVER_NAME} "{endpoint}" '
                        f'--header "Authorization: Bearer {mask_key(api_key)}"'
                    )
                    cmd = [
                        claude_bin,
                        "mcp",
                        "add",
                        "--transport",
                        "http",
                        "--scope",
                        "user",
                        SERVER_NAME,
                        endpoint,
                        "--header",
                        f"Authorization: Bearer {api_key}",
                    ]
                if dry_run:
                    messages.append(f"[dry-run] Would run: {cmd_display}")
                    continue
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if proc.returncode == 0:
                    messages.append(f"[OK] Configured Claude Code via CLI ({mode}): {SERVER_NAME}")
                else:
                    err = (proc.stderr or proc.stdout or "").strip()
                    messages.append(f"[WARN] claude CLI exited {proc.returncode}: {err}")
            elif fallback_json:
                if mode == "local-bge":
                    entry: dict[str, Any] = {"type": "stdio", "command": py_bin, "args": py_args}
                else:
                    entry = {
                        "type": "http",
                        "url": endpoint,
                        "headers": {"Authorization": f"Bearer {api_key}"},
                    }
                messages.append(_merge_json_mcp_server(paths["claude-code"], entry, dry_run=dry_run))
            else:
                if mode == "local-bge":
                    messages.append(
                        f"[INFO] 'claude' CLI not found on PATH. Run manually or pass --fallback-json:\n"
                        f'  claude mcp add --transport stdio --scope user {SERVER_NAME} -- "{py_bin}" "{py_args[0]}"'
                    )
                else:
                    messages.append(
                        f"[INFO] 'claude' CLI not found on PATH. Run manually or pass --fallback-json:\n"
                        f'  claude mcp add --transport http --scope user {SERVER_NAME} "{endpoint}" '
                        f'--header "Authorization: Bearer {mask_key(api_key)}"'
                    )
        elif client == "codex":
            codex_bin = shutil.which("codex")
            if codex_bin and not fallback_toml:
                if mode == "local-bge":
                    cmd_display = f'codex mcp add {SERVER_NAME} -- "{py_bin}" "{py_args[0]}"'
                    cmd = [codex_bin, "mcp", "add", SERVER_NAME, "--", py_bin, *py_args]
                else:
                    cmd_display = (
                        f'codex mcp add {SERVER_NAME} --url "{endpoint}" '
                        f"--bearer-token-env-var {ENV_KEY_NAME}"
                    )
                    cmd = [
                        codex_bin,
                        "mcp",
                        "add",
                        SERVER_NAME,
                        "--url",
                        endpoint,
                        "--bearer-token-env-var",
                        ENV_KEY_NAME,
                    ]
                if dry_run:
                    messages.append(f"[dry-run] Would run: {cmd_display}")
                    continue
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if proc.returncode == 0:
                    note = (
                        "reads ~/.modelflux-memory.json directly"
                        if mode == "local-bge"
                        else f"ensure {ENV_KEY_NAME} is exported"
                    )
                    messages.append(f"[OK] Configured Codex via CLI ({mode}): {SERVER_NAME} ({note})")
                else:
                    err = (proc.stderr or proc.stdout or "").strip()
                    messages.append(f"[WARN] codex CLI exited {proc.returncode}: {err}")
            elif not codex_bin and not fallback_toml:
                if mode == "local-bge":
                    messages.append(
                        f"[INFO] 'codex' CLI not found on PATH. Run manually or pass --fallback-toml:\n"
                        f'  codex mcp add {SERVER_NAME} -- "{py_bin}" "{py_args[0]}"'
                    )
                else:
                    messages.append(
                        f"[INFO] 'codex' CLI not found on PATH. Run manually or pass --fallback-toml:\n"
                        f'  codex mcp add {SERVER_NAME} --url "{endpoint}" '
                        f"--bearer-token-env-var {ENV_KEY_NAME}"
                    )
            else:
                messages.append(_upsert_codex_toml(paths["codex"], endpoint, dry_run=dry_run, mode=mode))
                if mode == "cloud":
                    messages.append(
                        f"[INFO] Ensure environment variable {ENV_KEY_NAME} is set before launching Codex."
                    )
        elif client == "antigravity":
            if mode == "cloud" and not api_key:
                messages.append(
                    "[WARN] antigravity requires an API key. Run --save-config or pass --api-key first."
                )
                continue
            if mode == "local-bge":
                entry = {"command": py_bin, "args": py_args}
            else:
                entry = {
                    "url": endpoint,
                    "headers": {"Authorization": f"Bearer {api_key}"},
                }
            messages.append(_merge_json_mcp_server(paths["antigravity"], entry, dry_run=dry_run, mode=0o600))
            if not dry_run:
                messages.append(
                    "[INFO] Refresh MCP Servers or restart Antigravity to load 'modelflux-memory'."
                )
        elif client == "workbuddy":
            if mode == "cloud" and not api_key:
                messages.append(
                    "[WARN] workbuddy requires an API key. Run --save-config or pass --api-key first."
                )
                continue
            if mode == "local-bge":
                entry = {"type": "stdio", "command": py_bin, "args": py_args}
            else:
                entry = {
                    "type": "streamableHttp",
                    "url": endpoint,
                    "headers": {"Authorization": f"Bearer {api_key}"},
                    "timeout": 60000,
                }
            messages.append(_merge_json_mcp_server(paths["workbuddy"], entry, dry_run=dry_run, mode=0o600))
            if not dry_run:
                messages.append(
                    "[INFO] Restart WorkBuddy and enable/trust 'modelflux-memory' in MCP settings."
                )
        elif client == "dsh":
            if mode == "cloud" and not api_key:
                messages.append(
                    "[WARN] dsh requires an API key. Run --save-config or pass --api-key first."
                )
                continue
            messages.append(_upsert_dsh_yaml(paths["dsh"], endpoint, api_key, dry_run=dry_run, mode=mode))
            if not dry_run:
                messages.append(
                    "[INFO] Restart DeepSeek Harness (DSH) to load the updated cordis.patch.yml."
                )

        if install_rules and client in rule_paths:
            messages.append(_upsert_rule_block(rule_paths[client], dry_run=dry_run))

    return messages


def uninstall_clients(
    target: str,
    dry_run: bool = False,
    dsh_profile: str = DEFAULT_DSH_PROFILE,
    home: Path | None = None,
) -> list[str]:
    resolved_home = home or Path.home()
    paths = _client_paths(resolved_home, dsh_profile=dsh_profile)
    rule_paths = _client_rule_paths(resolved_home)
    messages: list[str] = []

    for client in _expand_targets(target):
        if client == "claude-code":
            claude_bin = shutil.which("claude")
            if claude_bin and not paths["claude-code"].exists():
                if dry_run:
                    messages.append(f"[dry-run] Would run: claude mcp remove {SERVER_NAME}")
                else:
                    subprocess.run(
                        [claude_bin, "mcp", "remove", SERVER_NAME],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    messages.append(f"[OK] Removed '{SERVER_NAME}' via claude CLI")
            else:
                messages.append(_remove_json_mcp_server(paths["claude-code"], dry_run=dry_run))
        elif client == "codex":
            messages.append(_remove_codex_toml(paths["codex"], dry_run=dry_run))
        elif client == "antigravity":
            messages.append(_remove_json_mcp_server(paths["antigravity"], dry_run=dry_run))
            legacy_ag_cfg = resolved_home / ".gemini" / "antigravity" / "mcp_config.json"
            if legacy_ag_cfg.exists():
                messages.append(_remove_json_mcp_server(legacy_ag_cfg, dry_run=dry_run))
        elif client == "workbuddy":
            messages.append(_remove_json_mcp_server(paths["workbuddy"], dry_run=dry_run))
        elif client == "dsh":
            messages.append(_remove_dsh_yaml(paths["dsh"], dry_run=dry_run))

        if client in rule_paths:
            messages.append(_remove_rule_block(rule_paths[client], dry_run=dry_run))

    return messages


def detect_existing_model_config(home: Path | None = None) -> dict[str, dict[str, Any]]:
    """Read-only check for whether each client already has an LLM/model configured.

    Never reads or returns plaintext API keys or token values.
    """
    resolved_home = home or Path.home()
    result: dict[str, dict[str, Any]] = {}

    def _entry(detected: bool) -> dict[str, Any]:
        if detected:
            return {
                "detected": True,
                "note": "existing model config preserved (untouched)",
            }
        return {
            "detected": False,
            "note": "no model config detected (optional: reuse same Model Flux key via https://modelflux.cn/docs/)",
        }

    # claude-code
    claude_detected = bool(
        (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
        or (os.environ.get("ANTHROPIC_AUTH_TOKEN") or "").strip()
    )
    claude_settings = resolved_home / ".claude" / "settings.json"
    if not claude_detected and claude_settings.exists():
        try:
            data = _read_json_file(claude_settings)
            if _as_str(data.get("model")):
                claude_detected = True
            env_map = data.get("env")
            if isinstance(env_map, dict):
                for key_name in ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
                    if _as_str(env_map.get(key_name)):
                        claude_detected = True
                        break
        except ConfigError:
            pass
    result["claude-code"] = _entry(claude_detected)

    # codex
    codex_detected = bool((os.environ.get("OPENAI_API_KEY") or "").strip())
    codex_toml = resolved_home / ".codex" / "config.toml"
    if not codex_detected and codex_toml.exists():
        raw_text = codex_toml.read_text(encoding="utf-8", errors="replace")
        if tomllib is not None:
            try:
                data = tomllib.loads(raw_text)
                if _as_str(data.get("model_provider")) or _as_str(data.get("model")) or _as_str(data.get("openai_base_url")):
                    codex_detected = True
                providers = data.get("model_providers")
                if not codex_detected and isinstance(providers, dict):
                    for cfg in providers.values():
                        if isinstance(cfg, dict) and _as_str(cfg.get("base_url")):
                            codex_detected = True
                            break
            except Exception:
                pass
        if not codex_detected and re.search(
            r'^\s*(?:model_provider|model|openai_base_url|base_url)\s*=\s*"[^"]+"',
            raw_text,
            re.MULTILINE,
        ):
            codex_detected = True
    codex_auth = resolved_home / ".codex" / "auth.json"
    if not codex_detected and codex_auth.exists():
        try:
            auth_data = _read_json_file(codex_auth)
            if _as_str(auth_data.get("OPENAI_API_KEY")):
                codex_detected = True
        except ConfigError:
            pass
    result["codex"] = _entry(codex_detected)

    # antigravity / workbuddy / dsh
    result["antigravity"] = _entry(
        (resolved_home / ".gemini" / "antigravity").exists()
        or (resolved_home / ".gemini" / "settings.json").exists()
    )
    result["workbuddy"] = _entry((resolved_home / ".workbuddy").exists())
    result["dsh"] = _entry((resolved_home / ".dsh").exists())

    return result


def render_setup_guide(endpoint: str = DEFAULT_ENDPOINT) -> str:
    """Return a concise Chinese + English dual-mode onboarding guide."""
    api_base = f"{endpoint_origin(endpoint)}/v1"
    return "\n".join(
        [
            "=== Model Flux AI Memory (modelflux-memory v2.0.1) Dual-Mode Guide ===",
            "",
            "[核心原则 / Core Principle]",
            "只补记忆，绝不改你各客户端里原有的大模型配置（Claude / GPT / DeepSeek / Ollama 原样保留）。",
            "Memory-only: existing LLM settings are never modified; zero multi-model setup required.",
            "",
            "[两种模式怎么选 / Choose Your Mode]",
            "  1) local-bge（推荐：已有大模型的工具，如 WorkBuddy 自带 DeepSeek、Claude Code、Codex、Antigravity）",
            "     - 本地共享双时态 SQLite 图谱 (~/.modelflux-memory/memory.db)，五端通过 stdio MCP 共享。",
            f"     - Agent 用自带大模型抽三元组 (`add_triplet`)；Model Flux 只提供 bge-m3 向量 + bge-reranker-v2-m3 重排 ({api_base})。",
            "     - 计费（直接按余额实时扣费，不受云端限时免费开关影响）：bge-m3 ≤2K Token ¥0.002/次，bge-reranker-v2-m3 ≤4K Token ¥0.003/次；超长批量 ¥2/百万 Token（实时单价见 https://modelflux.cn/pricing）。",
            "",
            "  2) cloud（推荐：需要多台设备云同步 + /memory 网页关系脑图 + Auto Core Memory）",
            f"     - 托管端点 {endpoint}，当前开放限时免费体验（0 元/次，实时状态见 https://modelflux.cn/ai-memory）；",
            "       正式按次标准：握手/状态/清理 ¥0 | 查询 ¥0.002/次 | Agent 自抽 add_triplet ¥0.02/次 | 服务端 LLM 抽取 add_memory ¥0.08/次。",
            "",
            "  * 如果某个客户端连大模型都还没配：同一把 Key 可复用接入 Model Flux 统一网关：",
            "    Codex: https://modelflux.cn/docs/codex/ | Claude Code: https://modelflux.cn/docs/claude-code/ | Docs: https://modelflux.cn/docs/",
            "",
            "[3 步最快上手 / 3-Step Setup]",
            "Step 1. 前往 https://modelflux.cn/keys 领取 API Key（默认权限即可）。",
            "Step 2. 运行对应模式的一键安装命令（或直接把一句话发给 AI 助手代劳）：",
            '        # 推荐 local-bge（WorkBuddy 自带 DeepSeek / Claude Code / Codex / Antigravity）',
            '        python3 scripts/setup_memory_mcp.py --setup --mode local-bge --api-key "sk-YOUR_API_KEY"',
            "        # 或 cloud（多设备云同步 + 网页脑图）",
            f'        python3 scripts/setup_memory_mcp.py --setup --mode cloud --endpoint "{endpoint}" --api-key "sk-YOUR_API_KEY"',
            "Step 3. 重启/刷新客户端，运行自检确认退出码为 0：",
            "        python3 scripts/setup_memory_mcp.py --check",
            "",
            "Workbench & Export: https://modelflux.cn/memory | Pricing: https://modelflux.cn/ai-memory",
        ]
    )


def _detect_client_transport(client: str, path: Path) -> tuple[bool, str]:
    if not path.exists():
        return False, ""
    try:
        if client == "codex":
            text = path.read_text(encoding="utf-8", errors="replace")
            match = _TOML_HEADER_RE.search(text)
            if not match:
                configured = f"[mcp_servers.{SERVER_NAME}]" in text
                return configured, "cloud-http" if configured else ""
            next_header = _ANY_TOML_HEADER_RE.search(text, match.end())
            section = text[match.start() : (next_header.start() if next_header else len(text))]
            if "local_memory_mcp.py" in section or re.search(r"^\s*command\s*=", section, re.M):
                return True, "local-bge-stdio"
            return True, "cloud-http"
        if client == "dsh":
            text = path.read_text(encoding="utf-8", errors="replace")
            if DSH_START_MARKER not in text and f"id: {SERVER_NAME}" not in text:
                return False, ""
            if "local_memory_mcp.py" in text or "transport: stdio" in text:
                return True, "local-bge-stdio"
            return True, "cloud-http"
        data = _read_json_file(path)
        servers = data.get("mcpServers")
        if not isinstance(servers, dict) or SERVER_NAME not in servers:
            return False, ""
        entry = servers.get(SERVER_NAME)
        if isinstance(entry, dict) and entry.get("command"):
            return True, "local-bge-stdio"
        return True, "cloud-http"
    except ConfigError:
        return False, ""


def inspect_status(
    endpoint: str,
    api_key: str | None,
    key_source: str,
    dsh_profile: str = DEFAULT_DSH_PROFILE,
    home: Path | None = None,
    mode: str = "cloud",
) -> dict[str, Any]:
    resolved_home = home or Path.home()
    paths = _client_paths(resolved_home, dsh_profile=dsh_profile)
    rule_paths = _client_rule_paths(resolved_home)
    model_states = detect_existing_model_config(resolved_home)
    clients: dict[str, dict[str, Any]] = {}

    for client, path in paths.items():
        configured, transport = _detect_client_transport(client, path)
        model_info = model_states.get(client, {"detected": False, "note": ""})
        info: dict[str, Any] = {
            "path": str(path),
            "configured": configured,
            "transport": transport,
            "existing_model_detected": bool(model_info.get("detected")),
            "existing_model_note": str(model_info.get("note") or ""),
        }
        if client in rule_paths:
            rp = rule_paths[client]
            rules_ok = False
            if rp.exists():
                rtext = rp.read_text(encoding="utf-8", errors="replace")
                rules_ok = RULE_START_MARKER in rtext and RULE_END_MARKER in rtext
            info["rules_path"] = str(rp)
            info["rules_configured"] = rules_ok
        clients[client] = info

    return {
        "mode": mode,
        "endpoint": endpoint,
        "key_configured": bool(api_key),
        "key_masked": mask_key(api_key),
        "key_source": key_source,
        "clients": clients,
    }


def _parse_mcp_response(raw: bytes, content_type: str) -> dict[str, Any]:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    if "text/event-stream" in content_type.lower():
        data_lines: list[str] = []
        last_obj: dict[str, Any] = {}
        for line in text.splitlines():
            if not line.strip():
                if data_lines:
                    joined = "\n".join(data_lines).strip()
                    data_lines.clear()
                    if joined and joined != "[DONE]":
                        try:
                            obj = json.loads(joined)
                            if isinstance(obj, dict):
                                last_obj = obj
                        except json.JSONDecodeError:
                            pass
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            joined = "\n".join(data_lines).strip()
            if joined and joined != "[DONE]":
                try:
                    obj = json.loads(joined)
                    if isinstance(obj, dict):
                        last_obj = obj
                except json.JSONDecodeError:
                    pass
        return last_obj
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _post_jsonrpc(
    endpoint: str,
    api_key: str,
    payload: dict[str, Any],
    session_id: str = "",
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any], str]:
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": f"modelflux-memory-skill/{SKILL_VERSION}",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2 * 1024 * 1024)
            next_session = (resp.headers.get("Mcp-Session-Id") or session_id or "").strip()
            return resp.status, _parse_mcp_response(raw, resp.headers.get("Content-Type", "")), next_session
    except urllib.error.HTTPError as exc:
        raw = exc.read(64 * 1024) if exc.fp is not None else b""
        return exc.code, _parse_mcp_response(raw, exc.headers.get("Content-Type", "")), session_id


def check_connection(endpoint: str, api_key: str | None, timeout: float = 15.0) -> tuple[int, list[str]]:
    """Check public service status and authenticated MCP initialize/tools/list.

    Exit codes:
      0 = ready & authenticated
      2 = network/endpoint unreachable
      3 = missing or rejected API key (401/403)
      5 = endpoint reachable, server has not enabled cloud AI Memory yet
    """
    lines: list[str] = []
    origin = endpoint_origin(endpoint)
    status_url = f"{origin}/api/memory/public-status"

    service_enabled: bool | None = None
    try:
        req = urllib.request.Request(
            status_url,
            headers={"Accept": "application/json", "User-Agent": f"modelflux-memory-skill/{SKILL_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(64 * 1024)
            payload = json.loads(raw.decode("utf-8", errors="replace"))
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                service_enabled = bool(data.get("enabled"))
                svc_status = str(data.get("status") or "unknown")
                lines.append(f"[INFO] Service status ({status_url}): enabled={service_enabled}, status={svc_status}")
    except urllib.error.HTTPError as exc:
        lines.append(f"[WARN] Public status returned HTTP {exc.code}; continuing with MCP check.")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        lines.append(f"[ERROR] Cannot reach {status_url}: {exc}")
        return 2, lines
    except json.JSONDecodeError:
        lines.append(f"[WARN] Public status returned non-JSON response; continuing with MCP check.")

    if service_enabled is False:
        lines.append(
            "[PENDING] Cloud AI Memory is not yet enabled on this server. "
            "Endpoint is reachable; once enabled, re-run --check to verify tools."
        )
        return 5, lines

    if not api_key:
        lines.append(
            "[AUTH_REQUIRED] No API key found. Run --save-config --api-key <key> "
            "or set MODELFLUX_API_KEY, then re-run --check."
        )
        return 3, lines

    try:
        init_status, init_body, session_id = _post_jsonrpc(
            endpoint,
            api_key,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "modelflux-memory-check", "version": SKILL_VERSION},
                },
            },
            timeout=timeout,
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        lines.append(f"[ERROR] Failed to connect to MCP endpoint {endpoint}: {exc}")
        return 2, lines

    if init_status in (401, 403):
        lines.append(f"[AUTH_REQUIRED] API key rejected (HTTP {init_status}) by {endpoint}.")
        return 3, lines
    if init_status == 503:
        lines.append(f"[PENDING] Cloud AI Memory service unavailable or not enabled yet (HTTP 503).")
        return 5, lines
    if init_status < 200 or init_status >= 300:
        lines.append(f"[ERROR] MCP initialize failed with HTTP {init_status}.")
        return 2, lines
    if init_body.get("error"):
        lines.append(f"[ERROR] MCP initialize returned error: {init_body['error']}")
        return 2, lines

    lines.append(f"[OK] MCP initialize succeeded ({endpoint}).")

    # Best-effort notifications/initialized + tools/list
    try:
        _post_jsonrpc(
            endpoint,
            api_key,
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            session_id=session_id,
            timeout=timeout,
        )
        list_status, list_body, _ = _post_jsonrpc(
            endpoint,
            api_key,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            session_id=session_id,
            timeout=timeout,
        )
        if 200 <= list_status < 300 and isinstance(list_body.get("result"), dict):
            tools = list_body["result"].get("tools") or []
            if isinstance(tools, list):
                names = [str(t.get("name")) for t in tools if isinstance(t, dict) and t.get("name")]
                if len(names) <= 20:
                    display = ", ".join(names)
                else:
                    display = f"{', '.join(names[:20])}, ... (+{len(names) - 20} more)"
                lines.append(f"[OK] Discovered {len(names)} MCP tool(s): {display}")
    except Exception as exc:
        lines.append(f"[WARN] Could not list MCP tools: {exc}")

    return 0, lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Configure and verify Model Flux AI Memory MCP across AI coding clients."
    )
    parser.add_argument("--endpoint", default=None, help=f"MCP endpoint (default: {DEFAULT_ENDPOINT})")
    parser.add_argument("--base-url", default=None, help="Optional base URL normalized to /mcp/memory")
    parser.add_argument("--api-key", default=None, help="Model Flux API key")
    parser.add_argument(
        "--mode",
        choices=list(SUPPORTED_MODES),
        default=None,
        help="Memory mode: 'local-bge' (local SQLite + Model Flux BGE only) or 'cloud' (managed /mcp/memory)",
    )
    parser.add_argument("--api-base-url", default=None, help=f"OpenAI-compatible API base URL for local-bge (default: {DEFAULT_API_BASE_URL})")
    parser.add_argument("--embed-model", default=None, help=f"Embedding model for local-bge (default: {DEFAULT_EMBED_MODEL})")
    parser.add_argument("--rerank-model", default=None, help=f"Rerank model for local-bge (default: {DEFAULT_RERANK_MODEL})")
    parser.add_argument("--llm-model", default=None, help=f"Optional fallback LLM model for local-bge (default: {DEFAULT_FALLBACK_LLM_MODEL})")
    parser.add_argument("--db-path", type=Path, default=None, help=f"SQLite DB path for local-bge (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--model", default=None, help="Accepted for CLI compatibility (ignored)")
    parser.add_argument(
        "--config-path",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Local config JSON path (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument("--save-config", action="store_true", help="Save endpoint and API key (0600)")
    parser.add_argument(
        "--setup",
        action="store_true",
        help="One-click setup: save key, auto-detect installed clients, inject auto-layering rules, and run --check",
    )
    parser.add_argument(
        "--no-rules",
        action="store_true",
        help="Skip injecting auto-layering global rule blocks during --install / --setup",
    )
    parser.add_argument(
        "--install",
        choices=[*SUPPORTED_CLIENTS, "all"],
        default=None,
        help="Install MCP config for target client(s)",
    )
    parser.add_argument(
        "--uninstall",
        choices=[*SUPPORTED_CLIENTS, "all"],
        default=None,
        help="Remove modelflux-memory from target client(s)",
    )
    parser.add_argument("--fallback-json", action="store_true", help="Write ~/.claude.json if claude CLI missing")
    parser.add_argument("--fallback-toml", action="store_true", help="Write ~/.codex/config.toml directly")
    parser.add_argument(
        "--dsh-profile",
        default=DEFAULT_DSH_PROFILE,
        help=f"DSH profile name under ~/.dsh/profiles/ (default: {DEFAULT_DSH_PROFILE})",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    parser.add_argument("--guide", action="store_true", help="Print beginner dual-mode setup guide")
    parser.add_argument("--status", action="store_true", help="Show local configuration status")
    parser.add_argument("--check", action="store_true", help="Check cloud MCP or local-bge BGE API connectivity")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15)")
    return parser


def _run_mode_check(
    mode: str,
    endpoint: str,
    api_key: str | None,
    api_base_url: str,
    embed_model: str,
    rerank_model: str,
    db_path: Path,
    timeout: float,
) -> tuple[int, list[str]]:
    if mode == "local-bge":
        _script_dir = str(Path(__file__).resolve().parent)
        if _script_dir not in sys.path:
            sys.path.insert(0, _script_dir)
        from local_memory_engine import check_bge_connectivity  # noqa: PLC0415

        return check_bge_connectivity(
            base_url=api_base_url,
            api_key=api_key,
            embed_model=embed_model,
            rerank_model=rerank_model,
            timeout=timeout,
            db_path=db_path,
        )
    return check_connection(endpoint, api_key, timeout=timeout)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if not any((args.guide, args.setup, args.save_config, args.install, args.uninstall, args.status, args.check)):
        parser.print_help()
        return 0

    try:
        cfg_path = args.config_path.expanduser()
        saved_cfg = load_saved_config(cfg_path)
        saved_mode = _as_str(saved_cfg.get("mode"))
        active_mode = args.mode or (saved_mode if saved_mode in SUPPORTED_MODES else "cloud")

        endpoint, api_key, key_source = resolve_endpoint_and_key(
            endpoint_arg=args.endpoint,
            base_url_arg=args.base_url,
            api_key_arg=args.api_key,
            config_path=cfg_path,
        )
        api_base_url = _derive_api_base_url(endpoint, args.api_base_url or args.base_url, saved_cfg)
        embed_model = (args.embed_model or _as_str(saved_cfg.get("embed_model")) or DEFAULT_EMBED_MODEL).strip()
        rerank_model = (args.rerank_model or _as_str(saved_cfg.get("rerank_model")) or DEFAULT_RERANK_MODEL).strip()
        llm_model = (args.llm_model or _as_str(saved_cfg.get("llm_model")) or DEFAULT_FALLBACK_LLM_MODEL).strip()
        db_path = (
            args.db_path.expanduser()
            if args.db_path is not None
            else Path(_as_str(saved_cfg.get("db_path")) or str(DEFAULT_DB_PATH)).expanduser()
        )

        if args.guide:
            print(render_setup_guide(endpoint=endpoint))
            if not any((args.setup, args.save_config, args.install, args.uninstall, args.status, args.check)):
                return 0

        if args.setup:
            if not api_key:
                raise ConfigError(
                    "No API key found. Get a key at https://modelflux.cn/keys "
                    "(default permissions are enough), then run:\n"
                    '  # Agents with own LLM (WorkBuddy DeepSeek, Claude Code, Codex, Antigravity):\n'
                    '  python3 scripts/setup_memory_mcp.py --setup --mode local-bge --api-key "sk-YOUR_API_KEY"\n'
                    '  # Or cloud sync + web workbench:\n'
                    '  python3 scripts/setup_memory_mcp.py --setup --mode cloud --api-key "sk-YOUR_API_KEY"\n'
                    "Tip: existing LLM/model configs in your clients will NOT be modified. "
                    "Run with --guide for full instructions."
                )
            print(f"[INFO] Mode: {active_mode} | Existing LLM/model settings in your clients are preserved untouched.")
            if active_mode == "local-bge":
                print(
                    f"[INFO] Local-BGE config: api_base={api_base_url}, embed={embed_model}, "
                    f"rerank={rerank_model}, db={db_path}"
                )
            if not args.dry_run:
                saved_path = save_config(
                    endpoint,
                    api_key,
                    config_path=cfg_path,
                    mode=active_mode,
                    api_base_url=api_base_url,
                    embed_model=embed_model,
                    rerank_model=rerank_model,
                    llm_model=llm_model,
                    db_path=db_path,
                )
                key_source = str(saved_path)
                print(f"[OK] Saved config to {saved_path} (mode={active_mode}, key={mask_key(api_key)})")
            else:
                print(f"[dry-run] Would save config (mode={active_mode}, endpoint={endpoint}, key={mask_key(api_key)})")
            resolved_home = Path.home()
            targets = detect_installed_clients(resolved_home, dsh_profile=args.dsh_profile)
            model_states = detect_existing_model_config(resolved_home)
            print(f"[INFO] Detected client(s): {', '.join(targets)}")
            for msg in install_clients(
                targets,
                endpoint=endpoint,
                api_key=api_key,
                dry_run=args.dry_run,
                fallback_json=True,
                fallback_toml=True,
                dsh_profile=args.dsh_profile,
                install_rules=not args.no_rules,
                home=resolved_home,
                mode=active_mode,
            ):
                print(msg)
            if active_mode == "cloud" and "codex" in targets and not (os.environ.get(ENV_KEY_NAME) or "").strip():
                print(f"[INFO] {ENV_KEY_NAME} is not set in current environment. For Codex, run:")
                print(f'  macOS/Linux: export {ENV_KEY_NAME}="sk-YOUR_API_KEY"')
                print(f'  Windows    : setx {ENV_KEY_NAME} "sk-YOUR_API_KEY"')
            if any(not model_states.get(c, {}).get("detected") for c in targets):
                print("[TIP] If a client has no LLM configured yet, you can reuse the same Model Flux key: https://modelflux.cn/docs/")
            if args.dry_run:
                return 0
            code, lines = _run_mode_check(
                active_mode,
                endpoint,
                api_key,
                api_base_url,
                embed_model,
                rerank_model,
                db_path,
                args.timeout,
            )
            for line in lines:
                print(line)
            return code

        if args.save_config:
            if not api_key:
                raise ConfigError("Please pass --api-key or set MODELFLUX_API_KEY with --save-config")
            saved_path = save_config(
                endpoint,
                api_key,
                config_path=cfg_path,
                mode=args.mode or saved_mode,
                api_base_url=api_base_url if (args.api_base_url or args.mode == "local-bge") else None,
                embed_model=args.embed_model,
                rerank_model=args.rerank_model,
                llm_model=args.llm_model,
                db_path=args.db_path,
            )
            key_source = str(saved_path)
            print(f"[OK] Saved config to {saved_path} (endpoint={endpoint}, key={mask_key(api_key)})")

        if args.uninstall:
            for msg in uninstall_clients(
                args.uninstall,
                dry_run=args.dry_run,
                dsh_profile=args.dsh_profile,
            ):
                print(msg)

        if args.install:
            for msg in install_clients(
                args.install,
                endpoint=endpoint,
                api_key=api_key,
                dry_run=args.dry_run,
                fallback_json=args.fallback_json,
                fallback_toml=args.fallback_toml,
                dsh_profile=args.dsh_profile,
                install_rules=not args.no_rules,
                mode=active_mode,
            ):
                print(msg)

        if args.status:
            status = inspect_status(endpoint, api_key, key_source, dsh_profile=args.dsh_profile, mode=active_mode)
            print(f"Mode     : {status['mode']}")
            if active_mode == "local-bge":
                print(f"API Base : {api_base_url} (embed={embed_model}, rerank={rerank_model})")
                print(f"Local DB : {db_path}")
            else:
                print(f"Endpoint : {status['endpoint']}")
            print(f"API Key  : {status['key_masked']} (source: {status['key_source']})")
            env_set = bool((os.environ.get(ENV_KEY_NAME) or "").strip())
            for client, info in status["clients"].items():
                mark = "configured" if info["configured"] else "not configured"
                if info["configured"] and info.get("transport"):
                    mark = f"configured [{info['transport']}]"
                rules_note = ""
                if "rules_configured" in info:
                    rules_note = f" | rules: {'configured' if info['rules_configured'] else 'not configured'}"
                model_note = f" | model: {info['existing_model_note']}" if info.get("existing_model_note") else ""
                print(f"  - {client:12s}: {mark} ({info['path']}){rules_note}{model_note}")
                if client == "codex" and info["configured"] and info.get("transport") == "cloud-http":
                    print(f"                  env {ENV_KEY_NAME}: {'set' if env_set else 'not set'}")

        if args.check:
            code, lines = _run_mode_check(
                active_mode,
                endpoint,
                api_key,
                api_base_url,
                embed_model,
                rerank_model,
                db_path,
                args.timeout,
            )
            for line in lines:
                print(line)
            return code

        return 0
    except ConfigError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
