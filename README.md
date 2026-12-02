# loop-prompt：通用工程化 Agent 工作流套件

这套工作流供 Antigravity、Codex 和 Claude Code 使用。总控先和你确认目标、卡点与最终输出，按任务大小选档。标准流先审任务图，再审规格；轻量流直接审规格。执行前给每项任务写计划、建门禁，独立子 Agent 完成后由当前主对话审核。全量门禁和跨产物复核通过后，仍需你确认当前版本才标 DONE。

每项计划都有「必读领域 Skill」。标准流在审图时、轻量流在审规格时确认本机或项目已装且适用的技能，可选多项，无匹配填 `无`。总控派发时逐个点名，子 Agent 动手前先读技能和必需参考文件，读不到立即停下回报。主对话按关键规范验收产物，FINAL 修复沿用受影响文件的要求。

流程文档统一放在 `./loops/`，交付物保存在项目约定的位置。

---

## 一、核心概念一句话白话表

| 概念 | 一句话白话解释 |
| :--- | :--- |
| **3 题对齐 + 复述确认** | 开局先一次 1 题问完 3 题，再用大白话复述真实目标和卡点，让你确认任务和最终输出。 |
| **Graph（拆图必审）** | 把任务拆成带编号、有先后依赖或可并行的子任务（`T1`, `T2`…），写进 `./loops/task/graph.md`，必须让你审过满意再往下走。 |
| **Context / State + Plan** | 规则（`spec.md` 必审，不通过再问 3 题）、事实（`facts.md`）与进度（`STATE.md`）放 `./loops/task/`，每个子任务的独立计划放 `./loops/plan/T<n>-plan.md`。 |
| **Harness（硬闸门）** | 用脚本把字数、测试、禁用词、只读哈希变成“不过就返回退出码 2 打回”的安检门。 |
| **主对话审核 + 独立刹车** | 每个子任务由独立新子 Agent 干完交回主对话审核（不再多开审稿子 Agent 团）；每子任务最多返工 2 轮（轻量流 T1 为 1 轮），两档的 FINAL 汇合终检最多再返工 1 轮。 |

---

## 二、套件目录结构

```text
loop-prompt/
├── README.md
└── skills/
    ├── loop-orchestrator/        # 总控入口：3 题确认建账本 → 串联 Graph/Spec/Plan/Gate/子Agent调度与终检
    ├── task-graph-planner/       # 拆图师：拆出 T1/T2… 并行子任务，必须停下做 grill-me 给用户审过
    ├── context-state-lock/       # 锁基准写计划：锁 spec.md（必审，不过再问3题）并写每个 ./loops/plan/T<n>-plan.md
    ├── harness-gate-builder/     # 硬闸门：用 gate_runner.py 把客观验收写成退出码 0/2
    └── skeptic-review-loop/      # 审核返工环：主对话对照硬门禁、spec.md 与 plan 挑刺验收并带刹车打回
```

---

## 三、5 个 Skill 怎么配合

### 工作流循环图

```mermaid
flowchart LR
    S1["1. 对齐建账\nloop-orchestrator"] --> S2["2. 拆图配技能\ntask-graph-planner"]
    S2 --> S3["3. 审规格写计划\ncontext-state-lock"]
    S3 --> S4["4. 建硬门禁\nharness-gate-builder"]
    S4 --> E

    subgraph LOOP["执行与审核 Loop（带刹车）"]
        direction TB
        E["5. 新子Agent执行\n按计划 + 必读领域 Skill"] --> R["6. 主对话审核\nskeptic-review-loop"]
        R -->|"未过 · 定点返工"| E
    end

    R -->|"全部通过 · 用户终审"| DONE(["交付 DONE"])
    R -.->|"方向调整 · 重开一轮"| S1
```

