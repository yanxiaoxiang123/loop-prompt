---
name: harness-gate-builder
description: 为任务建立可执行的文件、哈希、正则与命令门禁，校验独立批准的配置，支持主对话终检及停机钩子。
---

# 硬门禁（N3）

从 STATE 继承已确认的验收条件、只读文件和任务计划。把每条可机械检查的要求映射到规则，在生产开始前建好门禁。单用时只补问未定红线，一次一题，复述确认范围；可在项目根目录使用 `gates.json` 与 `"workdir": "."`，无需账本。已进入总控的项目沿用流程配置。

## 建立与批准

1. 从项目根目录运行本技能附带的 [gate_runner.py](./scripts/gate_runner.py)。标准与轻量流默认 `--config loops/task/gates.json`，文件内固定 `"workdir": "../.."`。单用显式传 `--config gates.json`。可用 `--init` 创建样例，已有配置不会覆盖；生成后核对全部规则及锁值。缺少 spec 时样例保留待填写的摘要。
2. 用户通过 N2 后，核对批准版本并用 `--hash loops/task/spec.md` 得到摘要。所有前置调研分别通过 N5 后，主对话统一冻结 facts、补锁摘要并补全下游计划。最终配置必须含已审 spec 及存在的冻结 facts 的 `sha256_unchanged`。账本及配置自身禁止自锁。
3. 总控审核规则和命令实际调用的脚本，在执行端无权改写的批准记录保存 `--hash loops/task/gates.json` 输出的首列。单用时换成实际配置路径。普通验收传入这份记录中的 `--config-sha256`。摘要不符或遗失时回查原批准记录。命令以调用者权限运行，工作目录限制适用于运行器自身的文件操作；需运行不受信任代码时使用隔离的执行环境。
4. 从项目根目录执行文末示例。通过为 0，失败为 2。N5 可先运行计划约定的单项测试；N6 必须运行全量门禁。验收命令和证据记入 STATE，单用时写入交回记录。

## 六类规则

| 类型 | 行为 |
| --- | --- |
| file_exists | 普通文件默认非空，明确设置 `non_empty: false` 可接受空文件。 |
| exact_files | 只检查指定目录的直接子项。文件列入 expected，子目录列入 dirs，默认忽略 .git 和 .DS_Store。根目录清单应列入 `"dirs": ["loops"]` 及其他实际需要的目录。 |
| sha256_unchanged | 所有命令前后分别核对内容 SHA-256、文件身份、大小及修改和状态变更时间。批准配置也做终末核对。 |
| regex_required | 逐个 UTF-8 文件检查匹配次数。默认至少一次，min_count 与 exact_count 二选一。 |
| regex_forbidden | 每个匹配文件都必须零命中。两种正则默认启用多行锚点。未命中通配符默认失败，只有明确允许缺省目标才设 allow_empty_match。 |
| command | 运行已审 shell 命令，需要批准摘要。默认超时 120 秒，超时终止同一进程组，命令结束时有残留同组进程也会拦截。 |

运行器使用 POSIX 文件操作，从当前项目根目录调用。检查路径是工作目录内的相对路径，逐级拒绝符号链接，递归通配不会沿链接目录下钻。各 command 依配置顺序先执行，再按最终文件状态运行声明式检查。**`regex_forbidden` 作用域提醒**：像 `<待填[^>]*>`、`<原文引述[^>]*>`、`<文件路径[^>]*>` 这类用于拦截“模板占位符未填写”的正则，应仅作用于 `./loops/task/facts.md`、`./loops/task/spec.md` 等模板基准文件，不要盲目扫描面向用户的代码 CLI 帮助文案或使用说明（例如 `USAGE.md`、`--help` 中的 `<文件路径>` 正常参数提示），以免误伤正常文档和提示文本。完整配置、可复用命令及 Stop hook 的启用时机见 [门禁范例](./references/gate-patterns.md)。

```bash
python3 "<harness-gate-builder 安装目录>/scripts/gate_runner.py" --config loops/task/gates.json --config-sha256 "<独立保存的批准摘要>" --workdir .
```
