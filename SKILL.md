---
name: modelflux-memory
description: 双模跨 Agent 记忆引擎（v2.0.1）：支持 `local-bge`（本地双时态 SQLite + Model Flux `bge-m3` 向量与 `bge-reranker-v2-m3` 重排，Agent 复用自带大模型零重复调用）与 `cloud`（托管 `/mcp/memory` 多设备云同步 + 网页关系脑图），一键接入 Claude Code、Codex、Antigravity、WorkBuddy、DSH。当用户提到“配置 AI 记忆”“接入 modelflux-memory”“跨 Agent 共享记忆”“记住这个约定”“查一下之前记住的结论”“本地记忆只用 bge”或排查记忆连通性时使用。
metadata:
  author: "Model Flux"
  homepage: "https://modelflux.cn/ai-memory"
  repository: "https://github.com/pangxin12345/modelflux-memory"
  license: "MIT"
  version: "2.0.1"
---

# Model Flux AI 记忆助手（modelflux-memory v2.0.1）

**记忆的核心是“记忆”，不是抢占你的大模型。** Claude Code、Codex、Antigravity、WorkBuddy（自带 DeepSeek）等工具本身已经具备大模型调用能力，因此 `modelflux-memory` v2.0.0 提供**双模架构**，**绝不覆盖或修改你各客户端原有的 LLM 配置**，且**全程仅依赖 Python 3.8+ 标准库**：

| 模式 | 谁负责抽取三元组？ | 记忆存储位置 | Model Flux 负责什么？ | 适用场景 |
| --- | --- | --- | --- | --- |
| **`--mode local-bge`**（**推荐自带大模型用户**） | **Agent 自己**（如 WorkBuddy DeepSeek / Claude / GPT）调用 `add_triplet` | 本机 `~/.modelflux-memory/memory.db`（双时态 SQLite，五端 stdio MCP 共享） | **仅 `bge-m3` 向量化 + `bge-reranker-v2-m3` 重排**（零云端 LLM 重复计费） | 只在本机多工具共享、自带大模型不想重复花钱 |
| **`--mode cloud`** | 优先 Agent 自抽 `add_triplet`（¥0.02/次），也支持服务端 `add_memory`（¥0.08/次） | Model Flux 云端专属空间（`https://modelflux.cn/mcp/memory`） | 全托管双时态图谱 + `/memory` 网页关系脑图 + Auto Core Memory | 多设备云同步、可视化管理、团队/无自带模型场景 |

