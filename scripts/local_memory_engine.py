#!/usr/bin/env python3
"""Bi-temporal local SQLite memory engine powered by Model Flux BGE APIs.

Design (v2.0.0 dual-mode):
  - Agents that already have their own LLM (e.g., WorkBuddy DeepSeek, Claude Code,
    Codex, Antigravity) extract clean `(subject, relation, object, fact)` triplets
    locally and call `add_triplet`. ZERO cloud LLM calls are made.
  - Model Flux handles ONLY `bge-m3` embeddings (`/v1/embeddings`) and
    `bge-reranker-v2-m3` reranking (`/v1/rerank`) using the user's single API key.
  - Optional `use_llm_fallback=True` calls `/v1/chat/completions` solely for CLIs
    that do not have a built-in LLM.

Pure Python 3.8+ standard library. Zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

try:
    from secret_scan import scan as _scan_secrets
except ImportError:  # pragma: no cover - fallback when imported as package/module
    _SCRIPT_DIR = str(Path(__file__).resolve().parent)
    if _SCRIPT_DIR not in sys.path:
        sys.path.insert(0, _SCRIPT_DIR)
    from secret_scan import scan as _scan_secrets  # type: ignore[no-redef]

ENGINE_VERSION = "2.0.1"
DEFAULT_API_BASE_URL = "https://modelflux.cn/v1"
DEFAULT_EMBED_MODEL = "bge-m3"
DEFAULT_RERANK_MODEL = "bge-reranker-v2-m3"
DEFAULT_FALLBACK_LLM_MODEL = "deepseek-flash-nothink"
DEFAULT_CONFIG_PATH = Path.home() / ".modelflux-memory.json"
DEFAULT_DB_PATH = Path.home() / ".modelflux-memory" / "memory.db"
ENV_KEY_NAME = "MODELFLUX_API_KEY"
MAX_FACT_CHARS = 2000
MAX_ACTIVE_FACTS = 5000


class MemoryEngineError(RuntimeError):
    """Structured error raised by the local BGE memory engine."""

    def __init__(self, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.details is not None:
            payload["details"] = self.details
        return payload


def mask_key(key: str | None) -> str:
    if not key:
        return "(none)"
    cleaned = key.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:5]}...{cleaned[-4:]}"


def now_utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_api_base_url(raw: str | None) -> str:
    value = (raw or "").strip() or DEFAULT_API_BASE_URL
    if not re.match(r"^https?://", value, re.IGNORECASE):
        raise MemoryEngineError("invalid_config", f"API base URL must start with http:// or https://: {value}")
    parsed = urllib.parse.urlsplit(value)
    if not parsed.netloc:
        raise MemoryEngineError("invalid_config", f"Invalid API base URL: {value}")
    path = parsed.path.rstrip("/")
    if path.endswith("/mcp/memory"):
        path = path[: -len("/mcp/memory")].rstrip("/")
    if not path.endswith("/v1"):
        path = f"{path}/v1" if path else "/v1"
    return urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))


def load_runtime_settings(
    config_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load local BGE runtime settings from overrides > env > config file > defaults."""
    cfg_path = (config_path or DEFAULT_CONFIG_PATH).expanduser()
    saved: dict[str, Any] = {}
    if cfg_path.exists():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                saved = loaded
        except (OSError, json.JSONDecodeError):
            saved = {}

    ov = overrides or {}

    def _pick(*values: Any) -> str:
        for val in values:
            if isinstance(val, str) and val.strip():
                return val.strip()
        return ""

    raw_base = _pick(
        ov.get("api_base_url"),
        os.environ.get("MODELFLUX_API_BASE_URL"),
        saved.get("api_base_url"),
        saved.get("endpoint"),
        DEFAULT_API_BASE_URL,
    )
    api_base_url = normalize_api_base_url(raw_base)

    api_key = _pick(
        ov.get("api_key"),
        os.environ.get(ENV_KEY_NAME),
        saved.get("api_key"),
    ) or None

    embed_model = _pick(
        ov.get("embed_model"),
        os.environ.get("MODELFLUX_EMBED_MODEL"),
        saved.get("embed_model"),
        DEFAULT_EMBED_MODEL,
    )
    rerank_model = _pick(
        ov.get("rerank_model"),
        os.environ.get("MODELFLUX_RERANK_MODEL"),
        saved.get("rerank_model"),
        DEFAULT_RERANK_MODEL,
    )
    fallback_llm_model = _pick(
        ov.get("llm_model"),
        os.environ.get("MODELFLUX_LLM_MODEL"),
        saved.get("llm_model"),
        DEFAULT_FALLBACK_LLM_MODEL,
    )
    db_raw = _pick(
        str(ov.get("db_path")) if ov.get("db_path") else "",
        os.environ.get("MODELFLUX_MEMORY_DB"),
        saved.get("db_path"),
    )
    db_path = Path(db_raw).expanduser() if db_raw else DEFAULT_DB_PATH
    timeout_val = ov.get("timeout")
    timeout = float(timeout_val) if timeout_val is not None else 20.0

    return {
        "config_path": str(cfg_path),
        "api_base_url": api_base_url,
        "api_key": api_key,
        "embed_model": embed_model,
        "rerank_model": rerank_model,
        "llm_model": fallback_llm_model,
        "db_path": str(db_path),
        "timeout": timeout,
        "mode": _pick(ov.get("mode"), saved.get("mode"), "local-bge"),
    }


