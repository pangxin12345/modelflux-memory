# modelflux-memory

Model Flux 官方跨 Agent 云端 AI 记忆助手 Skill。零第三方依赖（仅需 Python 3 标准库），支持将 **Claude Code**、**Codex**、**Antigravity**、**WorkBuddy** 和 **DSH** 一键接入 `https://modelflux.cn/mcp/memory`，并提供自动记忆召回与沉淀行为规范。

Model Flux Official Skill for cross-agent cloud AI Memory. Zero third-party dependencies (Python 3 stdlib only). One-click MCP setup for **Claude Code**, **Codex**, **Antigravity**, **WorkBuddy**, and **DSH**, paired with clear recall/save workflow guidance.

## 功能亮点 / Highlights

- **零密钥干净包**：安装包不含任何 API Key 或隐私配置；密钥仅保存到本机 `~/.modelflux-memory.json`（权限 `0600`）。
- **智能复用同域名配置**：当 Codex、Claude Code 或已有 MCP 已配置 `modelflux.cn` 时自动成对复用；绝不会把官方 OpenAI / Anthropic Key 发往其他地址。
- **一键傻瓜式 `--setup`**：一条命令完成保存 Key、自动识别已安装客户端、注入全局分层规则块并完成云端自检。
- **自动分层全局规则**：自动在 `~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md`、`~/.gemini/GEMINI.md` 写入带标记的 5 条分层指令（`--no-rules` 可跳过，`--uninstall` 自动清干净）。
- **五端一键配置**：支持 Claude Code、Codex、Antigravity、WorkBuddy、DSH，支持 `--dry-run` 预览与 `--uninstall` 安全移除，修改前自动生成 `.bak` 备份。
- **连通性自检**：`--check` 可同时检查云端服务可用状态、鉴权结果及可用 MCP 工具清单。
- **MCP + Skill 协同**：MCP 负责读写管道，Skill 引导 Agent 先查记忆、只存高价值结论、并在任务收尾与方案变更时把关沉淀。

## 快速使用 / Quick Start

```bash
# 0. 一键傻瓜式接入（推荐）：保存 Key + 识别已装客户端 + 写入分层规则 + 云端自检
python3 scripts/setup_memory_mcp.py --setup --api-key "sk-YOUR_API_KEY"

# 1. 保存本机配置（可选；若 Codex / Claude Code 已接入 modelflux.cn 可跳过）
python3 scripts/setup_memory_mcp.py --save-config \
  --endpoint "https://modelflux.cn/mcp/memory" \
  --api-key "sk-YOUR_API_KEY"

# 2. 按需单独接入指定客户端（可先加 --dry-run 预览；加 --no-rules 可跳过规则写入）
python3 scripts/setup_memory_mcp.py --install claude-code
python3 scripts/setup_memory_mcp.py --install codex
python3 scripts/setup_memory_mcp.py --install antigravity
python3 scripts/setup_memory_mcp.py --install workbuddy
python3 scripts/setup_memory_mcp.py --install dsh
# 或一次性接入全部五端
python3 scripts/setup_memory_mcp.py --install all --dry-run

# 3. 查看本机五端配置状态、规则注入状态与云端连通性
python3 scripts/setup_memory_mcp.py --status
python3 scripts/setup_memory_mcp.py --check
```

Windows PowerShell 下请将 `python3` 替换为 `python`（或 `py -3`）。

## 常用参数 / CLI Options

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
- `3`：缺少 API Key，或 Key 被拒绝（`401` / `403`）。
- `5`：端点可达，但服务端尚未启用云端 AI 记忆。

## 相关链接 / Links

- 产品主页：[https://modelflux.cn/ai-memory](https://modelflux.cn/ai-memory)
- 记忆工作台：[https://modelflux.cn/memory](https://modelflux.cn/memory)
- 接入文档：[https://modelflux.cn/docs/memory/](https://modelflux.cn/docs/memory/)
- 官方 Skill 中心：[https://modelflux.cn/skills](https://modelflux.cn/skills)
- GitHub 开源仓库：[https://github.com/pangxin12345/modelflux-memory](https://github.com/pangxin12345/modelflux-memory)

## License

MIT
