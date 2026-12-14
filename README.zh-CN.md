<div align="center">
  <img src="./assets/logo.svg" width="96" alt="Gemini Leads Codex 标志">
  <h1>Gemini Leads Codex</h1>
  <p><strong>让 Gemini（Antigravity）负责统筹、拆解与验收，通过常驻 OpenAI Codex <code>app-server</code> 并行当工蜂写代码。</strong></p>
  <p>
    <img src="https://img.shields.io/badge/Lead-Gemini%20(Antigravity)-5145a5" alt="Lead: Gemini (Antigravity)">
    <img src="https://img.shields.io/badge/Workers-Codex%20app--server%20MCP-087e80" alt="Workers: Codex app-server MCP">
    <img src="https://img.shields.io/badge/Version-2.1.1-2563eb" alt="版本 2.1.1">
    <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-238636" alt="MIT 许可证"></a>
    <img src="https://img.shields.io/badge/OS-Windows%20%2F%20macOS%20%2F%20Linux-475569" alt="Windows / macOS / Linux">
  </p>
  <p><a href="./README.md">English</a> | <a href="./README.zh-CN.md">简体中文</a></p>
  <p>
    <a href="#安装">安装</a> ·
    <a href="#一键开关热切换">一键热切换</a> ·
    <a href="#使用示例">使用示例</a> ·
    <a href="#推荐搭配可选">推荐搭配</a> ·
    <a href="#参考与致谢">参考与致谢</a>
  </p>
</div>

## 为什么让 Gemini 当大脑、Codex 当工蜂？

传统单模型用法往往把架构思考、反复改代码和满屏报错日志全塞进同一个对话里，上下文很快被撑爆。**Gemini Leads Codex** 把两个模型的长处拆得清清楚楚：

- **Antigravity（Gemini）专职当 Tech Lead**：发挥超大上下文和全局理解优势，负责梳理架构、明确边界、把任务拆成互不重叠的子任务、在运行中随时纠偏、独立核验每一份代码 Diff 与统计数字，最后给你干净的结论。
- **内置常驻 `codex app-server` MCP 专职当并行工蜂**：v2.0 彻底告别了早期脆弱的 `codex exec` 命令行拼接，直接在插件内打包了一个**纯 Python 3 标准库（零第三方依赖）本地 MCP 服务**。Antigravity 像调用原生工具一样直接并发派工蜂、隔离 Git Worktree、按别名续聊、**中途 `steer` 插话纠偏**以及优雅中断。
- **极简零负担**：无需 `pip install`，不搞花哨角色人设，不绑死 `tmux`，也不需要用户手动在外部开后台守护进程——开关插件时 Antigravity 自动启停内置 MCP 服务。

## 工作流一览

<p align="center">
  <img src="./assets/architecture-zh.svg" alt="Gemini Leads Codex 编排工作流架构图" width="100%">
</p>

Gemini 绝不轻信工蜂口头汇报：

- **改代码任务**：实际检查每个托管 Worktree 里的 `git diff`、`git status` 和真实测试结果，验收合并后再调用 `codex_cleanup_worktree` 清理工作树。
- **数据分析任务**：对照原始数据复算样本量、分母、单位与公式，防止漏行、NaN 或指标方向写反。

## v2.1 核心特性