> 若某个客户端连大模型都还没配，可选用**同一把 Model Flux Key** 接入 [Codex 接入](https://modelflux.cn/docs/codex/)、[Claude Code 接入](https://modelflux.cn/docs/claude-code/) 或 [文档总览](https://modelflux.cn/docs/)。

把 `SCRIPT` 设为本 Skill 目录下 `scripts/setup_memory_mcp.py` 的绝对路径（macOS/Linux 默认 `~/.codex/skills/modelflux-memory/scripts/setup_memory_mcp.py`，Windows 把 `python3` 换为 `python` 或 `py -3`）。

---

## 1. 零基础交互式配置流程（用户不会配时 Agent 怎么引导）

当用户说“帮我接入记忆 / 我不会配 / WorkBuddy 自带 DeepSeek 怎么接 / 需要配好几个模型吗”时，按以下 4 步完成引导：

1. **先做只读巡检**：运行 `python3 "$SCRIPT" --status` 查看本机已装客户端、当前模式、Key 状态与各端已有模型状态（也可跑 `--guide` 展示双模说明）。
2. **只问 1 个简单选择**：告诉用户**“你不用配任何记忆模型，只需一把 Key，原有模型不会被改动”**，并问一句：
   - **选 `local-bge`**（默认推荐给 WorkBuddy / Claude Code / Codex / Antigravity 等自带大模型工具）：本机共享库 + 只调 Model Flux 的 `bge-m3` / `bge-reranker-v2-m3`；
   - **选 `cloud`**：需要多台设备云同步、`/memory` 网页关系脑图或服务端自动提炼记忆。
   若缺 Key，指引前往 `https://modelflux.cn/keys` 领取（默认权限即可），**绝不在对话中回显明文 Key**。
3. **一键挂载**：
   ```bash
   # 模式一（推荐）：local-bge — Agent 用自带大模型，Model Flux 只跑 bge-m3 + bge-reranker-v2-m3
   python3 "$SCRIPT" --setup --mode local-bge --api-key "sk-YOUR_API_KEY"

   # 模式二：cloud — 多设备云同步 + 网页关系脑图 + Auto Core Memory
   python3 "$SCRIPT" --setup --mode cloud --api-key "sk-YOUR_API_KEY"
   ```
   - `local-bge` 模式下，脚本把 `scripts/local_memory_mcp.py` 以 `stdio` MCP 写入已检测客户端（**Codex 也无需手动 `export MODELFLUX_API_KEY`**，直接读取 `~/.modelflux-memory.json`）。
   - `cloud` 模式下，若含 Codex 且未设置 `MODELFLUX_API_KEY`，提示用户运行对应 OS 的 `export` / `setx` 命令。
   - **客户端生效提示**：
     - **Antigravity**：写入 `~/.gemini/config/mcp_config.json`（`0600`）后，在 `MCP Servers` 面板刷新或重开会话。
     - **WorkBuddy**：写入 `~/.workbuddy/mcp.json`（`0600`）后，重启 WorkBuddy 并在 MCP 设置中启用/信任 `modelflux-memory`。
     - **DSH（DeepSeek Harness）**：写入 `~/.dsh/profiles/<profile>/cordis.patch.yml`（`0600`）后，重启 DSH。
4. **必跑自检**：执行 `python3 "$SCRIPT" --check` 确认退出码为 `0`（`local-bge` 会实测本地 SQLite 可写 + `bge-m3` + `bge-reranker-v2-m3`；`cloud` 会实测 `/api/memory/public-status` 与 `/mcp/memory`），并明确告知用户**原有的大模型配置未被修改**。

### 退出码与安全移除

- `--check` 退出码：`0` = 就绪且鉴权通过；`2` = 网络/服务端异常或本地 DB 不可写；`3` = 缺少 Key 或 Key 无效（`401` / `403`）；`5` =（仅 `cloud`）端点可达但服务端尚未开启云端 AI 记忆。
- 安全卸载：`python3 "$SCRIPT" --uninstall <claude-code|codex|antigravity|workbuddy|dsh|all>` 仅移除 `modelflux-memory` 及自动注入的分层规则标记块，修改前自动生成 `.bak` 备份。
- 无 LLM 的纯命令行兜底：可直接运行 `python3 scripts/local_memory_engine.py status|check|add-triplet|add-memory|search|list|forget|export`（`add-memory --use-llm-fallback` 仅在无自带大模型时按需调用 `deepseek-flash-nothink`）。

---

## 2. 自动分层原则（硬规矩留本地，跨端结论入图谱）

1. **硬规矩留本地**：已在 `AGENTS.md`、`CLAUDE.md`、`GEMINI.md` 或全局规则文件写明的纪律与安全红线，不要重复写入记忆库。
2. **长期结论入图谱**：仅沉淀换工具或下个月仍会用到的架构决策、工作流偏好、已验证根因与明确待办；一次性调试、日志和猜测留在本地会话。
3. **冲突优先级**：安全与流程红线以本地规则为准；业务偏好、技术选型与结论以记忆库最新有效边为准。

---

## 3. 什么时候先查记忆（Recall First）

在开始编码/架构设计、排查问题/续接调研、跨工具切换会话之前，优先调用 `search_memory_facts`：

- 用 `2–5` 个精准实体或主题词（例：`project-api database version`），不要塞入整段源码或堆栈。
- `local-bge` 模式默认先用 `bge-m3` 语义召回，再用 `bge-reranker-v2-m3` 精排；排查历史状态时传 `as_of` ISO 时间戳即可回溯当时有效事实。

---

## 4. 怎么写入最省钱、最准确（Prefer `add_triplet`）

- **自带大模型工具（WorkBuddy DeepSeek / Claude Code / Codex / Antigravity）一律优先调用 `add_triplet`**：
  - 由当前 Agent 自己把结论整理成 `(source_node_name, edge_name, target_node_name, fact)`；
  - `local-bge` 模式下 **0 次云端 LLM 调用**（仅 `bge-m3` 向量化）；
  - `cloud` 模式下单价 **¥0.02/次**（比服务端 LLM 抽取 `add_memory` 的 ¥0.08/次省 75%）。
- 仅在需要写入简洁备忘（`local-bge` 默认仍走直存 + `bge-m3`，不调云端 LLM）或确实无自带大模型需服务端代抽时，才调用 `add_memory`（`local-bge` 下需显式传 `use_llm_fallback=true`）。
- **严禁写入**：任何 API Key、密码、Cookie、私钥、访问令牌、原始终端输出、大段构建/报错日志、未验证猜测。
- **双层防线与硬护栏**：
  - `local-bge` 在写入 SQLite 与调用 `bge-m3` **之前**自动执行 `scripts/secret_scan.py`（15 种模式拦截），单条上限 **2,000 字**，活跃上限 **5,000 条**。
  - `cloud` 写入前也请先跑 `python3 "$(dirname "$SCRIPT")/secret_scan.py" "$episode_body"`（退出码 `0` = 干净可写）。
- **计费说明（两套口径清晰区分）**：
  - `local-bge` 模式：**直接按余额实时扣费**（不受云端限时免费开关影响）；`bge-m3`（`/v1/embeddings`）≤2K Token **¥0.002/次**、`bge-reranker-v2-m3`（`/v1/rerank`）≤4K Token **¥0.003/次**（超长批量 ¥2/百万 Token，实时价格见 [模型广场](https://modelflux.cn/pricing)）。注意执行 `--check` 会向两个 BGE 模型各发 1 次最小探针请求，按标准价计费。
  - `cloud` 模式：无月租、无容量套餐（当前开放**限时免费体验**，实时状态见 `https://modelflux.cn/ai-memory`）；正式按次参考价为握手/状态/清理 ¥0、查询与列表 ¥0.002/次、`add_triplet` ¥0.02/次、`add_memory` / `summarize_saga` ¥0.08/次，全图聚类 `build_communities` 默认关闭。

---

## 5. 实时冲突消解与数据可移植

当依赖版本、技术选型或用户偏好变更时，**直接写入相同 `(subject, relation)` 的新结论**。双时态图谱不会删掉旧记录，而是将旧边标记 `invalid_at` 退出默认召回，并保留历史审计时间线。

- `local-bge`：随时调用 `export_memories` 或 `python3 scripts/local_memory_engine.py export --format markdown|json` 导出全部有效与历史记忆。
- `cloud`：前往 `https://modelflux.cn/memory` 查看交互式关系脑图、逐条「遗忘」误记内容或一键导出 **Markdown / JSON**。
