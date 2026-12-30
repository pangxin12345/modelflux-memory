---
name: modelflux-memory
description: 一键将 Claude Code、Codex、Antigravity、WorkBuddy、DSH 接入 Model Flux 跨 Agent 云端 AI 记忆 MCP 服务（https://modelflux.cn/mcp/memory），并在日常协作中自动执行“先查记忆、只存高价值结论、变更时实时更新、严禁写入密钥与原始日志”的最佳实践。当用户提到“配置 AI 记忆”“接入 modelflux-memory”“跨 Agent 共享记忆”“记住这个约定”“查一下之前记住的结论”“同步记忆到云端”或排查记忆 MCP 连通性时使用。
metadata:
  author: "Model Flux"
  homepage: "https://modelflux.cn/ai-memory"
  repository: "https://github.com/pangxin12345/modelflux-memory"
  license: "MIT"
  version: "1.2.3"
---

# Model Flux AI 记忆助手（modelflux-memory）

将你的所有编程与调研 Agent 连接到统一的 Model Flux 云端专属记忆（`https://modelflux.cn/mcp/memory`，Streamable HTTP MCP）。**MCP 负责提供安全的读写通道，本 Skill 负责一键安装配置与记忆读写行为规范。** 本 Skill 仅依赖 Python 3 标准库，不含任何密钥或第三方包。

把 `SCRIPT` 设为本 Skill 目录下 `scripts/setup_memory_mcp.py` 的绝对路径（macOS/Linux 默认 `~/.codex/skills/modelflux-memory/scripts/setup_memory_mcp.py`，Windows 把 `python3` 换为 `python` 或 `py -3`）。

---

## 1. 首次接入与健康检查

密钥读取优先级：`--api-key` > `MODELFLUX_API_KEY` 环境变量 > `~/.modelflux-memory.json` > 本机同域名现有配置（`~/.codex/`、`~/.claude/settings.json` 或已有 `modelflux-memory` MCP 配置）。

- **成对校验与防泄露**：自动复用已有配置时，仅当其 `base_url` / MCP 主机与目标端点主机完全一致（例如均为 `modelflux.cn`）才复用；官方 `api.openai.com` / `api.anthropic.com` 的 Key 绝不会被发往其他地址。
- **不在回复中回显明文 Key**：保存与检查时仅显示脱敏后的前后缀。
- **自动分层全局规则注入**：`--setup` / `--install` 默认在 Claude Code（`~/.claude/CLAUDE.md`）、Codex（`~/.codex/AGENTS.md`）、Antigravity（`~/.gemini/GEMINI.md`）写入由 `<!-- >>> modelflux-memory >>> -->` 标记包裹的 5 条极简分层指令（幂等可卸载，可用 `--no-rules` 跳过）。

```bash
# 0. 最省心一键接入（自动保存 Key、识别已装客户端、写入分层规则并自检）
python3 "$SCRIPT" --setup --api-key "sk-YOUR_API_KEY"
# 若本机已有 modelflux.cn 同域名配置，可省略 --api-key：
python3 "$SCRIPT" --setup

# 1. 检查本机五端配置状态与云端连通性
python3 "$SCRIPT" --status
python3 "$SCRIPT" --check

# 2. 单独保存专用 API Key 到本机 ~/.modelflux-memory.json（权限 0600）
python3 "$SCRIPT" --save-config \
  --endpoint "https://modelflux.cn/mcp/memory" \
  --api-key "sk-YOUR_API_KEY"

# 3. 按需单独配置客户端（先加 --dry-run 可预览脱敏操作；加 --no-rules 可跳过规则写入）
python3 "$SCRIPT" --install claude-code
python3 "$SCRIPT" --install codex
python3 "$SCRIPT" --install antigravity
python3 "$SCRIPT" --install workbuddy
python3 "$SCRIPT" --install dsh          # 默认写入 ~/.dsh/profiles/desktop/cordis.patch.yml，可用 --dsh-profile 指定
# 或一次性接入全部五端：
python3 "$SCRIPT" --install all --dry-run
```

- **客户端生效提示**：
  - **Antigravity**：写入 `~/.gemini/config/mcp_config.json`（权限 `0600`）后，在 Antigravity 的 `MCP Servers` 面板刷新或重开会话即可加载。
  - **WorkBuddy**：写入 `~/.workbuddy/mcp.json`（权限 `0600`）后，重启 WorkBuddy 并在 MCP 设置中启用/信任 `modelflux-memory`。
  - **DSH（DeepSeek Harness）**：写入 `~/.dsh/profiles/<profile>/cordis.patch.yml`（默认 `desktop`，权限 `0600`）后，重启 DSH 即可加载。

- **退出码说明（`--check`）**：
  - `0`：云端 AI 记忆已启用且鉴权通过，工具列表正常。
  - `2`：网络不可达或请求超时。
  - `3`：缺少 API Key，或 Key 无效/已禁用（`401` / `403`）。提示用户前往 `https://modelflux.cn/keys` 新建或更换 Key 后重跑 `--save-config`。
  - `5`：端点可达，但服务端尚未启用云端 AI 记忆（提示用户等待站点开启或联系客服）。