| 特性 | 解决什么问题 |
| :--- | :--- |
| **原生 `codex app-server` MCP（9 个工具）** | 零依赖 Python 3 标准库 MCP 服务（`server/codex_mcp_server.py`）直连常驻 `codex app-server` JSON-RPC 2.0，无需拼复杂 Shell 命令，免去 `codex exec` 反复冷启动。 |
| **缓存友好的 `resume` + 并行 `fork`** | 同项目串行推进优先 `codex_resume_worker`（支持切子目录 `cwd`）持续命中 Codex 持久前缀缓存；需要同项目并行多线时用 `codex_fork_worker`（`thread/fork`）从热线程分叉，并行子线直接继承父上下文与缓存，告别反复冷启动。 |
| **运行中插话纠偏 & 优雅中断** | 工蜂干到一半发现需求变化或跑偏，直接用 `codex_steer_worker`（`turn/steer`）中途插话调整方向，无需杀死重来；也可以用 `codex_cancel_worker`（`turn/interrupt`）优雅中断。 |
| **工作流级命名池 & 检索全机历史对话** | 给工蜂起工作流级长期别名（如 `alias="exp-main"`、`alias="backend"`），用 `codex_list_threads` / `codex_read_thread` 查阅本机所有历史 Codex 对话，随时按别名续聊或分叉。 |
| **托管 Git Worktree 并行隔离** | `codex_start_worker(worktree=true)` 和 `codex_fork_worker(worktree=true)` 自动在 `<repo>/.codex-tasks/worktrees/` 建独立工作树（自动写 `.git/info/exclude` 保持 `git status` 洁净），验收后 `codex_cleanup_worktree` 一键清理。 |
| **硬约束 JSON 输出 & 按任务调推理深度** | 通过 `output_schema` 强制结构化 JSON 返回，通过 `effort`（`low` / `medium` / `high` / `xhigh` / `max`）按任务难度灵活调档。 |
| **代码级内置 Windows 沙箱防坑** | 自动定位原生 `codex.exe` 绕开 `.cmd` 管道问题、彻底杜绝 `git` 继承 `stdin` 死锁、规避 `mkdtemp()` 剥离用户 ACL 的权限坑、拦截大目录 `writable_roots` 防止 `icacls` 卡死、自动释放 Windows 目录句柄完成 Worktree 清理。 |
| **一键热切换开关** | 在 Antigravity Customizations 一键开/关，Antigravity 自动启停内置 MCP 服务，全程无需重启。 |

### 插件内置的 9 个 MCP 工具

| 工具 | 作用 |
| :--- | :--- |
| `codex_list_threads` | 列出/搜索本机所有历史 Codex 对话，附带保存的别名与实时运行状态。 |
| `codex_start_worker` | 启动全新干净工蜂线程（适合新项目或独立盲审；支持 `worktree=true`、`alias`、`effort`、`output_schema`）。 |
| `codex_resume_worker` | 按 `alias` 或 `thread_id` 续聊原工蜂（持续命中前缀缓存，支持传新 `cwd` 切子目录）。 |
| `codex_fork_worker` | 从热工蜂（`source_alias` / `source_thread_id`）分叉出独立并行线程，继承父上下文与前缀缓存（`thread/fork`，支持 `worktree=true` / `create_cwd=true`）。 |
| `codex_steer_worker` | 向正在运行中的工蜂中途注入纠偏指令（`turn/steer`）。 |
| `codex_worker_status` | 查看或批量等待（`wait_for_completion=true`）单个、多个或全部工蜂状态，并附带 Worktree 的 `git_status`。 |
| `codex_cancel_worker` | 优雅中断正在运行的轮次（`turn/interrupt`）。 |
| `codex_read_thread` | 读取任意本机 Codex 对话的近期问答内容（兼容分页历史）。 |
| `codex_cleanup_worktree` | 清理已完成的托管 Git Worktree（可选同时删除对应 `codex/*` 分支）。 |

## 前置条件

- **Google Antigravity**（App、IDE 或 `agy` CLI）
- **Python 3.8+** 已加入 `PATH`（纯标准库实现，**无需安装任何 `pip` 第三方包**）
- **Git**（用于托管 Worktree 并行改代码及克隆安装）
- **OpenAI Codex CLI** 已安装并完成登录（`codex login`）

```sh
npm install -g @openai/codex
codex login
```

> 建议使用支持 `codex app-server` v2 的近期 Codex CLI 版本。如需指定特定 `codex` 可执行文件可设环境变量 `CODEX_BIN`；如已在外部终端运行共享 `codex app-server daemon start`，可设 `CODEX_USE_DAEMON=1` 复用该守护进程。

## 安装

### 方式 A · Antigravity CLI 安装（推荐）

```sh
agy plugin install https://github.com/maohaotian/Gemini-leads-codex
```

*（说明：为符合 Antigravity Marketplace 官方命名规范，`plugin.json` 中的包名为 `lead-codex`、展示名为 **Lead Codex**，并直接指向本开源仓库。）*

### 方式 B · 手动全局安装

**macOS / Linux**

```sh
mkdir -p ~/.gemini/config/plugins
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" ~/.gemini/config/plugins/gemini-leads-codex
```