def _http_post_json(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: float = 20.0,
) -> dict[str, Any]:
    if not api_key:
        raise MemoryEngineError(
            "auth_error",
            "Missing API key. Get one at https://modelflux.cn/keys and run setup_memory_mcp.py --setup --mode local-bge --api-key sk-...",
        )
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": f"modelflux-memory-local-bge/{ENGINE_VERSION}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(8 * 1024 * 1024)
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(parsed, dict):
                raise MemoryEngineError("api_error", f"Unexpected non-object JSON from {url}")
            return parsed
    except urllib.error.HTTPError as exc:
        raw_err = ""
        try:
            if exc.fp is not None:
                raw_err = exc.read(4096).decode("utf-8", errors="replace").strip()
        except Exception:
            raw_err = ""
        detail = raw_err[:300] if raw_err else f"HTTP {exc.code}"
        if exc.code in (401, 403):
            raise MemoryEngineError(
                "auth_error",
                f"API key rejected (HTTP {exc.code}) at {url}. Verify or renew your key at https://modelflux.cn/keys.",
                details=detail,
            ) from exc
        if exc.code in (402, 429):
            raise MemoryEngineError(
                "quota_error",
                f"Quota or rate limit reached (HTTP {exc.code}) at {url}.",
                details=detail,
            ) from exc
        raise MemoryEngineError(
            "api_error",
            f"Upstream API error (HTTP {exc.code}) at {url}: {detail}",
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MemoryEngineError("network_error", f"Failed to reach {url}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise MemoryEngineError("api_error", f"Invalid JSON returned from {url}: {exc}") from exc


def embed_texts(
    texts: list[str],
    base_url: str,
    api_key: str,
    model: str = DEFAULT_EMBED_MODEL,
    timeout: float = 20.0,
) -> list[list[float]]:
    if not texts:
        return []
    url = f"{normalize_api_base_url(base_url)}/embeddings"
    body = _http_post_json(url, api_key, {"model": model, "input": texts}, timeout=timeout)
    items = body.get("data")
    if not isinstance(items, list) or len(items) != len(texts):
        raise MemoryEngineError("api_error", f"Embeddings API returned unexpected data count for model '{model}'.")
    indexed: list[tuple[int, list[float]]] = []
    for pos, item in enumerate(items):
        if not isinstance(item, dict) or not isinstance(item.get("embedding"), list):
            raise MemoryEngineError("api_error", f"Embeddings API item {pos} missing vector.")
        idx = int(item.get("index", pos))
        vec = [float(x) for x in item["embedding"]]
        indexed.append((idx, vec))
    indexed.sort(key=lambda pair: pair[0])
    return [vec for _, vec in indexed]


def rerank_documents(
    query: str,
    documents: list[str],
    base_url: str,
    api_key: str,
    model: str = DEFAULT_RERANK_MODEL,
    top_n: int = 8,
    timeout: float = 20.0,
) -> list[tuple[int, float]]:
    if not documents:
        return []
    url = f"{normalize_api_base_url(base_url)}/rerank"
    payload = {
        "model": model,
        "query": query,
        "documents": documents,
        "top_n": max(1, min(int(top_n), len(documents))),
    }
    body = _http_post_json(url, api_key, payload, timeout=timeout)
    results = body.get("results")
    if not isinstance(results, list):
        raise MemoryEngineError("api_error", f"Rerank API returned unexpected payload for model '{model}'.")
    scored: list[tuple[int, float]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        idx = int(item.get("index", -1))
        if 0 <= idx < len(documents):
            score = float(item.get("relevance_score", 0.0))
            scored.append((idx, score))
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[: payload["top_n"]]


def extract_triplets_with_llm(
    text: str,
    base_url: str,
    api_key: str,
    model: str = DEFAULT_FALLBACK_LLM_MODEL,
    timeout: float = 30.0,
) -> list[dict[str, str]]:
    """Opt-in fallback LLM triplet extractor for clients without their own LLM."""
    url = f"{normalize_api_base_url(base_url)}/chat/completions"
    system_prompt = (
        "Extract durable technical facts from the user note as a strict JSON array. "
        'Each element must be an object with string keys: "subject", "relation", "object", "fact". '
        "Use concise UPPER_SNAKE_CASE English or short Chinese relation labels. "
        "Output ONLY valid JSON with no extra explanation."
    )
    body = _http_post_json(
        url,
        api_key,
        {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        },
        timeout=timeout,
    )
    choices = body.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise MemoryEngineError("api_error", f"LLM fallback returned no choices for model '{model}'.")
    content = str(((choices[0].get("message") or {}).get("content")) or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content, flags=re.IGNORECASE)
        content = re.sub(r"\s*```$", "", content)
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise MemoryEngineError("api_error", f"LLM fallback did not return valid JSON: {exc}") from exc
    if not isinstance(parsed, list):
        raise MemoryEngineError("api_error", "LLM fallback response must be a JSON array.")
    triplets: list[dict[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        subj = str(item.get("subject") or "").strip()
        rel = str(item.get("relation") or "").strip()
        obj = str(item.get("object") or "").strip()
        fact = str(item.get("fact") or "").strip()
        if subj and rel and obj:
            triplets.append(
                {
                    "subject": subj,
                    "relation": rel,
                    "object": obj,
                    "fact": fact or f"{subj} {rel} {obj}",
                }
            )
    if not triplets:
        raise MemoryEngineError("api_error", "LLM fallback extracted zero usable triplets.")
    return triplets


def check_bge_connectivity(
    base_url: str,
    api_key: str | None,
    embed_model: str = DEFAULT_EMBED_MODEL,
    rerank_model: str = DEFAULT_RERANK_MODEL,
    timeout: float = 15.0,
    db_path: Path | None = None,
) -> tuple[int, list[str]]:
    """Verify Model Flux BGE embedding + rerank APIs and local SQLite writability.

    Exit codes match setup_memory_mcp.py:
      0 = ready & authenticated
      2 = network/upstream error or unwritable DB
      3 = missing or rejected API key (401/403)
    """
    lines: list[str] = []
    clean_base = normalize_api_base_url(base_url)

    if db_path is not None:
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                os.chmod(db_path.parent, 0o700)
            probe_store = LocalMemoryStore(db_path=db_path, api_base_url=clean_base, api_key=api_key)
            probe_store.close()
            lines.append(f"[OK] Local bi-temporal SQLite DB writable: {db_path}")
        except Exception as exc:
            lines.append(f"[ERROR] Local SQLite DB is not writable ({db_path}): {exc}")
            return 2, lines

    if not api_key:
        lines.append(
            "[AUTH_REQUIRED] No API key found. Get one at https://modelflux.cn/keys "
            "and run --setup --mode local-bge --api-key sk-..."
        )
        return 3, lines

    try:
        vecs = embed_texts(["ping"], clean_base, api_key, model=embed_model, timeout=timeout)
        dim = len(vecs[0]) if vecs else 0
        lines.append(f"[OK] Embedding API ready: {embed_model} (dim={dim}, base={clean_base})")
    except MemoryEngineError as exc:
        if exc.code == "auth_error":
            lines.append(f"[AUTH_REQUIRED] {exc.message}")
            return 3, lines
        lines.append(f"[ERROR] Embedding check failed ({embed_model}): {exc.message}")
        return 2, lines

    try:
        ranked = rerank_documents("ping", ["ping"], clean_base, api_key, model=rerank_model, top_n=1, timeout=timeout)
        score = ranked[0][1] if ranked else 0.0
        lines.append(f"[OK] Rerank API ready: {rerank_model} (top_score={score:.4f})")
        lines.append(
            f"[INFO] Probe sent 1 minimal request each to {embed_model} and {rerank_model} "
            "(standard BGE pricing applies)."
        )
    except MemoryEngineError as exc:
        if exc.code == "auth_error":
            lines.append(f"[AUTH_REQUIRED] {exc.message}")
            return 3, lines
        lines.append(f"[ERROR] Rerank check failed ({rerank_model}): {exc.message}")
        return 2, lines

    return 0, lines


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _token_overlap_score(query: str, text: str) -> float:
    q_tokens = set(re.findall(r"[\w\u4e00-\u9fff]+", query.lower()))
    if not q_tokens:
        return 0.0
    t_lower = text.lower()
    hits = sum(1 for tok in q_tokens if tok in t_lower)
    return hits / len(q_tokens)


class LocalMemoryStore:
    """Bi-temporal SQLite knowledge graph backed by Model Flux BGE embedding & rerank."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        api_base_url: str = DEFAULT_API_BASE_URL,
        api_key: str | None = None,
        embed_model: str = DEFAULT_EMBED_MODEL,
        rerank_model: str = DEFAULT_RERANK_MODEL,
        fallback_llm_model: str = DEFAULT_FALLBACK_LLM_MODEL,
        timeout: float = 20.0,
        embed_fn: Callable[..., list[list[float]]] | None = None,
        rerank_fn: Callable[..., list[tuple[int, float]]] | None = None,
        llm_extract_fn: Callable[..., list[dict[str, str]]] | None = None,
    ) -> None:
        self.db_path = Path(db_path).expanduser()
        self.api_base_url = normalize_api_base_url(api_base_url)
        self.api_key = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None
        self.embed_model = embed_model
        self.rerank_model = rerank_model
        self.fallback_llm_model = fallback_llm_model
        self.timeout = timeout
        self._embed_fn = embed_fn or embed_texts
        self._rerank_fn = rerank_fn or rerank_documents
        self._llm_extract_fn = llm_extract_fn or extract_triplets_with_llm

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(self.db_path.parent, 0o700)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        if os.name != "nt" and self.db_path.exists():
            os.chmod(self.db_path, 0o600)
        self._init_schema()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    def _init_schema(self) -> None:
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                relation TEXT NOT NULL,
                object TEXT NOT NULL,
                fact TEXT NOT NULL,
                tags TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'agent-triplet',
                valid_at TEXT NOT NULL,
                invalid_at TEXT DEFAULT NULL,
                created_at TEXT NOT NULL,
                superseded_by TEXT DEFAULT NULL,
                embed_model TEXT NOT NULL DEFAULT '',
                embedding TEXT DEFAULT NULL
            );
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_facts_subj_rel_active ON facts(subject, relation, invalid_at);"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_facts_active_created ON facts(invalid_at, created_at);"
        )
        self._conn.commit()

    def _guard_text(self, text: str, label: str = "fact") -> str:
        cleaned = (text or "").strip()
        if not cleaned:
            raise MemoryEngineError("invalid_input", f"{label} cannot be empty.")
        if len(cleaned) > MAX_FACT_CHARS:
            raise MemoryEngineError(
                "limit_exceeded",
                f"{label} length ({len(cleaned)}) exceeds hard limit of {MAX_FACT_CHARS} characters. "
                "Summarize into 1-3 concise sentences or split into multiple entries.",
            )
        findings = _scan_secrets(cleaned)
        if findings:
            types = sorted({str(f.get("type", "secret")) for f in findings})
            raise MemoryEngineError(
                "secret_detected",
                f"Blocked before DB write / BGE API call: potential secret(s) detected ({', '.join(types)}). "
                "Redact secrets before storing.",
            )
        return cleaned

    def _active_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM facts WHERE invalid_at IS NULL").fetchone()
        return int(row["cnt"]) if row else 0

    def _require_key(self) -> str:
        if not self.api_key:
            raise MemoryEngineError(
                "auth_error",
                "Missing Model Flux API key for BGE embedding/rerank. "
                "Get one at https://modelflux.cn/keys and run setup_memory_mcp.py --setup --mode local-bge.",
            )
        return self.api_key

    def add_triplet(
        self,
        subject: str,
        relation: str,
        obj: str,
        fact: str,
        valid_at: str | None = None,
        tags: str = "",
        auto_supersede: bool = True,
        source: str = "agent-triplet",
    ) -> dict[str, Any]:
        subj = (subject or "").strip()
        rel = (relation or "").strip()
        target = (obj or "").strip()
        if not (subj and rel and target):
            raise MemoryEngineError("invalid_input", "subject, relation, and object are all required.")
        clean_fact = self._guard_text(fact, label="fact")
        self._guard_text(f"{subj} {rel} {target}", label="triplet")
        if self._active_count() >= MAX_ACTIVE_FACTS:
            raise MemoryEngineError(
                "limit_exceeded",
                f"Active memory count reached limit ({MAX_ACTIVE_FACTS}). Forget obsolete facts first.",
            )

        ts_now = now_utc_iso()
        ts_valid = (valid_at or "").strip() or ts_now
        embed_text = f"{subj} {rel} {target}: {clean_fact}"
        vectors = self._embed_fn(
            [embed_text],
            self.api_base_url,
            self._require_key(),
            model=self.embed_model,
            timeout=self.timeout,
        )
        if not vectors or not vectors[0]:
            raise MemoryEngineError("api_error", f"No embedding vector returned by '{self.embed_model}'.")
        vec_json = json.dumps(vectors[0], separators=(",", ":"))
        new_id = str(uuid.uuid4())
        superseded_ids: list[str] = []

        with self._conn:
            if auto_supersede:
                rows = self._conn.execute(
                    """
                    SELECT id FROM facts
                    WHERE invalid_at IS NULL
                      AND ((LOWER(subject) = LOWER(?) AND LOWER(relation) = LOWER(?))
                           OR LOWER(fact) = LOWER(?))
                    """,
                    (subj, rel, clean_fact),
                ).fetchall()
                superseded_ids = [str(r["id"]) for r in rows]
                if superseded_ids:
                    placeholders = ",".join("?" for _ in superseded_ids)
                    self._conn.execute(
                        f"UPDATE facts SET invalid_at = ?, superseded_by = ? WHERE id IN ({placeholders})",
                        (ts_valid, new_id, *superseded_ids),
                    )
            self._conn.execute(
                """
                INSERT INTO facts (
                    id, subject, relation, object, fact, tags, source,
                    valid_at, invalid_at, created_at, superseded_by, embed_model, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?)
                """,
                (
                    new_id,
                    subj,
                    rel,
                    target,
                    clean_fact,
                    (tags or "").strip(),
                    source,
                    ts_valid,
                    ts_now,
                    self.embed_model,
                    vec_json,
                ),
            )

        return {
            "id": new_id,
            "subject": subj,
            "relation": rel,
            "object": target,
            "fact": clean_fact,
            "valid_at": ts_valid,
            "superseded_ids": superseded_ids,
            "embed_model": self.embed_model,
            "source": source,
            "llm_called": source == "llm-fallback",
        }

    def add_memory(
        self,
        name: str,
        episode_body: str,
        tags: str = "",
        valid_at: str | None = None,
        use_llm_fallback: bool = False,
    ) -> dict[str, Any]:
        clean_name = (name or "").strip() or "MEMORY"
        clean_body = self._guard_text(episode_body, label="episode_body")
        self._guard_text(clean_name, label="name")

        if use_llm_fallback:
            triplets = self._llm_extract_fn(
                clean_body,
                self.api_base_url,
                self._require_key(),
                model=self.fallback_llm_model,
                timeout=max(self.timeout, 30.0),
            )
            saved = [
                self.add_triplet(
                    subject=t["subject"],
                    relation=t["relation"],
                    obj=t["object"],
                    fact=t["fact"],
                    valid_at=valid_at,
                    tags=tags,
                    auto_supersede=True,
                    source="llm-fallback",
                )
                for t in triplets
            ]
            return {
                "mode": "llm-fallback",
                "llm_called": True,
                "llm_model": self.fallback_llm_model,
                "embed_model": self.embed_model,
                "count": len(saved),
                "facts": saved,
            }

        saved_note = self.add_triplet(
            subject=clean_name,
            relation="MEMORY_NOTE",
            obj=clean_body[:80],
            fact=clean_body,
            valid_at=valid_at,
            tags=tags,
            auto_supersede=False,
            source="agent-memory",
        )
        return {
            "mode": "direct-bge",
            "llm_called": False,
            "embed_model": self.embed_model,
            "count": 1,
            "facts": [saved_note],
        }

    def search_memory_facts(
        self,
        query: str,
        top_k: int = 8,
        as_of: str | None = None,
        use_rerank: bool = True,
    ) -> dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise MemoryEngineError("invalid_input", "query cannot be empty.")
        limit = max(1, min(int(top_k), 50))
        as_of_clean = (as_of or "").strip() or None

        if as_of_clean is None:
            rows = self._conn.execute(
                """
                SELECT id, subject, relation, object, fact, tags, source,
                       valid_at, invalid_at, created_at, superseded_by, embed_model, embedding
                FROM facts
                WHERE invalid_at IS NULL
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT id, subject, relation, object, fact, tags, source,
                       valid_at, invalid_at, created_at, superseded_by, embed_model, embedding
                FROM facts
                WHERE valid_at <= ? AND (invalid_at IS NULL OR invalid_at > ?)
                ORDER BY valid_at DESC, created_at DESC, id DESC
                """,
                (as_of_clean, as_of_clean),
            ).fetchall()

        if not rows:
            return {
                "query": clean_query,
                "as_of": as_of_clean,
                "reranked": False,
                "embed_model": self.embed_model,
                "rerank_model": self.rerank_model if use_rerank else None,
                "facts": [],
            }

        query_vec = self._embed_fn(
            [clean_query],
            self.api_base_url,
            self._require_key(),
            model=self.embed_model,
            timeout=self.timeout,
        )[0]

        scored_candidates: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            vec: list[float] = []
            if row["embedding"]:
                try:
                    loaded_vec = json.loads(row["embedding"])
                    if isinstance(loaded_vec, list):
                        vec = [float(x) for x in loaded_vec]
                except (json.JSONDecodeError, ValueError):
                    vec = []
            cos = _cosine_similarity(query_vec, vec)
            lexical = _token_overlap_score(
                clean_query,
                f"{row['subject']} {row['relation']} {row['object']} {row['fact']} {row['tags']}",
            )
            combined = cos + 0.05 * lexical
            item = {
                "id": row["id"],
                "subject": row["subject"],
                "relation": row["relation"],
                "object": row["object"],
                "fact": row["fact"],
                "tags": row["tags"],
                "source": row["source"],
                "valid_at": row["valid_at"],
                "invalid_at": row["invalid_at"],
                "created_at": row["created_at"],
                "superseded_by": row["superseded_by"],
                "embed_model": row["embed_model"],
                "cosine_score": round(cos, 6),
                "score": round(combined, 6),
            }
            scored_candidates.append((combined, item))

        scored_candidates.sort(key=lambda pair: pair[0], reverse=True)
        pool_size = max(limit * 2, 10)
        pool = [item for _, item in scored_candidates[:pool_size]]

        reranked = False
        warning: str | None = None
        if use_rerank and len(pool) > 1:
            docs = [
                f"{item['subject']} | {item['relation']} | {item['object']} — {item['fact']}"
                for item in pool
            ]
            try:
                ranked = self._rerank_fn(
                    clean_query,
                    docs,
                    self.api_base_url,
                    self._require_key(),
                    model=self.rerank_model,
                    top_n=limit,
                    timeout=self.timeout,
                )
                reordered: list[dict[str, Any]] = []
                for idx, r_score in ranked:
                    entry = dict(pool[idx])
                    entry["rerank_score"] = round(float(r_score), 6)
                    entry["score"] = round(float(r_score), 6)
                    reordered.append(entry)
                if reordered:
                    pool = reordered
                    reranked = True
            except MemoryEngineError as exc:
                warning = f"Rerank unavailable ({exc.code}); returned embedding similarity order."
                pool = pool[:limit]
        else:
            pool = pool[:limit]

        result: dict[str, Any] = {
            "query": clean_query,
            "as_of": as_of_clean,
            "reranked": reranked,
            "embed_model": self.embed_model,
            "rerank_model": self.rerank_model if use_rerank else None,
            "facts": pool,
        }
        if warning:
            result["warning"] = warning
        return result

    def list_all_memories(
        self,
        include_invalid: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))
        where = "" if include_invalid else "WHERE invalid_at IS NULL"
        total_row = self._conn.execute(f"SELECT COUNT(*) AS cnt FROM facts {where}").fetchone()
        total = int(total_row["cnt"]) if total_row else 0
        rows = self._conn.execute(
            f"""
            SELECT id, subject, relation, object, fact, tags, source,
                   valid_at, invalid_at, created_at, superseded_by, embed_model
            FROM facts {where}
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (safe_limit, safe_offset),
        ).fetchall()
        return {
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "include_invalid": bool(include_invalid),
            "items": [dict(r) for r in rows],
        }

    def delete_entity_edge(self, fact_id: str, hard_delete: bool = False) -> dict[str, Any]:
        clean_id = (fact_id or "").strip()
        if not clean_id:
            raise MemoryEngineError("invalid_input", "fact id (uuid) is required.")
        existing = self._conn.execute(
            "SELECT id, invalid_at FROM facts WHERE id = ?",
            (clean_id,),
        ).fetchone()
        if not existing:
            return {"deleted": False, "id": clean_id, "reason": "not_found"}
        with self._conn:
            if hard_delete:
                self._conn.execute("DELETE FROM facts WHERE id = ?", (clean_id,))
                return {"deleted": True, "id": clean_id, "mode": "hard"}
            ts_now = now_utc_iso()
            self._conn.execute(
                "UPDATE facts SET invalid_at = COALESCE(invalid_at, ?) WHERE id = ?",
                (ts_now, clean_id),
            )
            return {"deleted": True, "id": clean_id, "mode": "soft", "invalid_at": ts_now}

    def export_memories(self, fmt: str = "markdown", include_invalid: bool = True) -> str:
        where = "" if include_invalid else "WHERE invalid_at IS NULL"
        rows = self._conn.execute(
            f"""
            SELECT id, subject, relation, object, fact, tags, source,
                   valid_at, invalid_at, created_at, superseded_by, embed_model
            FROM facts {where}
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()
        items = [dict(r) for r in rows]
        fmt_clean = (fmt or "markdown").strip().lower()
        if fmt_clean == "json":
            return json.dumps(
                {
                    "exported_at": now_utc_iso(),
                    "mode": "local-bge",
                    "embed_model": self.embed_model,
                    "rerank_model": self.rerank_model,
                    "total": len(items),
                    "items": items,
                },
                indent=2,
                ensure_ascii=False,
            )

        active = [x for x in items if x["invalid_at"] is None]
        expired = [x for x in items if x["invalid_at"] is not None]
        lines = [
            "# Model Flux Local-BGE Memory Export",
            "",
            f"- Exported at: {now_utc_iso()}",
            f"- Active facts: {len(active)}",
            f"- Superseded/expired facts: {len(expired)}",
            f"- Embed / Rerank models: `{self.embed_model}` / `{self.rerank_model}`",
            "",
            "## Active Facts",
            "",
        ]
        if not active:
            lines.append("_None_")
        else:
            for item in active:
                tags_suffix = f" [tags: {item['tags']}]" if item["tags"] else ""
                lines.append(
                    f"- **({item['subject']} -> {item['relation']} -> {item['object']})**: "
                    f"{item['fact']}{tags_suffix} (`valid_at={item['valid_at']}`, `id={item['id']}`)"
                )
        if include_invalid:
            lines.extend(["", "## Superseded / Expired History", ""])
            if not expired:
                lines.append("_None_")
            else:
                for item in expired:
                    sup = f", `superseded_by={item['superseded_by']}`" if item["superseded_by"] else ""
                    lines.append(
                        f"- ~~({item['subject']} -> {item['relation']} -> {item['object']})~~: "
                        f"{item['fact']} (`valid_at={item['valid_at']}`, `invalid_at={item['invalid_at']}`{sup})"
                    )
        return "\n".join(lines) + "\n"

    def get_core_memory_summary(self, max_chars: int = 4000) -> str:
        """Return pinned rules/permanent memories followed by recent active facts."""
        rows = self._conn.execute(
            """
            SELECT subject, relation, object, fact
            FROM facts
            WHERE invalid_at IS NULL
            ORDER BY created_at DESC, id DESC
            LIMIT 100
            """
        ).fetchall()
        if not rows:
            return ""
        pinned_markers = ("[铁律规则]", "[永久铁律]", "[永久记忆]")
        pinned: list[str] = []
        recent: list[str] = []
        for row in rows:
            fact_text = str(row["fact"])
            line = f"- {row['subject']} | {row['relation']} | {row['object']}: {fact_text}"
            if any(m in fact_text or m in str(row["subject"]) for m in pinned_markers):
                pinned.append(line)
            else:
                recent.append(line)

        parts = ["[Local-BGE Active Core Memory]"]
        total_len = len(parts[0])
        for line in pinned + recent[:20]:
            if total_len + len(line) + 1 > max_chars:
                break
            parts.append(line)
            total_len += len(line) + 1
        return "\n".join(parts)

    def get_status(self) -> dict[str, Any]:
        active = self._active_count()
        total_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM facts").fetchone()
        total = int(total_row["cnt"]) if total_row else 0
        return {
            "mode": "local-bge",
            "version": ENGINE_VERSION,
            "db_path": str(self.db_path),
            "active_count": active,
            "expired_count": max(0, total - active),
            "api_base_url": self.api_base_url,
            "embed_model": self.embed_model,
            "rerank_model": self.rerank_model,
            "fallback_llm_model": self.fallback_llm_model,
            "key_configured": bool(self.api_key),
            "key_masked": mask_key(self.api_key),
        }


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local bi-temporal SQLite memory engine powered by Model Flux BGE.")
    parser.add_argument("--config-path", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--api-base-url", default=None)
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--embed-model", default=None)
    parser.add_argument("--rerank-model", default=None)
    parser.add_argument("--llm-model", default=None)
    parser.add_argument("--timeout", type=float, default=20.0)

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="Show local DB and BGE configuration status")
    sub.add_parser("check", help="Probe Model Flux BGE embedding/rerank APIs and DB writability")

    p_trip = sub.add_parser("add-triplet", help="Store a structured triplet (zero cloud LLM calls)")
    p_trip.add_argument("--subject", required=True)
    p_trip.add_argument("--relation", required=True)
    p_trip.add_argument("--object", required=True)
    p_trip.add_argument("--fact", required=True)
    p_trip.add_argument("--tags", default="")
    p_trip.add_argument("--valid-at", default=None)
    p_trip.add_argument("--no-supersede", action="store_true")

    p_mem = sub.add_parser("add-memory", help="Store a concise memory note (optional LLM fallback)")
    p_mem.add_argument("--name", required=True)
    p_mem.add_argument("--body", required=True)
    p_mem.add_argument("--tags", default="")
    p_mem.add_argument("--valid-at", default=None)
    p_mem.add_argument("--use-llm-fallback", action="store_true")

    p_search = sub.add_parser("search", help="Search facts using bge-m3 + bge-reranker-v2-m3")
    p_search.add_argument("query")
    p_search.add_argument("--top-k", type=int, default=8)
    p_search.add_argument("--as-of", default=None)
    p_search.add_argument("--no-rerank", action="store_true")

    p_list = sub.add_parser("list", help="List memories (newest first)")
    p_list.add_argument("--include-invalid", action="store_true")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.add_argument("--offset", type=int, default=0)

    p_forget = sub.add_parser("forget", help="Invalidate or hard-delete a memory fact by ID")
    p_forget.add_argument("id")
    p_forget.add_argument("--hard", action="store_true")

    p_export = sub.add_parser("export", help="Export memories as markdown or json")
    p_export.add_argument("--format", choices=["markdown", "json"], default="markdown")
    p_export.add_argument("--active-only", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if not args.command:
        parser.print_help()
        return 0

    try:
        settings = load_runtime_settings(
            config_path=args.config_path,
            overrides={
                "api_base_url": args.api_base_url,
                "api_key": args.api_key,
                "embed_model": args.embed_model,
                "rerank_model": args.rerank_model,
                "llm_model": args.llm_model,
                "db_path": str(args.db_path) if args.db_path else None,
                "timeout": args.timeout,
            },
        )
        if args.command == "check":
            code, lines = check_bge_connectivity(
                base_url=settings["api_base_url"],
                api_key=settings["api_key"],
                embed_model=settings["embed_model"],
                rerank_model=settings["rerank_model"],
                timeout=settings["timeout"],
                db_path=Path(settings["db_path"]),
            )
            for line in lines:
                print(line)
            return code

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
            if args.command == "status":
                print(json.dumps(store.get_status(), indent=2, ensure_ascii=False))
            elif args.command == "add-triplet":
                res = store.add_triplet(
                    subject=args.subject,
                    relation=args.relation,
                    obj=args.object,
                    fact=args.fact,
                    valid_at=args.valid_at,
                    tags=args.tags,
                    auto_supersede=not args.no_supersede,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.command == "add-memory":
                res = store.add_memory(
                    name=args.name,
                    episode_body=args.body,
                    tags=args.tags,
                    valid_at=args.valid_at,
                    use_llm_fallback=args.use_llm_fallback,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.command == "search":
                res = store.search_memory_facts(
                    query=args.query,
                    top_k=args.top_k,
                    as_of=args.as_of,
                    use_rerank=not args.no_rerank,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.command == "list":
                res = store.list_all_memories(
                    include_invalid=args.include_invalid,
                    limit=args.limit,
                    offset=args.offset,
                )
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.command == "forget":
                res = store.delete_entity_edge(args.id, hard_delete=args.hard)
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif args.command == "export":
                print(store.export_memories(fmt=args.format, include_invalid=not args.active_only), end="")
        finally:
            store.close()
        return 0
    except MemoryEngineError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