1. **从总控开始**。[loop-orchestrator](skills/loop-orchestrator/SKILL.md)
   - 简单问答或一两步即可验收的改动直接完成。
   - 轻量流跳过 N1 画图，保留 N0 三题与复述确认、N2 审规格和 T1 计划、N3 门禁、N4 独立执行、N5 主对话审核和 N6 终审。T1 与 FINAL 分别最多返工 1 轮。
   - 标准流还需用户在 N1 逐题审图。N2 通过后为每个编号写计划。N3 先锁规格，有调研时与前置调研并行准备。全部调研交回主对话并通过后，才冻结事实、补锁哈希、补全生产计划，并独立保存最终配置摘要。每个生产任务等 N3 定稿才派发。各 T 最多返工 2 轮，FINAL 最多 1 轮。
2. **平时单用某个环节，可以直接调用对应技能**：
   - 想把乱成一团的需求拆成带编号、有先后依赖或可并行的子任务并审过：[task-graph-planner](skills/task-graph-planner/SKILL.md)；
   - 想锁好需求基线、状态账本并给子任务写独立 `plan.md`：[context-state-lock](skills/context-state-lock/SKILL.md)；
   - 想先建测试、字数、哈希或正则的自动化硬门槛：[harness-gate-builder](skills/harness-gate-builder/SKILL.md)（附[门禁脚本](skills/harness-gate-builder/scripts/gate_runner.py)）；
   - 成品写完想由主对话结合硬门禁和挑刺清单严格验收返工：[skeptic-review-loop](skills/skeptic-review-loop/SKILL.md)。

---

## 四、跑完总控后的工作目录示例

流程文件统一收进 `./loops/`，下例的交付物位于 deliverable/，既有项目可沿用原有文件布局：

```text
your-project/
├── loops/
│   ├── task/
│   │   ├── STATE.md       # 活体进度账本：已拍板决策、各子任务进度与返工计数（用户终审通过后标 DONE）
│   │   ├── graph.md       # 任务依赖图：标明 T1/T2… 并行关系与刹车规则（已由你审过）
│   │   ├── spec.md        # 只读需求基线：已由你点审核通过并哈希锁定
│   │   ├── facts.md       # 只读事实库：前置调研验收后冻结并哈希锁定（按需生成）
│   │   └── gates.json     # 自动化安检规则（workdir 指向 ../..）
│   └── plan/
│       ├── T1-plan.md     # 子任务 T1 独立执行计划
│       └── T2-plan.md     # 子任务 T2 独立执行计划
└── deliverable/           # 最终交付物（代码改动、方案文档或分析报告等目标产物）
```

---

## 五、示例触发话术

- **跑全流程（总控串联）**
  > “用 `loop-orchestrator` 帮我推进这个项目：先问我 3 题再大白话确认，拆完 Graph 给我审，再锁 `spec.md` 给我审核，通过后给每个子任务写计划并各自派新子 Agent 干完交回你审核。”
- **单用某个 Skill**
  - “用 `task-graph-planner` 帮我拆解这项多模块改造任务，告诉我拆成哪几个子任务并让我审核。”
  - “用 `context-state-lock` 先出 `spec.md` 让我审核，通过后给各个子任务写好 `./loops/plan/`。”
  - “用 `harness-gate-builder` 给当前交付物先配一套 `./loops/task/gates.json` 硬校验。”
  - “用 `skeptic-review-loop` 对这版交付物按硬门禁和挑刺清单审核并带刹车返工。”

---

## 六、安装说明（审阅满意后再按需安装）

以下四段分别适用于 macOS 或 Linux，需 Python 3。任选适合本机的一段，可从任意目录执行。源目录移动后替换命令第一行的源路径。先预检五个源入口和目标冲突，再逐个建立链接。重复运行会复用指向同一源的链接。同名实体、失效链接、指向其他位置的链接或重定向的目标父目录都会报错并保留原内容。