**Windows PowerShell**

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.gemini\config\plugins" | Out-Null
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" "$HOME\.gemini\config\plugins\gemini-leads-codex"
```

### 方式 C · 仅在当前工作区安装

如果只想在某个项目内生效，在该项目根目录运行：

```sh
git clone "https://github.com/maohaotian/Gemini-leads-codex.git" .agents/plugins/gemini-leads-codex
```

*（macOS / Linux 提示：若系统只有 `python3` 而没有 `python` 命令，把 `mcp_config.json` 里的 `"command": "python"` 改成 `"python3"` 即可。）*

## 升级方式

- **通过 Antigravity CLI 安装的用户**：
  ```sh
  agy plugin install https://github.com/maohaotian/Gemini-leads-codex
  ```
- **通过手动 `git clone` 全局安装的用户**：
  ```sh
  git -C ~/.gemini/config/plugins/gemini-leads-codex pull --ff-only
  ```
- **仅工作区安装的用户**：
  ```sh
  git -C .agents/plugins/gemini-leads-codex pull --ff-only
  ```

> 建议在 GitHub 点击 **Watch → Custom → Releases** 订阅本仓库发版通知；本地更新代码后 Antigravity 会自动生效，且保留你原有的插件开关状态。

## 一键开关热切换

安装完成后，Antigravity 会自动发现并加载 **Gemini Leads Codex** 及其内置 MCP 服务，**全程无需重启**。

随时打开 **Antigravity Customizations → Gemini Leads Codex**（或在 Antigravity 对话中点击 [Gemini Leads Codex](customization://gemini-leads-codex)）即可一键开关：

- **开启**：Antigravity 自动拉起内置 `codex app-server` MCP 服务；Gemini 严格扮演 Tech Lead，自动将写代码、写脚本和重型分析任务派发给并行 Codex 工蜂执行并验收。
- **关闭**：Antigravity 自动停掉内置 MCP 服务，从下一轮对话起立刻恢复为常规的 Gemini 独立执行模式。
- **单轮临时跳过**：即使插件处于开启状态，只要在某条消息里加上「这次请你自己直接处理，不用 Codex」，本轮就由 Gemini 直接完成，下一轮仍保持开启状态。

## 使用示例

开启插件后，**你完全不需要手动指挥“开几个代理”“建几个 worktree”或“调用哪个 MCP 工具”**——和平常一样自然提需求即可，Gemini 会在后台自动完成拆解、并发派活、中途纠偏、验收和返工。

### 1. 跨模块功能开发

> 给导入工具的 `cli/` 和 `storage/` 加上 `--dry-run` 支持，补齐单测，并用一组测试数据验证它只打印计划写入列表、不改动目标目录。

*开启插件后会自动发生什么：* Gemini 先梳理 `cli/` 与 `storage/` 之间的接口约定，并行调用 `codex_start_worker(worktree=true, wait=false)` 在两个独立工作树里同步开发，通过 `codex_worker_status` 收口验收两份 Diff 与测试结果，有疏漏就用 `codex_resume_worker` 原地返工，最后合入改动并清理工作树。

### 2. 基准对比 / 数据分析

> 帮我对比 `baseline.csv` 和 `candidate.csv` 的成功率。每行算一次请求，`status=ok` 计为成功，超时也要算进分母。请核实两组成功率，并告诉我候选版本相对基线变化了多少个百分点。

*开启插件后会自动发生什么：* Gemini 为两份 CSV 自动分配独立目录并挂上 `output_schema` 并行统计，随后亲自对照原始文件核验成功数、分母与差值，确认无误后直接给你结论表格。

### 3. 单轮指定 Gemini 直接处理

> 这次请你自己直接处理，不用 Codex。帮我看看 `cli/help.py` 里的帮助文本现在有没有写 `--dry-run`。

*（此外，简短问答、1~2 个文件的快速查阅默认也会由 Gemini 直接处理；位于远程 GPU 服务器上的训练、评测或大规模推理任务则会直接通过 SSH 在远端执行。）*

## 推荐搭配（可选）

- **[Conductor](https://github.com/gemini-cli-extensions/conductor)** *（由 `gemini-cli-extensions` 维护的独立开源第三方插件，**未内置**在 Gemini Leads Codex 中）*

  **它是什么：** Conductor 是一个专注于 **Spec-Driven Development（规格驱动开发）** 的独立插件。它会在动手写代码之前，帮你在仓库里沉淀持久化的项目上下文以及每个需求对应的 `spec.md` 和 `plan.md`，让跨天、跨多次对话的大型开发项目不跑偏、不丢进度。

  **为什么适合搭配使用：**
  - **Conductor** 管**“做什么、进度到哪了”**（规格定义与跨会话任务追踪）；
  - **Gemini Leads Codex** 管**“怎么把活高效干完并验收”**（并行派 Codex 工蜂写代码与严格把关）。

  如常做跨多天的中大型项目，可按需单独安装 Conductor：
  ```sh
  agy plugin install https://github.com/gemini-cli-extensions/conductor
  ```

## 仓库结构

```text
gemini-leads-codex/
├── plugin.json                        # Antigravity 插件清单（lead-codex · v2.1.1）
├── mcp_config.json                    # 内置 stdio MCP 服务配置
├── server/
│   └── codex_mcp_server.py            # 零依赖 Python 3 本地 MCP 桥接服务
├── tests/
│   └── test_mcp_server.py             # 27 项单元测试 + 可选 --live 端到端实测
├── rules/
│   └── AGENTS.md                      # 常驻 Tech Lead 委派与验收规则
├── skills/
│   └── lead-codex/
│       └── SKILL.md                   # v2.1 MCP 编排手册
├── assets/
│   ├── logo.svg                       # Gemini 主节点 + 3 个 Codex 工蜂矢量图标
│   ├── architecture.svg               # 英文工作流架构图
│   └── architecture-zh.svg            # 中文工作流架构图
├── README.md                          # 英文文档
├── README.zh-CN.md                    # 简体中文文档
└── LICENSE                            # MIT 许可证
```

## 测试

```sh
# 快速本地单元测试（Mock app-server，零 API 消耗）
python tests/test_mcp_server.py

