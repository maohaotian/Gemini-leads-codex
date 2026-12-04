<div align="center">
  <img src="./assets/logo.svg" width="96" alt="Gemini Leads Codex 标志">
  <h1>Gemini Leads Codex</h1>
  <p><strong>让 Gemini（Antigravity）负责统筹、拆解与验收，OpenAI Codex CLI 并行当工蜂写代码。</strong></p>
  <p>
    <img src="https://img.shields.io/badge/Lead-Gemini%20(Antigravity)-5145a5" alt="Lead: Gemini (Antigravity)">
    <img src="https://img.shields.io/badge/Workers-OpenAI%20Codex%20CLI-087e80" alt="Workers: OpenAI Codex CLI">
    <img src="https://img.shields.io/badge/Version-1.2.0-2563eb" alt="版本 1.2.0">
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

- **Antigravity（Gemini）专职当 Tech Lead**：发挥超大上下文和全局理解优势，负责梳理架构、明确边界、把任务拆成互不重叠的子任务、写清 Brief、独立核验每一份代码 Diff 与统计数字，最后给你干净的结论。
- **OpenAI Codex CLI 专职当并行工蜂**：每个沙箱化的 `codex exec` 进程负责实际写代码、写脚本、跑测试循环或批处理数据。多个工蜂并行推进，所有中间试错与冗长日志全留在各自的目录里，不污染主对话。
- **极简零冗余**：只靠 Antigravity 原生插件规则（`rules/AGENTS.md`）+ 单个编排技能（`skills/gemini-leads-codex/SKILL.md`）直接驱动原生 `codex exec`。不搞花哨角色人设，不绑死 `tmux`，不需要外部守护进程或 MCP 中间件。

## 工作流一览

```mermaid
flowchart TD
    goal["用户目标（自然语言）"] --> lead["Antigravity Tech Lead（Gemini）<br/>预检输入、拆解任务并编写 Brief"]
    subgraph workers["并行运行的 OpenAI Codex CLI 工蜂"]
        code["代码修改（独立 Git Worktree）<br/>codex exec --worktree --json"]
        data["分析与脚本（独立 #60;worker_dir#62;）<br/>codex exec --json"]
    end
    lead --> code
    lead --> data
    code --> gate{"Lead 严格验收<br/>独立核查真实 Diff、测试与原始数据"}
    data --> gate
    gate -->|通过| deliver["汇总并交付结果"]
    gate -->|打回| fix["原会话热返工<br/>codex exec resume #60;thread_id#62;"]
    fix --> gate
```

每个工蜂都拥有独立目录，保存 `prompt.md`（任务单）、`events.jsonl`（JSONL 事件流）和 `last_message.md`（或经 Schema 校验的 `summary.json`）。Gemini 绝不轻信工蜂口头汇报：

- **改代码任务**：实际检查每个 Worktree 里的 `git diff`、`git status` 和真实测试执行结果，通过后再合并。
- **数据分析任务**：对照原始数据复算样本量、分母、单位与公式，防止漏行、NaN 或指标方向写反。

## v1.2 核心特性

| 特性 | 解决什么问题 |
| :--- | :--- |
| **并行改代码不打架（`--worktree`）** | 每个写代码的工蜂自动运行在独立托管的 Git Worktree 中，互不覆盖；分析类工蜂在独立 `<worker_dir>` 中运行，源数据只读。 |
| **打回原地热返工（`resume`）** | 每次执行通过 `--json` 记录 `thread_id`。验收发现问题时，直接把修正指令喂给 `codex exec resume <thread_id> -`，沿用原上下文和 Worktree 原地修改，无需冷启动重读仓库。 |
| **按需硬约束 JSON 输出** | 需要结构化指标、改动清单或核查表时，启用 `--output-schema` 锁死输出格式并写入 `summary.json`。 |
| **零污染 Git 工作区（`.git/info/exclude`）** | 若临时任务目录（如 `.codex-tasks/`）放在仓库内，自动写入本地 `.git/info/exclude`，既不脏 `git status`，也不改动受版本控制的 `.gitignore`。 |
| **按任务调推理深度** | 通过 `-c model_reasoning_effort=low\|medium\|high` 按难度灵活调档：简单脚本用 `low`/`medium` 提速，复杂重构或疑难 Bug 拉 `high`，无需维护一堆角色 Profile。 |
| **实战沉淀的 Windows 沙箱防坑** | 规避大目录传 `--add-dir` 导致 `icacls` 卡死数分钟的坑，同时规避从 `%TEMP%` 执行 `os.replace()` 继承沙箱 DACL 导致 `Access is denied` 的坑。 |
| **一键热切换开关** | 在 Antigravity Customizations 里一键开启或关闭，无需重启，随时在“工蜂模式”和“纯 Gemini 模式”间切换。 |

