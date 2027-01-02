<div align="center">

# 🧠 modelflux-memory

**跨 Agent 双模记忆引擎 · 自带大模型只调 BGE · 零依赖一键接入 Skill**  
*Dual-mode bi-temporal AI Memory Skill (`local-bge` + `cloud`) for WorkBuddy, Claude Code, Codex, Antigravity & DSH*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20%28stdlib%20only%29-brightgreen)](#-为什么选择-modelflux-memory)
[![5 Agents](https://img.shields.io/badge/Agents-WorkBuddy%20%7C%20Claude%20Code%20%7C%20Codex%20%7C%20Antigravity%20%7C%20DSH-7c3aed)](./SKILL.md)
[![AI Memory](https://img.shields.io/badge/AI%20Memory-modelflux.cn-0ea5e9)](https://modelflux.cn/ai-memory)
[![GitHub stars](https://img.shields.io/github/stars/pangxin12345/modelflux-memory?style=social)](https://github.com/pangxin12345/modelflux-memory)

[架构演示](#-跨-agent-分层架构演示) · [双模怎么选](#-双模架构怎么选local-bge-vs-cloud) · [30 秒上手](#-30-秒上手) · [计费与护栏](#-计费说明与安全护栏) · [常用参数](#-常用参数--cli-options) · [常见问题](#-常见问题) · [记忆工作台](https://modelflux.cn/memory)

</div>

> **核心理念：记忆最重要的就是记忆，绝不抢占你原有的大模型**  
> 例如 **WorkBuddy 自带 DeepSeek**、Claude Code 自带 Claude、Codex 自带 GPT、Antigravity 自带 Gemini——这些工具本身就具备大模型调用能力。`modelflux-memory` **v2.0.1** 全面升级为**双模架构**，只挂载共享记忆 MCP，**绝不覆盖或修改你原有的大模型配置**：  
> - **`local-bge` 模式（推荐自带大模型用户）**：Agent 用自带大模型抽三元组（`add_triplet`），本地双时态 SQLite 数据库（`~/.modelflux-memory/memory.db`）经五端 stdio MCP 共享；Model Flux **只提供 `bge-m3` 向量化与 `bge-reranker-v2-m3` 重排**——零云端 LLM 重复计费、零本地模型权重下载、只需一把 Key。  
> - **`cloud` 模式（推荐多设备云同步用户）**：接入全托管 `https://modelflux.cn/mcp/memory`，支持 `/memory` 网页关系脑图、Auto Core Memory 自动热记忆与跨设备同步（当前开放限时免费体验，标准按次计费见下表）。  
> - **还没配大模型也能顺便一站搞定**：如果某个工具连大模型都没配，可用同一把 Model Flux Key 接入 [Codex 接入](https://modelflux.cn/docs/codex/)、[Claude Code 接入](https://modelflux.cn/docs/claude-code/) 或 [完整文档](https://modelflux.cn/docs/)。

---

## ✨ 跨 Agent 分层架构演示

> 硬规矩留在本地规则文件（`AGENTS.md` / `CLAUDE.md` / `GEMINI.md`），跨端架构决策与踩坑结论沉淀到双时态知识图谱——换工具、开新会话不再“失忆”。

<p align="center">
  <img src="./assets/architecture-showcase.jpg" alt="Cross-agent shared memory layered architecture with MCP and bi-temporal knowledge graph" width="100%" />
</p>

<p align="center">
  <sub>从左到右：多端 Agent（WorkBuddy / Claude Code / Codex / Antigravity / DSH）→ MCP 记忆总线（`local-bge` stdio 或 `cloud` Streamable HTTP + 密钥扫描）→ 本地硬规则与双时态知识图谱（有效边 / 历史失效边）</sub>
</p>

---

## 🚀 为什么选择 modelflux-memory？

| 痛点 | 仅靠本地 Markdown 规则 | 普通向量 RAG 记忆 | `modelflux-memory` v2.0.0（双模） |
| --- | --- | --- | --- |
| **自带大模型复用** | 靠手动复制 | 常需额外配 LLM 抽取 Key | **`local-bge` 直接复用 Agent 自带大模型（如 WorkBuddy DeepSeek），只调 `bge`** |
| **跨工具共享** | 每个客户端各维护一份，容易脱节 | 需自建服务与数据库 | **五端共用同一本地双时态 SQLite 或云端 `/mcp/memory`，开工即召回** |
| **新旧事实冲突** | 靠人工改删旧条目 | 新旧记录一并召回 | **双时态自动淘汰旧边（`invalid_at`），保留历史 `as_of` 回溯** |
| **安装与依赖** | 手工维护 | 重型依赖/本地权重动辄数 GB | **纯 Python 3.8+ 标准库，零第三方依赖，一键 `--setup`** |
| **凭据与噪声防线** | 易误贴日志 | 易灌入报错污染检索 | **写入前 15 模式本地密钥扫描 + 2,000 字硬上限 + 同域 Key 校验** |
| **数据可移植性** | 分散在多处 | 格式常与向量库绑定 | **随时一键导出 Markdown / JSON 备份，不锁厂商** |

---

## 🔀 双模架构怎么选？（`local-bge` vs `cloud`）

| 对比项 | `--mode local-bge`（推荐） | `--mode cloud` |
| --- | --- | --- |
| **代表用户** | WorkBuddy（自带 DeepSeek）、Claude Code、Codex、Antigravity | 需要多台电脑同步、网页脑图管理或无自带模型工具 |
| **抽取三元组** | Agent 自带大模型调 `add_triplet`（0 次云端 LLM 调用） | 优先 Agent 自抽 `add_triplet`（¥0.02/次），也支持服务端 `add_memory`（¥0.08/次） |
| **Model Flux 调什么** | 仅 **`bge-m3`**（`/v1/embeddings`）+ **`bge-reranker-v2-m3`**（`/v1/rerank`） | 全托管 `/mcp/memory`（Streamable HTTP） |
| **存储与传输** | 本机 `~/.modelflux-memory/memory.db`（WAL，stdio MCP） | 云端账号隔离空间 + `/memory` 网页关系脑图 |
| **需要配几个模型？** | **0 个**（默认 `bge-m3` + `bge-reranker-v2-m3` 已预设好，只要一把 Key） | **0 个**（全托管，只要一把 Key） |
| **是否改动原模型** | **绝不改动** | **绝不改动** |
| **无 LLM 命令行兜底** | 支持 `local_memory_engine.py add-memory --use-llm-fallback` | 直接调云端 `add_memory` |

---

## ⚡ 30 秒上手

### 方式 A（0 门槛推荐）：不会命令行？直接发一句话让 AI 帮你配

如果你不想自己敲终端命令，直接把下面这句话发给 **WorkBuddy、Claude Code、Codex、Antigravity 或 DSH**：

> 请帮我安装并接入开源双模记忆 Skill `modelflux-memory`（`https://github.com/pangxin12345/modelflux-memory`）。不要修改我原有的大模型配置！我工具本身有大模型，请优先帮我装 `--mode local-bge` 模式（只调 Model Flux 的 `bge-m3` 和 `bge-reranker-v2-m3`；如果我想多台电脑云同步再提醒我换 `--mode cloud`）。先用 `--status` 看看我装了哪些客户端；缺 Key 就提示我去 `https://modelflux.cn/keys` 领一把（默认权限即可），装完跑 `--check` 验证并告诉我需要重启哪个客户端。

### 方式 B：命令行一键安装

#### 1. 领取 API Key

前往 [https://modelflux.cn/keys](https://modelflux.cn/keys) 注册并创建 API Key（默认权限即可，**无需手动挑模型或填一堆接口地址**）。

> 💡 **老用户免配**：如果你本机已经用 `modelflux.cn` 配置了 Codex 或 Claude Code，脚本会自动成对复用现有 Key（**绝不会把官方 OpenAI / Anthropic Key 发往其他地址**）。

#### 2. 克隆安装（或从 Skill 中心下载）

```bash
git clone https://github.com/pangxin12345/modelflux-memory.git ~/.codex/skills/modelflux-memory
# Windows PowerShell 将 ~ 改为 $HOME，python3 改为 python 或 py -3
```

#### 3. 一条命令接入五端（选一种模式即可）

```bash
cd ~/.codex/skills/modelflux-memory

# 推荐模式一：local-bge（WorkBuddy 自带 DeepSeek / Claude Code / Codex / Antigravity）
# Agent 自抽三元组，Model Flux 只负责 bge-m3 向量 + bge-reranker-v2-m3 重排
python3 scripts/setup_memory_mcp.py --setup --mode local-bge --api-key "sk-YOUR_API_KEY"

# 模式二：cloud（多设备云同步 + /memory 网页关系脑图 + Auto Core Memory）
python3 scripts/setup_memory_mcp.py --setup --mode cloud --api-key "sk-YOUR_API_KEY"

# 查看双模上手指南 / 本机状态 / 连通性自检
python3 scripts/setup_memory_mcp.py --guide
python3 scripts/setup_memory_mcp.py --status
python3 scripts/setup_memory_mcp.py --check
```

也可以直接通过 CLI 管理本地 `local-bge` 双时态记忆库（无 LLM 工具兜底）：

```bash
python3 scripts/local_memory_engine.py status
python3 scripts/local_memory_engine.py add-triplet \
  --subject project-api --relation USES_DATABASE --object "PostgreSQL 17" \
  --fact "project-api production DB upgraded to PostgreSQL 17."
python3 scripts/local_memory_engine.py search "project-api database"
python3 scripts/local_memory_engine.py export --format markdown
```

---

## 💰 计费说明与安全护栏

无月租、无容量套餐；采用透明按次 / 按调用计费，实时开放状态与单价以 [modelflux.cn/ai-memory](https://modelflux.cn/ai-memory) 和 [modelflux.cn/pricing](https://modelflux.cn/pricing) 为准。

| 模式 / 项目 | 参考计费与硬护栏 | 说明 |
| --- | --- | --- |
| **`local-bge` · 写入（`add_triplet`）** | **`bge-m3` ¥0.002 / 次**（≤2K Token） | **实时扣余额**；超长批量 ¥2/百万 Token；0 次云端 LLM 费用 |
| **`local-bge` · 检索（`search_memory_facts`）** | **`bge-m3` ¥0.002 + `rerank` ¥0.003**（≤4K Token） | 默认候选池收紧至 `max(limit*2, 10)`；`use_rerank=false` 省 ¥0.003 |
| **`cloud` · 限时免费期** | **¥0**（当前 `billing_enabled=false`） | 仅云端模式享受限时免费，不受影响的 `local-bge` 按余额实扣 |
| **`cloud` · 正式按次：握手 / 清理** | **¥0** | 基础连通检查与误记清理始终免费 |
| **`cloud` · 正式按次：查询与列表** | **¥0.002 / 次** | 按语义关键词检索有效事实与节点 |
| **`cloud` · 正式按次：`add_triplet`** | **¥0.02 / 次** | **推荐**：比服务端 LLM 抽取省 75% |
| **`cloud` · 正式按次：`add_memory`** | **¥0.08 / 次** | 异步抽取实体与边并自动冲突消解 |
| **单次写入硬上限** | **2,000 字 / 次** | 超限直接拒写（不扣费） |
| **活跃记忆上限** | **5,000 条** | 达上限后清理过期条目即可继续 |

> 提示：执行 `local-bge --check` 会向 `bge-m3` 与 `bge-reranker-v2-m3` 各发 1 次最小探针请求并按标准价计费；写入前自动执行 `scripts/secret_scan.py`（15 模式拦密钥）。

---

## 🛠️ 常用参数 / CLI Options

| 参数 | 说明 |
| --- | --- |
| `--mode {local-bge,cloud}` | 选择运行模式：`local-bge`（本地 SQLite + BGE）或 `cloud`（托管 `/mcp/memory`） |
| `--api-key KEY` | 本次使用的 Model Flux API Key（写入 `~/.modelflux-memory.json`，权限 `0600`） |
| `--api-base-url URL` | `local-bge` 接口基址（默认 `https://modelflux.cn/v1`） |
| `--embed-model NAME` | `local-bge` 向量模型（默认 `bge-m3`） |
| `--rerank-model NAME` | `local-bge` 重排模型（默认 `bge-reranker-v2-m3`） |
| `--llm-model NAME` | 可选无 LLM 兜底模型（默认 `deepseek-flash-nothink`，仅显式启用时调用） |
| `--db-path PATH` | `local-bge` SQLite 路径（默认 `~/.modelflux-memory/memory.db`） |
| `--setup` | 一键保存 Key、自动识别已装客户端、写入分层规则并执行 `--check` |
| `--install TARGET` | 单独配置 `claude-code` / `codex` / `antigravity` / `workbuddy` / `dsh` / `all` |
| `--uninstall TARGET` | 安全移除 `modelflux-memory` 及自动注入的规则标记块（自动 `.bak` 备份） |
| `--no-rules` | 配合 `--install` / `--setup` 跳过写入全局分层规则块 |
| `--dry-run` | 仅预览操作，不修改任何文件 |
| `--guide` | 打印双模零基础上手说明 |
| `--status` | 查看当前模式、五端传输类型、已有模型状态与脱敏 Key 来源 |
| `--check` | 校验 `local-bge`（SQLite 可写 + `bge-m3` + `bge-reranker-v2-m3`）或 `cloud` 连通性 |

---

## ❓ 常见问题

**Q：WorkBuddy 自带 DeepSeek，需要再配一遍 Model Flux 的大模型吗？**  
A：不需要。用 `--mode local-bge` 即可：WorkBuddy 继续用自带 DeepSeek 对话和提炼三元组，Model Flux 只补上 `bge-m3` 向量化与 `bge-reranker-v2-m3` 重排。你原有配置原封不动，也不用自己配一堆模型。

**Q：安装后会改掉我原有的大模型配置吗？**  
A：绝不会。无论是 `local-bge` 还是 `cloud`，脚本只新增/更新 `modelflux-memory` 的 MCP 条目与带标记的 5 条分层规则，且修改前自动生成 `.bak` 备份。

**Q：会不小心把我的官方 OpenAI / Anthropic Key 发到第三方吗？**  
A：不会。脚本自动复用已有配置时，强制校验证书对应地址主机名与目标主机名完全一致，官方地址的 Key 绝不会被发往 `modelflux.cn`。

**Q：本地 `local-bge` 怎么迁移或导出数据？**  
A：数据全在你自己的 `~/.modelflux-memory/memory.db` 中，随时可运行 `python3 scripts/local_memory_engine.py export --format markdown`（或 `json`）一键导出。`cloud` 模式则在 [记忆工作台](https://modelflux.cn/memory) 一键导出。

**Q：配置后客户端没加载工具怎么办？**  
A：Antigravity 需在 `MCP Servers` 面板刷新或重开会话；WorkBuddy 需重启并在设置中启用/信任 `modelflux-memory`；DSH 需重启加载。也可随时运行 `--status` 与 `--check` 排查。

---

## 🌐 English Summary

**modelflux-memory v2.0.1** is an open-source (MIT), zero-dependency Python 3.8+ dual-mode Agent Memory Skill by [Model Flux](https://modelflux.cn/ai-memory) for **WorkBuddy, Claude Code, Codex, Antigravity, and DSH**. It never overrides your existing LLM configuration: in **`local-bge` mode** (recommended for agents with built-in LLMs like WorkBuddy DeepSeek), agents extract structured `(subject, relation, object, fact)` triplets locally and call `add_triplet` into a shared bi-temporal SQLite DB (`~/.modelflux-memory/memory.db`) via stdio MCP (`scripts/local_memory_mcp.py`), while Model Flux provides **only `bge-m3` (¥0.002/call ≤2K tokens) and `bge-reranker-v2-m3` (¥0.003/call ≤4K tokens; ¥2/1M beyond)** billed live from balance using a single API key ([modelflux.cn/keys](https://modelflux.cn/keys)). In **`cloud` mode**, all five clients connect to `https://modelflux.cn/mcp/memory` (currently limited-time free trial; standard per-call pricing ¥0.002 search / ¥0.02 `add_triplet` / ¥0.08 `add_memory`).

---

## 🔗 相关链接 / Links

- 领取 API Key：[https://modelflux.cn/keys](https://modelflux.cn/keys)
- 产品主页：[https://modelflux.cn/ai-memory](https://modelflux.cn/ai-memory)
- 向量与重排文档（`bge-m3` / `bge-reranker-v2-m3`）：[https://modelflux.cn/docs/embeddings-rerank/](https://modelflux.cn/docs/embeddings-rerank/)
- 记忆工作台（云端脑图 / 遗忘 / 导出）：[https://modelflux.cn/memory](https://modelflux.cn/memory)
- 价格与计费：[https://modelflux.cn/pricing](https://modelflux.cn/pricing)
- 完整接入文档：[https://modelflux.cn/docs/](https://modelflux.cn/docs/)

## 🧪 本地运行单元测试

```bash
python3 -m unittest discover -s tests -v
```

## 📄 开源协议

本项目基于 [MIT License](./LICENSE) 完全开源，欢迎 Star、Fork 与 PR！