# 连接本机真实 codex app-server 的端到端测试（自动使用最轻量模型 + low 档）
python tests/test_mcp_server.py --live
```

## Windows 注意事项与内置防坑

- **自动定位原生 `codex.exe`**：跳过会卡死双向 stdio 管道的 `.cmd` / `.ps1` 包装脚本。
- **避开 `%TEMP%` 与 `~/.codex` 作为工蜂工作目录**：Windows 下 Codex 沙箱对这两个路径内的产物会加受限 DACL，且 Python `tempfile.mkdtemp()` 会剥离用户继承权限。内置 `create_cwd=true` 自动将隔离目录建在 `~/.gemini/codex-workers/` 下，宿主机 100% 正常读写。
- **拦截大仓库 `writable_roots`**：防止多 GB 大仓库触发 Windows `icacls` 沙箱权限初始化卡死。
- **自动释放目录句柄清理 Worktree**：清理前自动发 `thread/unsubscribe`（并在空闲时释放残留 `app-server` 句柄）再执行 `git worktree remove` 与 `prune`。

## 参考与致谢

- **[OpenAI Codex (`openai/codex`)](https://github.com/openai/codex)** — 底层常驻 `codex app-server` v2 JSON-RPC 引擎（`thread/start`、`thread/resume`、`thread/list`、`thread/read`、`turn/start`、`turn/steer`、`turn/interrupt`）。
- **[Google Antigravity Plugins Documentation](https://antigravity.google/docs/plugins)** — 官方插件清单（`plugin.json`）、`mcp_config.json`、`rules/` 与 `skills/` 规范。
- **[`lbc9168/antigravity-codex-worker`](https://github.com/lbc9168/antigravity-codex-worker)** — 启发了 `.git/info/exclude` 洁净仓库策略与按任务灵活调整推理深度。
- **[`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc)** & **[`vacuityv/codex-plugin-antigravity`](https://github.com/vacuityv/codex-plugin-antigravity)** — 跨模型委派与基于 Codex 的独立验证思路参考。
- **[`gemini-cli-extensions/conductor`](https://github.com/gemini-cli-extensions/conductor)** — 参考了其 Antigravity 插件仓库组织方式与多渠道安装文档规范，并在上文作为可选的规格驱动搭档推荐。

## 许可证

Gemini Leads Codex 基于 [MIT 许可证](./LICENSE) 开源。