## 前置条件

- **Google Antigravity**（App、IDE 或 `agy` CLI）
- **Git**（用于 `--worktree` 并行改代码及克隆安装）
- **OpenAI Codex CLI**（已加入 `PATH` 并完成登录）：

```sh
npm install -g @openai/codex
codex login
```

> 建议使用较新版本的 Codex CLI，确保支持 `--worktree`、`--json`、`--output-schema` 与 `codex exec resume`（可通过 `codex exec --help` 和 `codex exec resume --help` 确认）。

## 安装

### 方式 A · Antigravity CLI 安装（推荐）

```sh
agy plugins install https://github.com/maohaotian/Gemini-leads-codex
```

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

## 一键开关热切换

安装完成后，Antigravity 会自动发现并加载 **Gemini Leads Codex**，**全程无需重启**。

随时打开 **Antigravity Customizations → Gemini Leads Codex**（或在 Antigravity 对话中点击 [Gemini Leads Codex](customization://gemini-leads-codex)）即可一键开关：

- **开启**：Gemini 严格扮演 Tech Lead，自动将写代码、写脚本和重型分析任务派发给并行 Codex CLI 工蜂执行并验收。
- **关闭**：从下一轮对话起，立刻恢复为常规的 Gemini 独立执行模式。
- **单轮临时跳过**：即使插件处于开启状态，只要在某条消息里加上「这次请你自己直接处理，不用 Codex」，本轮就由 Gemini 直接完成，下一轮仍保持开启状态。

## 使用示例

开启插件后，**你完全不需要手动指挥“开几个代理”“建几个 worktree”或“调用 Codex”**——和平常一样自然提需求即可，Gemini 会在后台自动完成拆解、并发派活、验收和返工。

### 1. 跨模块功能开发

> 给导入工具的 `cli/` 和 `storage/` 加上 `--dry-run` 支持，补齐单测，并用一组测试数据验证它只打印计划写入列表、不改动目标目录。

*开启插件后会自动发生什么：* Gemini 先梳理 `cli/` 与 `storage/` 之间的接口约定，自动拉起两个并行的 `codex exec --worktree` 工蜂分别改动，验收两份 Diff 与测试结果，有疏漏则在原会话 `resume` 返工，最后把验证通过的改动汇总交付给你。

### 2. 基准对比 / 数据分析

> 帮我对比 `baseline.csv` 和 `candidate.csv` 的成功率。每行算一次请求，`status=ok` 计为成功，超时也要算进分母。请核实两组成功率，并告诉我候选版本相对基线变化了多少个百分点。

*开启插件后会自动发生什么：* Gemini 自动为两份 CSV 分配独立目录并行跑 `codex exec` 脚本，随后亲自核对原始数据的成功数、分母与差值，确认无误后直接给你结论表格。

### 3. 单轮指定 Gemini 直接处理

> 这次请你自己直接处理，不用 Codex。帮我看看 `cli/help.py` 里的帮助文本现在有没有写 `--dry-run`。

*（此外，简短问答、1~2 个文件的快速查阅默认也会由 Gemini 直接处理；位于远程 GPU 服务器上的训练、评测或大规模推理任务则会直接通过 SSH 在远端执行。）*

## 推荐搭配（可选）

- **[Conductor](https://github.com/gemini-cli-extensions/conductor)** *（由 `gemini-cli-extensions` 维护的独立开源第三方插件，**未内置**在 Gemini Leads Codex 中）*

  **它是什么：** Conductor 是一个专注于 **Spec-Driven Development（规格驱动开发）** 的独立插件。它会在动手写代码之前，帮你在仓库里沉淀持久化的项目上下文以及每个需求对应的 `spec.md` 和 `plan.md`，让跨天、跨多次对话的大型开发项目不跑偏、不丢进度。

  **为什么适合搭配使用：** 两个插件各管一半、互不冲突：
  - **Conductor** 管**“做什么、进度到哪了”**（规格定义与跨会话任务追踪）；
  - **Gemini Leads Codex** 管**“怎么把活高效干完并验收”**（并行派 Codex CLI 工蜂写代码与严格把关）。

  如果你常做跨多天的中大型项目，可以按需单独安装 Conductor：
  ```sh
  agy plugins install https://github.com/gemini-cli-extensions/conductor
  ```

## 仓库结构

```text
gemini-leads-codex/
├── plugin.json                        # Antigravity 插件清单
├── rules/
│   └── AGENTS.md                      # 常驻 Tech Lead 委派与验收规则
├── skills/
│   └── gemini-leads-codex/
│       └── SKILL.md                   # 跨平台编排手册（Bash + PowerShell）
├── assets/
│   └── logo.svg                       # Gemini 主节点 + 3 个 Codex 工蜂矢量图标
├── README.md                          # 英文文档
├── README.zh-CN.md                    # 简体中文文档
└── LICENSE                            # MIT 许可证
```

## Windows 故障排查

- **工蜂还没跑第一条命令就卡住不动**：在 `-s workspace-write` 模式下，如果把多 GB 的大型仓库或游戏引擎目录传给 `--add-dir`，Windows 沙箱初始化权限（`icacls`）可能会遍历整棵目录树导致卡死数分钟。分析类任务请将 `-C` 设为 `<worker_dir>`（非 Git 目录加 `--skip-git-repo-check`）并直接读取原路径数据，仅对确实需要写入的小目录使用 `--add-dir`。
- **打开工蜂产出的文件报 `Access is denied`**：在 Windows 沙箱内通过 `os.replace()` 将文件从系统 `%TEMP%` 移入目标目录时，文件可能继承仅限沙箱访问的 DACL 权限。请直接在 `<worker_dir>` 内写入最终产物（如需原子替换，也在 `<worker_dir>` 同目录下建临时文件）。

## 参考与致谢

本插件基于官方 CLI 与插件规范构建，并在演进过程中参考了以下优秀的开源项目与社区实践：

- **[OpenAI Codex CLI (`openai/codex`)](https://github.com/openai/codex)** — 底层无头执行引擎（`codex exec`、`--worktree`、`--json`、`--output-schema`、`codex exec resume` 及 `-c model_reasoning_effort`）。
- **[Google Antigravity Plugins Documentation](https://antigravity.google/docs/plugins)** — 官方插件清单（`plugin.json`）、常驻规则（`rules/`）与按需技能（`skills/`）规范。
- **[`lbc9168/antigravity-codex-worker`](https://github.com/lbc9168/antigravity-codex-worker)** — 启发了 v1.2 中的两项轻量改进：使用 `.git/info/exclude` 隔离临时任务目录保持仓库干净，以及按任务灵活调整 `-c model_reasoning_effort`。
- **[`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc)** & **[`vacuityv/codex-plugin-antigravity`](https://github.com/vacuityv/codex-plugin-antigravity)** — 跨模型委派与基于 Codex CLI 的独立验证思路参考。
- **[`gemini-cli-extensions/conductor`](https://github.com/gemini-cli-extensions/conductor)** — 参考了其 Antigravity 插件仓库组织方式与多渠道安装文档规范，并在上文作为可选的规格驱动搭档推荐。

## 许可证

Gemini Leads Codex 基于 [MIT 许可证](./LICENSE) 开源。
