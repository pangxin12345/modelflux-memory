<div align="center">

# 🧠 modelflux-memory

**跨 Agent 云端 AI 记忆 · 零依赖一键 MCP 接入 Skill**  
*Cross-agent bi-temporal cloud AI Memory Skill for Claude Code, Codex, Antigravity, WorkBuddy & DSH*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(stdlib%20only)-brightgreen)](#为什么选择-modelflux-memory)
[![5 Agents](https://img.shields.io/badge/Agents-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity%20%7C%20WorkBuddy%20%7C%20DSH-7c3aed)](./SKILL.md)
[![AI Memory](https://img.shields.io/badge/AI%20Memory-modelflux.cn-0ea5e9)](https://modelflux.cn/ai-memory)
[![GitHub stars](https://img.shields.io/github/stars/pangxin12345/modelflux-memory?style=social)](https://github.com/pangxin12345/modelflux-memory)

[架构演示](#-跨-agent-分层架构演示) · [快速领 Key 与安装](#-30-秒上手) · [计费与护栏](#-计费说明与安全护栏) · [常用参数](#-常用参数--cli-options) · [常见问题](#-常见问题) · [记忆工作台](https://modelflux.cn/memory) · [接入文档](https://modelflux.cn/docs/memory/)

</div>

> **modelflux-memory 是什么？**  
> `modelflux-memory` 是由 [Model Flux](https://modelflux.cn/ai-memory) 开源（MIT 协议）的零依赖跨 Agent 云端 AI 记忆 Skill，支持 **Claude Code、Codex、Antigravity、WorkBuddy 和 DSH** 一键接入统一的 Streamable HTTP MCP 记忆服务（`https://modelflux.cn/mcp/memory`）。它仅依赖 Python 3 标准库，自动完成配置、写入分层规则并附带本地密钥防泄露扫描。当前默认开放**限时免费体验**，前往 [modelflux.cn/keys](https://modelflux.cn/keys) 领取 API Key 即可开始使用，可视化关系脑图与导出备份见 [记忆工作台](https://modelflux.cn/memory)，更多说明见 [产品主页](https://modelflux.cn/ai-memory) 与 [接入文档](https://modelflux.cn/docs/memory/)。

---

## ✨ 跨 Agent 分层架构演示

> 硬规矩留在本地规则文件（`AGENTS.md` / `CLAUDE.md` / `GEMINI.md`），跨端架构决策与踩坑结论异步沉淀到云端双时态知识图谱——换工具、开新会话不再“失忆”。

<p align="center">
  <img src="./assets/architecture-showcase.jpg" alt="Cross-agent shared memory layered architecture with MCP and bi-temporal knowledge graph" width="100%" />
</p>

<p align="center">
  <sub>从左到右：多端 Agent（Claude Code / Codex / IDE）→ MCP 记忆总线（Streamable HTTP + 密钥扫描）→ 本地硬规则（红线不入云）与云端双时态图谱（有效边 / 历史失效边）</sub>
</p>

---

## 🚀 为什么选择 modelflux-memory？

| 痛点 | 仅靠本地 Markdown 规则 | 普通向量 RAG 记忆 | `modelflux-memory`（双时态图谱 MCP） |
| --- | --- | --- | --- |
| **跨工具共享** | 每个客户端各维护一份，容易脱节 | 需自行搭建与维护检索服务 | **五端共用同一 Streamable HTTP 端点，开工即召回** |
| **新旧事实冲突** | 靠人工手动改删旧条目 | 相似度高的新旧记录一起召回 | **自动识别冲突并淘汰旧边，保留历史审计时间线** |
| **安装与依赖** | 手工复制粘贴 | 常需数据库、SDK 与重型依赖 | **纯 Python 3 标准库，零第三方依赖，一键 `--setup`** |
| **凭据与噪声防线** | 易误贴日志或配置重复 | 易灌入大段原始报错污染库 | **同域 Key 成对校验 + 15 模式本地密钥扫描 + 2,000 字写入上限** |
| **数据可移植性** | 分散在多台机器 | 格式常与向量库绑定 | **随时一键导出 Markdown / JSON 备份，不锁厂商** |

### 核心亮点

- 🪶 **零密钥干净包、零第三方依赖**：安装包不含任何 API Key；密钥仅保存在本机 `~/.modelflux-memory.json`（POSIX `0600`）。
- 🧠 **一键傻瓜式 `--setup`**：一条命令自动保存 Key、识别已装客户端、注入带标记块的 5 条分层规则并执行云端自检。
- 🔐 **智能复用同域名配置**：当 Codex、Claude Code 或已有 MCP 已接入 `modelflux.cn` 时自动成对复用；**绝不会把你的官方 OpenAI / Anthropic Key 发往其他地址**。
- 🛡️ **写入前本地密钥扫描**：附带 `scripts/secret_scan.py`（15 种模式：API Key、Bearer、JWT、PEM 私钥、DSN 等），配合服务端 2,000 字硬上限，防止秘密与原始日志入库。
- ♻️ **安全可逆配置**：支持 `--dry-run` 预览与 `--uninstall` 仅移除 `modelflux-memory` 及其标记规则块，修改已有配置前自动生成 `.bak` 备份。
- 🌐 **可视化管理工作台**：随时打开 [modelflux.cn/memory](https://modelflux.cn/memory) 查看交互式关系脑图、切换查看已淘汰历史、逐条「遗忘」或一键导出 **Markdown / JSON**。

---

## ⚡ 30 秒上手

### 1. 领取 API Key（限时免费体验）

前往 [https://modelflux.cn/keys](https://modelflux.cn/keys) 注册并创建 API Key（无月租、无容量套餐；实时开放状态以 [modelflux.cn/ai-memory](https://modelflux.cn/ai-memory) 为准）。

> 💡 **老用户免配**：如果你本机已经用 `modelflux.cn` 配置了 Codex 或 Claude Code，脚本会自动成对复用现有 Key，**可省略 `--api-key` 直接运行**。

### 2. 克隆安装（或从 Skill 中心下载）

```bash
# 方式一：直接克隆（推荐，也可放进任意 Agent 的 skills 目录）
git clone https://github.com/pangxin12345/modelflux-memory.git ~/.codex/skills/modelflux-memory

# 方式二：前往官方 Skill 中心获取打包版本
# https://modelflux.cn/skills
```

### 3. 一条命令一键接入五端

```bash
cd ~/.codex/skills/modelflux-memory

# 最省心：保存 Key + 自动识别已安装客户端 + 写入分层规则 + 云端自检
python3 scripts/setup_memory_mcp.py --setup --api-key "sk-YOUR_API_KEY"

# 若本机已有 modelflux.cn 同域名配置，直接跑：
python3 scripts/setup_memory_mcp.py --setup
```

Windows PowerShell 下请将 `python3` 替换为 `python`（或 `py -3`）。也可以按需单独安装或预览：

```bash
# 单独配置指定客户端（先加 --dry-run 可预览脱敏操作；加 --no-rules 可跳过规则写入）
python3 scripts/setup_memory_mcp.py --install claude-code
python3 scripts/setup_memory_mcp.py --install codex
python3 scripts/setup_memory_mcp.py --install antigravity
python3 scripts/setup_memory_mcp.py --install workbuddy
python3 scripts/setup_memory_mcp.py --install dsh

# 查看五端配置状态与云端连通性
python3 scripts/setup_memory_mcp.py --status
python3 scripts/setup_memory_mcp.py --check
```

接入并重启/刷新客户端后，直接像平时一样对话即可：
- “查一下之前记住的这个项目的数据库和部署约定”
- “记住这个结论：本项目对外接口统一使用 Bearer 鉴权，错误码遵循 RFC 7807”

---

## 💰 计费说明与安全护栏

无月租、无容量套餐；当前默认开放**限时免费体验**（实时开关与单价以 [https://modelflux.cn/ai-memory](https://modelflux.cn/ai-memory) 为准）。正式参考单价与硬护栏如下：

| 项目 | 标准参考单价 / 护栏 | 说明 |
| --- | --- | --- |
| 握手 / 状态 / 删除清理 | **¥0** | 基础连通检查与误记清理不收费 |
| 查询与列表（`search_*` / `list_*`） | **¥0.002 / 次** | 按语义关键词检索有效事实与节点 |
| 写入沉淀（`add_memory` / `summarize_saga`） | **¥0.08 / 次** | 异步抽取实体与边并自动冲突消解 |
| 三元组写入（`add_triplet`） | **¥0.02 / 次** | 显式写入确定性 `(主体, 关系, 客体)` |
| 单次写入长度上限 | **2,000 字 / 次** | 超限返回 HTTP `400` / `-32602` 并拒绝入库（**不扣费**） |
| 单账号活跃记忆上限 | **5,000 条** | 达上限返回 HTTP `429`，前往 [工作台](https://modelflux.cn/memory) 清理过期记忆即可继续 |

> 写入前建议先用 `python3 scripts/secret_scan.py "$CONTENT"` 扫描待写入文本；退出码 `0` 表示干净可写，`1` 表示命中敏感模式需先脱敏。

---

## 🛠️ 常用参数 / CLI Options

| 参数 | 说明 |
| --- | --- |
| `--endpoint URL` | 目标 MCP 地址（默认 `https://modelflux.cn/mcp/memory`） |
| `--base-url URL` | 可选基础地址，自动规范化为 `<origin>/mcp/memory` |
| `--api-key KEY` | 本次使用的 Model Flux API Key |
| `--save-config` | 安全写入 `~/.modelflux-memory.json`（POSIX `0600`） |
| `--setup` | 一键保存 Key、自动识别客户端、注入分层规则并执行 `--check` |
| `--no-rules` | 配合 `--install` / `--setup` 跳过写入自动分层全局规则块 |
| `--install TARGET` | 配置 `claude-code` / `codex` / `antigravity` / `workbuddy` / `dsh` / `all` |
| `--uninstall TARGET` | 移除 `modelflux-memory` 及自动注入的规则标记块，不影响其他配置 |
| `--dsh-profile NAME` | DSH 配置档名（默认 `desktop`，写入 `~/.dsh/profiles/<NAME>/cordis.patch.yml`） |
| `--fallback-json` | 当 `claude` CLI 不可用时，写入 `~/.claude.json` |
| `--fallback-toml` | 当 `codex` CLI 不可用时，写入 `~/.codex/config.toml` |
| `--dry-run` | 仅预览操作，不修改任何文件或执行外部命令 |
| `--status` | 检查本机五端配置状态及密钥来源（脱敏显示） |
| `--check` | 检查云端记忆服务状态、鉴权与工具列表 |

### `--check` 退出码

- `0`：云端服务已启用且鉴权成功，可正常读写记忆。
- `2`：网络不可达或地址无法访问。
- `3`：缺少 API Key，或 Key 被拒绝（`401` / `403`）；前往 [https://modelflux.cn/keys](https://modelflux.cn/keys) 新建或更换 Key 后重跑。
- `5`：端点可达，但服务端尚未启用云端 AI 记忆。

---

## ❓ 常见问题

**Q：会不小心把我的官方 OpenAI / Anthropic Key 发到第三方吗？**  
A：不会。脚本自动复用已有配置时，强制校验证书对应地址主机名与目标 MCP 端点主机名**完全一致**，官方地址的 Key 绝不会被发往 `modelflux.cn`。

**Q：如何防止 AI 把密码、Token 或大段报错日志写进云端？**  
A：两道闸门同时生效——本地层面有 5 条分层规则与 `scripts/secret_scan.py`（15 种凭据模式扫描），服务端层面强制限制单次写入不超过 `2,000` 字（超限直接拒写不扣费）。涉密内网项目请勿写入敏感源代码或凭据。

**Q：后续想迁走数据怎么办？**  
A：登录 [记忆工作台](https://modelflux.cn/memory) 可一键导出完整 **Markdown / JSON** 备份，也支持逐条「遗忘」误记内容或一键清理已淘汰历史，不锁厂商。

**Q：配置后客户端没加载工具怎么办？**  
A：Antigravity 写入 `~/.gemini/config/mcp_config.json` 后需在 `MCP Servers` 面板刷新或重开会话；WorkBuddy 需重启并在设置中信任 `modelflux-memory`；DSH 需重启加载。也可随时运行 `--status` 与 `--check` 排查。

---

## 🌐 English Summary

**modelflux-memory** is an open-source (MIT), zero-dependency Python 3.8+ Agent Skill by [Model Flux](https://modelflux.cn/ai-memory) that connects **Claude Code, Codex, Antigravity, WorkBuddy, and DSH** to a unified Streamable HTTP MCP bi-temporal cloud memory endpoint (`https://modelflux.cn/mcp/memory`). It supports one-command `--setup`, same-origin key reuse (never forwarding official OpenAI/Anthropic keys elsewhere), a 15-pattern local secret scanner (`scripts/secret_scan.py`), a 2,000-character server-side write guardrail (HTTP 400 / `-32602`, no charge), and one-click Markdown/JSON export via the [Memory Workbench](https://modelflux.cn/memory). Currently open for limited-time free trial — get an API key at [modelflux.cn/keys](https://modelflux.cn/keys), or read the [Docs](https://modelflux.cn/docs/memory/) and [Skill Center](https://modelflux.cn/skills).

---

## 🔗 相关链接 / Links

- 领取 API Key：[https://modelflux.cn/keys](https://modelflux.cn/keys)
- 产品主页：[https://modelflux.cn/ai-memory](https://modelflux.cn/ai-memory)
- 记忆工作台（关系脑图 / 遗忘 / 导出）：[https://modelflux.cn/memory](https://modelflux.cn/memory)
- 接入文档：[https://modelflux.cn/docs/memory/](https://modelflux.cn/docs/memory/)
- 官方 Skill 中心：[https://modelflux.cn/skills](https://modelflux.cn/skills)
- GitHub 开源仓库：[https://github.com/pangxin12345/modelflux-memory](https://github.com/pangxin12345/modelflux-memory)

## 🧪 本地运行单元测试

```bash
python3 -m unittest discover -s tests -v
```

## 📄 开源协议

本项目基于 [MIT License](./LICENSE) 完全开源，欢迎 Star、Fork 与 PR！