- **安全移除**：使用 `python3 "$SCRIPT" --uninstall <claude-code|codex|antigravity|workbuddy|dsh|all>` 仅移除 `modelflux-memory` 及自动注入的分层规则标记块，不影响其他 MCP 服务或个人规则；修改已有文件前会自动生成 `.bak` 备份。

---

## 2. 自动分层原则（与本地规则/本地记忆配合）

1. **硬规矩留本地**：已在 `AGENTS.md`、`CLAUDE.md`、`GEMINI.md` 或全局规则文件写明的纪律与安全红线，不要重复写入云端。
2. **跨端经验上云端**：仅将换工具或下个月仍会用到的长期结论通过 `add_memory` 异步沉淀；一次性调试、日志和猜测留在本地会话。
3. **冲突优先级**：安全与流程红线以本地规则为准；业务偏好、技术选型与结论以云端记忆最新条目为准。

## 3. 什么时候先查记忆（Recall First）

在以下场景动手之前，优先调用 `search_memory_facts` 或 `search_nodes` 检索用户已有的长期上下文，避免重复提问或违背既有约定：

1. **开始编码或架构设计前**：查询当前项目的技术栈、目录规范、接口约定与部署约束。
2. **排查问题或续接调研前**：查询之前已确认的根因、避坑经验与历史选型结论。
3. **跨工具/跨会话切换时**：用户提到“之前说过”“按我习惯来”“继续昨天的方案”时先检索再作答。

检索提示：使用简洁的语义关键词（如项目名 + 主题，例：`billing api auth convention`），避免把整段代码或日志直接塞进查询。

---

## 4. 什么时候写入记忆（只存高价值信息）

仅在确认得到**可复用、长期有效**的结论后调用 `add_memory` 沉淀：

- **应该保存**：
  - 稳定的项目架构决策、技术栈与仓库规范（例：“本项目后端统一使用 Go，所有对外接口需校验账号鉴权”）。
  - 用户的长期工作流偏好（语言风格、代码风格、测试验收习惯）。
  - 已经验证定位的问题根因与可复用的避坑规则。
  - 明确的阶段性关键结论与待办边界。
- **任务收尾与阶段交付触发**：当用户要求收尾、提交交付、总结归档或调用收尾类 Skill 时，主动回顾本次是否产生上述长期结论或明确后续待办；确有新结论时用 1–3 句调用 `add_memory` 沉淀，无新结论则直接跳过，避免写入噪声。
- **严禁保存**：
  - 任何 API Key、密码、Cookie、私钥、访问令牌或内部认证材料。
  - 原始终端输出、大段构建/报错日志、临时堆栈追踪。
  - 一次性调试过程、未验证的猜测，或敏感个人隐私数据。

写入前必须执行**密钥扫描**（防凭据入库）：调用 `add_memory` 前，先用 Skill 目录下 `scripts/secret_scan.py` 扫描 `episode_body`（15 种模式：API Key、Bearer、密码键值、JWT、私钥块、DSN 等；已声明脱敏的上下文自动跳过）：

```bash
python3 "$(dirname "$SCRIPT")/secret_scan.py" "$episode_body"
# 退出码 0 = 干净可写；1 = 命中敏感模式，脱敏改写后再写
```

命中时改写为脱敏描述（如“凭据存于 Vault 项目 X”“Key 为 sk-YOUR…KEY 占位形式”），绝不上传原文。

写入时保持简洁、陈述清楚事实主体与适用范围（推荐 1–3 句自然语言）。

### 长度与用量护栏（免费期与收费期均生效）

- **单次写入字数上限**：`add_memory` 与 `add_triplet` 默认上限 **2,000 字 / 次**；超过上限时服务端会直接返回 HTTP `400`（MCP 错误码 `-32602`）并拒绝写入（**不扣费**）。遇到长内容请先精简为 1–3 句结论，或拆分为多条记忆分批写入。
- **单账号活跃记忆上限**：默认 **5,000 条**；达到上限时返回 HTTP `429`，前往 `https://modelflux.cn/memory` 清理过期或不再需要的记忆即可继续写入。
- **计费说明**：无月租、无容量套餐，当前默认开放**限时免费体验**（实时状态与单价以 `https://modelflux.cn/ai-memory` 为准）；标准参考价为握手/状态/删除清理 ¥0、查询与列表 ¥0.002/次、写入沉淀 ¥0.08/次、三元组写入 ¥0.02/次，全图聚类 `build_communities` 默认关闭。

---

## 5. 实时更新与冲突消解

当需求、技术栈、依赖版本或用户偏好发生变化时，**直接通过 `add_memory` 写入最新明确结论**（注明变更后的事实）。云端记忆服务会自动识别冲突并淘汰过时的旧结论，使日常检索始终返回当前有效信息。

如需可视化浏览与手动管理记忆，请指引用户访问：

- **我的记忆工作台**：`https://modelflux.cn/memory`
  - 查看交互式关系脑图（支持切换查看已自动淘汰的历史记录）。
  - 逐条「遗忘」误记内容，或一键清理过期已淘汰记忆。
  - 一键导出 **Markdown / JSON** 备份，随时带走、不锁厂商。
