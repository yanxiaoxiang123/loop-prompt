# 门禁配置与停机钩子

以下示例用于项目根目录。将 `<SKILL_DIR>` 替换为 harness-gate-builder 的绝对安装目录。流程配置位于 `./loops/task/gates.json`。单用时配置可放根目录，改用 `--config gates.json`、`"workdir": "."`，按实际输入调整规则。

```bash
python3 "<SKILL_DIR>/scripts/gate_runner.py" --hash loops/task/spec.md
python3 "<SKILL_DIR>/scripts/gate_runner.py" --hash loops/task/facts.md
python3 "<SKILL_DIR>/scripts/gate_runner.py" --hash loops/task/gates.json
python3 "<SKILL_DIR>/scripts/gate_runner.py" --config-sha256 "<批准摘要>"
```

第二条仅在 facts 冻结后执行。有事实库时在每个示例的 files 映射中补上其已冻结摘要；无调研时只锁 spec。将示例中的摘要占位替换为对应批准值，最后两条分别在定稿批准与验收时执行。执行端不得重算当前配置摘要充当批准值。

## 代码工程

假定源码位于 src，仓库提供可导入的 tests.test_contract 及其中的实际测试。用项目真正的测试入口替换示例命令。

```json
{
  "workdir": "../..",
  "checks": [
    {
      "name": "核对用户已审规格",
      "type": "sha256_unchanged",
      "files": {
        "loops/task/spec.md": "<已批准 spec 的 SHA-256>"
      }
    },
    {
      "name": "禁止遗留调试语句",
      "type": "regex_forbidden",
      "paths": [
        "src/**/*.py"
      ],
      "pattern": "breakpoint\\(\\)|TODO"
    },
    {
      "name": "运行项目约定的接口测试",
      "type": "command",
      "cmd": "python3 -B -m unittest -v tests.test_contract",
      "timeout": 120
    }
  ]
}
```

## 长文交付

假定根目录只有 deliverable.md、loops 及默认忽略项。按真实交付清单调整 expected 和 dirs。字数示例逐个统计汉字、英文字母和数字。

```json
{
  "workdir": "../..",
  "checks": [
    {
      "name": "核对用户已审规格",
      "type": "sha256_unchanged",
      "files": {
        "loops/task/spec.md": "<已批准 spec 的 SHA-256>"
      }
    },
    {
      "name": "项目根目录文件列表精确匹配",
      "type": "exact_files",
      "dir": ".",
      "expected": [
        "deliverable.md"
      ],
      "dirs": [
        "loops"
      ]
    },
    {
      "name": "禁止套话黑话",
      "type": "regex_forbidden",
      "paths": [
        "deliverable.md"
      ],
      "pattern": "赋能|抓手|底层逻辑|综上所述|毋庸置疑"
    },
    {
      "name": "正文有效字数区间",
      "type": "command",
      "cmd": "python3 -c \"import re,pathlib,sys; t=pathlib.Path('deliverable.md').read_text(encoding='utf-8'); n=len(re.findall(r'[\\u4e00-\\u9fff0-9A-Za-z]', t)); print(f'字数={n}'); sys.exit(0 if 1500<=n<=2200 else 2)\"",
      "timeout": 30
    }
  ]
}
```

## 调研报告的汇合验收

假定最终报告为 report.md。事实库至少有三条编号事实，每条事实正文和紧随的缩进来源行都有实际内容。格式检查后，主对话逐条核实来源是否支持结论。

```json
{
  "workdir": "../..",
  "checks": [
    {
      "type": "sha256_unchanged",
      "files": {
        "loops/task/spec.md": "<已批准 spec 的 SHA-256>",
        "loops/task/facts.md": "<已冻结 facts 的 SHA-256>"
      }
    },
    {
      "name": "至少三条模板事实",
      "type": "regex_required",
      "paths": [
        "loops/task/facts.md"
      ],
      "pattern": "^- \\*\\*\\[事实[ \\t]+[1-9][0-9]*\\]\\*\\*[ \\t]+[^\\s<>][^\\r\\n]*$",
      "min_count": 3
    },
    {
      "name": "每条事实须有自己的非空来源",
      "type": "regex_forbidden",
      "paths": [
        "loops/task/facts.md"
      ],
      "pattern": "^(?!- \\*\\*\\[事实[ \\t]+[1-9][0-9]*\\]\\*\\*[ \\t]+[^\\s<>][^\\r\\n]*\\n[ \\t]+-[ \\t]+\\*\\*来源\\*\\*[：:][ \\t]*[^\\s<>][^\\r\\n]*$)[ \\t]*-[ \\t]*\\*\\*\\[事实[^\\r\\n]*"
    },
    {
      "name": "禁止出现未核实模糊词",
      "type": "regex_forbidden",
      "paths": [
        "loops/task/facts.md",
        "report.md"
      ],
      "pattern": "待查|大概|约莫|凭印象"
    },
    {
      "name": "禁止基准模板占位符未填写",
      "type": "regex_forbidden",
      "paths": [
        "loops/task/spec.md",
        "loops/task/facts.md"
      ],
      "pattern": "<待填[^>]*>|<原文引述[^>]*>|<文件路径[^>]*>"
    }
  ]
}
```

> **作用域提醒**：像 `<待填[^>]*>`、`<原文引述[^>]*>`、`<文件路径[^>]*>` 这类用于拦截“模板占位符未填写”的正则，**应仅作用于 `./loops/task/facts.md`、`./loops/task/spec.md` 等模板基准文件**，不要盲目扫描面向用户的代码 CLI 帮助文案或使用说明（例如 `USAGE.md`、`--help` 中的 `<文件路径>` 正常参数提示），以免误伤正常文档和提示文本。

## Claude Code Stop hook

仅在 N6 产物齐备并进入全量验收后启用以下配置；N0、N1、N2 的用户确认及 N5 的分项验收都需要能正常结束当前回合。钩子和批准摘要应由主对话控制。外层超时应大于所有命令总预算并留出文件核查时间，示例为 300 秒。

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "test -n \"${CLAUDE_PROJECT_DIR:-}\" && cd \"$CLAUDE_PROJECT_DIR\" || exit 2\npython3 \"<SKILL_DIR>/scripts/gate_runner.py\" --config loops/task/gates.json --config-sha256 \"<批准摘要>\" --workdir . --allow-blocked-stop loops/task/STATE.md >&2 || exit 2",
            "timeout": 300
          }
        ]
      }
    ]
  }
}
```

普通验收的 0 表示客观检查全过。钩子还可以在确认停机时返回 0，并把“交付仍未通过，停机等待用户拍板”写到标准错误；该结果不能用作放行证据。校验配置批准值后，仅接受项目的 loops/task/STATE.md：顶部阶段、对象、返工计数和具体阻塞项各一次，并与已拍板档位、对应进度表行核对。已用次数不得超过正数额度，停滞不得超过已完成轮次。对应行最后一栏单列裁决 `只读复审未通过`，与其他记录用全角分号分隔。当前对象额度用尽或连续 2 轮停滞才可释放。账本必须由主对话独占写入。规则损坏或批准记录失效时由主对话单独处理配置阻塞。