Antigravity 的用户入口为 `~/.gemini/config/skills`，Codex 官方用户入口为 `~/.agents/skills`，Claude Code 本地用户入口为 `~/.claude/skills`。第 3 段仅适用于已确认读取 `~/.codex/skills` 的本机 Codex 安装；第 2、3 段选一段即可。[Antigravity 技能目录](https://antigravity.google/docs/skills) · [Codex 技能目录](https://developers.openai.com/codex/skills) · [Claude Code 技能目录](https://code.claude.com/docs/en/skills)

### Antigravity

```bash
python3 - "$HOME/Desktop/loop-prompt/skills" "$HOME" .gemini/config/skills <<'PYTHON'
import os
from pathlib import Path
import sys

source, home, dest = map(Path, sys.argv[1:])
refs = {"loop-orchestrator": "orchestration-checklist", "task-graph-planner": "graph-template",
        "context-state-lock": "templates", "harness-gate-builder": "gate-patterns",
        "skeptic-review-loop": "review-protocol"}
for name, page in refs.items():
    required = ["SKILL.md", f"references/{page}.md"]
    if name == "harness-gate-builder":
        required.append("scripts/gate_runner.py")
    for file in required:
        if not (source / name / file).is_file():
            sys.exit(f"缺少源文件 {source / name / file}")

flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
fd = os.open(home, flags)
try:
    for part in dest.parts:
        try:
            os.mkdir(part, dir_fd=fd)
        except FileExistsError:
            pass
        child = os.open(part, flags, dir_fd=fd)
        os.close(fd)
        fd = child
    pending = []
    for name in refs:
        try:
            target = os.readlink(name, dir_fd=fd)
        except FileNotFoundError:
            pending.append(name)
            continue
        except OSError:
            sys.exit(f"同名入口已存在 {home / dest / name}")
        if (home / dest / target).resolve() != (source / name).resolve():
            sys.exit(f"同名链接指向其他位置 {home / dest / name}")
    for name in pending:
        os.symlink(source / name, name, dir_fd=fd)
    for name in refs:
        if not (home / dest / name / "SKILL.md").samefile(source / name / "SKILL.md"):
            sys.exit(f"入口校验失败 {home / dest / name}")
except (OSError, RuntimeError) as exc:
    sys.exit(f"安装失败 {home / dest}（{exc}）")
finally:
    os.close(fd)
print(f"已核对 5 个技能入口 {home / dest}")
PYTHON
```

### Codex 官方用户目录及读取该目录的工具

```bash
python3 - "$HOME/Desktop/loop-prompt/skills" "$HOME" .agents/skills <<'PYTHON'
import os
from pathlib import Path
import sys

source, home, dest = map(Path, sys.argv[1:])
refs = {"loop-orchestrator": "orchestration-checklist", "task-graph-planner": "graph-template",
        "context-state-lock": "templates", "harness-gate-builder": "gate-patterns",
        "skeptic-review-loop": "review-protocol"}
for name, page in refs.items():
    required = ["SKILL.md", f"references/{page}.md"]
    if name == "harness-gate-builder":
        required.append("scripts/gate_runner.py")
    for file in required:
        if not (source / name / file).is_file():
            sys.exit(f"缺少源文件 {source / name / file}")

flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
fd = os.open(home, flags)
try:
    for part in dest.parts:
        try:
            os.mkdir(part, dir_fd=fd)
        except FileExistsError:
            pass
        child = os.open(part, flags, dir_fd=fd)
        os.close(fd)
        fd = child
    pending = []
    for name in refs:
        try:
            target = os.readlink(name, dir_fd=fd)
        except FileNotFoundError:
            pending.append(name)
            continue
        except OSError:
            sys.exit(f"同名入口已存在 {home / dest / name}")
        if (home / dest / target).resolve() != (source / name).resolve():
            sys.exit(f"同名链接指向其他位置 {home / dest / name}")
    for name in pending:
        os.symlink(source / name, name, dir_fd=fd)
    for name in refs:
        if not (home / dest / name / "SKILL.md").samefile(source / name / "SKILL.md"):
            sys.exit(f"入口校验失败 {home / dest / name}")
except (OSError, RuntimeError) as exc:
    sys.exit(f"安装失败 {home / dest}（{exc}）")
finally:
    os.close(fd)
print(f"已核对 5 个技能入口 {home / dest}")
PYTHON
```

### 使用 .codex/skills 的本机 Codex 安装

```bash
python3 - "$HOME/Desktop/loop-prompt/skills" "$HOME" .codex/skills <<'PYTHON'
import os
from pathlib import Path
import sys

source, home, dest = map(Path, sys.argv[1:])
refs = {"loop-orchestrator": "orchestration-checklist", "task-graph-planner": "graph-template",
        "context-state-lock": "templates", "harness-gate-builder": "gate-patterns",
        "skeptic-review-loop": "review-protocol"}
for name, page in refs.items():
    required = ["SKILL.md", f"references/{page}.md"]
    if name == "harness-gate-builder":
        required.append("scripts/gate_runner.py")
    for file in required:
        if not (source / name / file).is_file():
            sys.exit(f"缺少源文件 {source / name / file}")

flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
fd = os.open(home, flags)
try:
    for part in dest.parts:
        try:
            os.mkdir(part, dir_fd=fd)
        except FileExistsError:
            pass
        child = os.open(part, flags, dir_fd=fd)
        os.close(fd)
        fd = child
    pending = []
    for name in refs:
        try:
            target = os.readlink(name, dir_fd=fd)
        except FileNotFoundError:
            pending.append(name)
            continue
        except OSError:
            sys.exit(f"同名入口已存在 {home / dest / name}")
        if (home / dest / target).resolve() != (source / name).resolve():
            sys.exit(f"同名链接指向其他位置 {home / dest / name}")
    for name in pending:
        os.symlink(source / name, name, dir_fd=fd)
    for name in refs:
        if not (home / dest / name / "SKILL.md").samefile(source / name / "SKILL.md"):
            sys.exit(f"入口校验失败 {home / dest / name}")
except (OSError, RuntimeError) as exc:
    sys.exit(f"安装失败 {home / dest}（{exc}）")
finally:
    os.close(fd)
print(f"已核对 5 个技能入口 {home / dest}")
PYTHON
```

### Claude Code

```bash
python3 - "$HOME/Desktop/loop-prompt/skills" "$HOME" .claude/skills <<'PYTHON'
import os
from pathlib import Path
import sys

source, home, dest = map(Path, sys.argv[1:])
refs = {"loop-orchestrator": "orchestration-checklist", "task-graph-planner": "graph-template",
        "context-state-lock": "templates", "harness-gate-builder": "gate-patterns",
        "skeptic-review-loop": "review-protocol"}
for name, page in refs.items():
    required = ["SKILL.md", f"references/{page}.md"]
    if name == "harness-gate-builder":
        required.append("scripts/gate_runner.py")
    for file in required:
        if not (source / name / file).is_file():
            sys.exit(f"缺少源文件 {source / name / file}")

flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
fd = os.open(home, flags)
try:
    for part in dest.parts:
        try:
            os.mkdir(part, dir_fd=fd)
        except FileExistsError:
            pass
        child = os.open(part, flags, dir_fd=fd)
        os.close(fd)
        fd = child
    pending = []
    for name in refs:
        try:
            target = os.readlink(name, dir_fd=fd)
        except FileNotFoundError:
            pending.append(name)
            continue
        except OSError:
            sys.exit(f"同名入口已存在 {home / dest / name}")
        if (home / dest / target).resolve() != (source / name).resolve():
            sys.exit(f"同名链接指向其他位置 {home / dest / name}")
    for name in pending:
        os.symlink(source / name, name, dir_fd=fd)
    for name in refs:
        if not (home / dest / name / "SKILL.md").samefile(source / name / "SKILL.md"):
            sys.exit(f"入口校验失败 {home / dest / name}")
except (OSError, RuntimeError) as exc:
    sys.exit(f"安装失败 {home / dest}（{exc}）")
finally:
    os.close(fd)
print(f"已核对 5 个技能入口 {home / dest}")
PYTHON
```

项目级安装时，将五个完整技能目录放入项目的 `.agents/skills/`（Codex、Antigravity）或 `.claude/skills/`（Claude Code）。需要运行硬门禁时，从项目根目录调用 harness-gate-builder 安装目录下的脚本。
