"""Repository smoke, gate_runner, and documentation link tests."""

from __future__ import annotations

import hashlib
import json
import pathlib
import py_compile
import re
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
RUNNER = SKILLS_DIR / "harness-gate-builder" / "scripts" / "gate_runner.py"
EXPECTED_SKILLS = {
    "loop-orchestrator",
    "task-graph-planner",
    "context-state-lock",
    "harness-gate-builder",
    "skeptic-review-loop",
}


class LoopPromptRepoTest(unittest.TestCase):
    """Verify skill metadata, relative links, and gate_runner behavior."""

    def test_gate_runner_compiles_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            compiled = pathlib.Path(tmp) / "gate_runner.pyc"
            py_compile.compile(str(RUNNER), cfile=str(compiled), doraise=True)
            self.assertTrue(compiled.is_file())

    def test_skill_frontmatter_and_relative_links(self) -> None:
        found = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
        self.assertEqual(found, EXPECTED_SKILLS)

        for skill_dir in sorted(SKILLS_DIR.iterdir()):
            skill_md = skill_dir / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")
            text = skill_md.read_text(encoding="utf-8")
            m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
            self.assertIsNotNone(m, f"Missing YAML frontmatter in {skill_md}")
            fm = m.group(1)
            name_match = re.search(r"(?m)^name:\s*(\S+)\s*$", fm)
            desc_match = re.search(r"(?m)^description:\s*(.+)$", fm)
            self.assertIsNotNone(name_match, f"Missing name in {skill_md}")
            self.assertEqual(name_match.group(1), skill_dir.name)
            self.assertIsNotNone(desc_match, f"Missing description in {skill_md}")

        for md_file in REPO_ROOT.rglob("*.md"):
            text = md_file.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                path = pathlib.Path(target.partition("#")[0])
                self.assertFalse(path.is_absolute(), f"Expected relative link in {md_file}: {target}")
                resolved = (md_file.parent / path).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken link {target!r} in {md_file.relative_to(REPO_ROOT)}",
                )

    def test_domain_skill_matching_in_both_flows(self) -> None:
        planner = (SKILLS_DIR / "task-graph-planner/SKILL.md").read_text()
        ban = next(line for line in planner.splitlines() if "禁止" in line and "递归指派" in line)
        self.assertEqual(set(re.findall(r"`([\w-]+)`", ban)), EXPECTED_SKILLS)
        self.assertIn("已装 Skill 列表", planner)
        self.assertIn("严禁编造", planner)
        self.assertRegex(planner, r"必读领域 Skill[^\n]*grill-me[^\n]*确认")

        graph = (SKILLS_DIR / "task-graph-planner/references/graph-template.md").read_text()
        section = graph.split("## 2. 子任务拆解清单", 1)[1].split("\n## ", 1)[0]
        rows = [line.strip("|").split("|") for line in section.splitlines() if line.startswith("|")]
        column = [cell.strip() for cell in rows[0]].index("必读领域 Skill")
        self.assertGreater(len(rows), 2)
        for row in rows[1:]:
            self.assertEqual(len(row), len(rows[0]))
            self.assertTrue(row[column].strip())

        lock = (SKILLS_DIR / "context-state-lock/SKILL.md").read_text()
        self.assertRegex(lock, r"轻量流跳过 N1[^\n]*已装 Skill 列表[^\n]*T1[^\n]*匹配")
        self.assertRegex(lock, r"审规格[^\n]*T1 的必读领域 Skill[^\n]*确认")
        self.assertRegex(lock, r"写入[^\n]*必读领域 Skill[^\n]*T1-plan\.md")
        self.assertIn("必读领域 Skill", (REPO_ROOT / "README.md").read_text())

    def test_domain_skill_plan_and_state_templates(self) -> None:
        templates = (SKILLS_DIR / "context-state-lock/references/templates.md").read_text()
        state, plan = templates.split("## 三、", 1)[1].split("## 四、", 1)
        top = state.split("# 任务实时状态账本（STATE）", 1)[1].split("## 已拍板决策", 1)[0]
        self.assertEqual(re.findall(r"^- \*\*(.+?)\*\*：", top, re.M),
                         ["当前阶段", "当前子任务", "返工计数", "阻塞项"])
        rows = [line for line in state.splitlines() if line.startswith("|")]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(len(row.strip("|").split("|")), 6, row)
        self.assertNotIn("必读领域 Skill", state)
        self.assertRegex(plan, r"(?m)^- \*\*必读领域 Skill\*\*：.*无")
        self.assertRegex(plan, r"动手前必读[^\n]*SKILL\.md[^\n]*必需参考文件")

    def test_domain_skill_dispatch_and_review(self) -> None:
        orch = SKILLS_DIR / "loop-orchestrator"
        orchestrator = (orch / "SKILL.md").read_text()
        dispatch = orchestrator.split("## N4", 1)[1].split("## N5", 1)[0]
        checklist = (orch / "references/orchestration-checklist.md").read_text()
        for source, instructions in (("N4", dispatch), ("派发检查表", checklist)):
            with self.subTest(source=source):
                for term in ("必读领域 Skill", "点名", "SKILL.md", "必需参考文件", "关键规范",
                             "找不到或无法读取", "立即停下", "主对话", "不得静默跳过", "补发", "安装"):
                    self.assertIn(term, instructions)
        self.assertIn("必读领域 Skill", orchestrator.split("## N6", 1)[1])

        review_dir = SKILLS_DIR / "skeptic-review-loop"
        review = (review_dir / "SKILL.md").read_text()
        protocol = (review_dir / "references/review-protocol.md").read_text()
        checks, repairs = protocol.split("## 四、《定点返工清单》", 1)
        for instructions in (review, checks):
            self.assertRegex(instructions, r"漏读[^\n]*重要或致命")
            self.assertIn("必读领域 Skill", instructions)
            self.assertIn("关键规范", instructions)
        self.assertRegex(repairs, r"必读领域 Skill[^\n]*FINAL[^\n]*受影响文件[^\n]*SKILL\.md")
        self.assertIn("遵守说明", repairs)
        self.assertIn("领域规范", review.split("## 单独审核现有成品", 1)[1])

    def _run_runner(self, cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(RUNNER), *args],
            cwd=cwd,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_gate_runner_end_to_end_and_multi_error_reporting(self) -> None:
        self.assertEqual(self._run_runner(REPO_ROOT, "--help").returncode, 0)

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = pathlib.Path(tmp_str)
            self.assertEqual(self._run_runner(tmp, "--init").returncode, 0)
            self.assertEqual(self._run_runner(tmp, "--init").returncode, 2)

            (tmp / "loops/plan").mkdir(parents=True)
            (tmp / "loops/plan/T1-plan.md").write_text("# T1\n", encoding="utf-8")
            spec_file = tmp / "loops/task/spec.md"
            facts_file = tmp / "loops/task/facts.md"
            state_file = tmp / "loops/task/STATE.md"
            spec_file.write_text("# Spec\n规范确定。\n", encoding="utf-8")
            facts_file.write_text(
                "# Facts\n- **[事实 1]** 已有依据。\n  - **来源**：README.md#L1\n",
                encoding="utf-8",
            )
            state_file.write_text(
                "# 状态\n\n"
                "- **当前阶段**：`N5`\n"
                "- **当前子任务**：`T1`\n"
                "- **返工计数**：`0 / 2`（连续未减少高危问题轮次：`0`）\n"
                "- **阻塞项**：`无`\n\n"
                "## 已拍板决策\n- **运行模式**：`标准全流`\n\n"
                "## 子任务进度与返工记录\n"
                "| 阶段/子任务 | 类型 | 独立计划 | 状态 | 返工计数 | 最近校验/审核结论（轮次、回执、高危数、停滞数） |\n"
                "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
                "| `T1` | 生产 | `./loops/plan/T1-plan.md` | IN_PROGRESS | `0 / 2` | — |\n",
                encoding="utf-8",
            )

            spec_h = hashlib.sha256(spec_file.read_bytes()).hexdigest()
            facts_h = hashlib.sha256(facts_file.read_bytes()).hexdigest()
            hash_res = self._run_runner(tmp, "--hash", "loops/task/spec.md")
            self.assertEqual(hash_res.returncode, 0)
            self.assertTrue(hash_res.stdout.startswith(spec_h))

            (tmp / "USAGE.md").write_text("MUST_HAVE 正常内容。\n", encoding="utf-8")
            (tmp / "stats.py").write_text("# MUST_HAVE\nprint(1)\n", encoding="utf-8")
            (tmp / "extra.txt").write_text("x", encoding="utf-8")
            (tmp / "extra.txt").unlink()

            gates_ok = {
                "workdir": "../..",
                "checks": [
                    {
                        "name": "锁基准",
                        "type": "sha256_unchanged",
                        "files": {
                            "loops/task/spec.md": spec_h,
                            "loops/task/facts.md": facts_h,
                        },
                    },
                    {
                        "name": "文件存在",
                        "type": "file_exists",
                        "paths": ["USAGE.md", "stats.py"],
                    },
                    {
                        "name": "禁词",
                        "type": "regex_forbidden",
                        "paths": ["USAGE.md", "stats.py"],
                        "pattern": "TODO",
                    },
                    {
                        "name": "必含",
                        "type": "regex_required",
                        "paths": ["USAGE.md", "stats.py"],
                        "pattern": "MUST_HAVE",
                        "min_count": 1,
                    },
                ],
            }
            gates_path = tmp / "loops/task/gates.json"
            gates_path.write_text(json.dumps(gates_ok, ensure_ascii=False, indent=2), encoding="utf-8")
            cfg_h = hashlib.sha256(gates_path.read_bytes()).hexdigest()

            res_ok = self._run_runner(
                tmp, "--config", "loops/task/gates.json", "--config-sha256", cfg_h, "--workdir", "."
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

            # Missing --config-sha256 or wrong hash must fail closed.
            self.assertEqual(
                self._run_runner(tmp, "--config", "loops/task/gates.json", "--workdir", ".").returncode,
                2,
            )
            self.assertEqual(
                self._run_runner(
                    tmp, "--config", "loops/task/gates.json", "--config-sha256", "0" * 64, "--workdir", "."
                ).returncode,
                2,
            )

            # Multiple files failing should all be reported in one run.
            (tmp / "USAGE.md").write_text("含 TODO\n", encoding="utf-8")
            (tmp / "stats.py").write_text("# 含 TODO\n", encoding="utf-8")
            res_multi = self._run_runner(
                tmp, "--config", "loops/task/gates.json", "--config-sha256", cfg_h, "--workdir", "."
            )
            self.assertEqual(res_multi.returncode, 2)
            self.assertIn("USAGE.md 命中禁用表达式", res_multi.stderr)
            self.assertIn("stats.py 命中禁用表达式", res_multi.stderr)
            self.assertIn("USAGE.md 匹配次数不足", res_multi.stderr)
            self.assertIn("stats.py 匹配次数不足", res_multi.stderr)

            # Tampering spec.md must be blocked.
            spec_file.write_text("# Spec\n被篡改。\n", encoding="utf-8")
            self.assertEqual(
                self._run_runner(
                    tmp, "--config", "loops/task/gates.json", "--config-sha256", cfg_h, "--workdir", "."
                ).returncode,
                2,
            )
            spec_file.write_text("# Spec\n规范确定。\n", encoding="utf-8")

            # Stop hook release only when BLOCKED at limit with 只读复审未通过.
            stop_args = (
                "--config",
                "loops/task/gates.json",
                "--config-sha256",
                cfg_h,
                "--workdir",
                ".",
                "--allow-blocked-stop",
                "loops/task/STATE.md",
            )
            self.assertEqual(self._run_runner(tmp, *stop_args).returncode, 2)

            state_file.write_text(
                "# 状态\n\n"
                "- **当前阶段**：`BLOCKED`\n"
                "- **当前子任务**：`T1`\n"
                "- **返工计数**：`2 / 2`（连续未减少高危问题轮次：`0`）\n"
                "- **阻塞项**：`末轮仍未通过`\n\n"
                "## 已拍板决策\n- **运行模式**：`标准全流`\n\n"
                "## 子任务进度与返工记录\n"
                "| 阶段/子任务 | 类型 | 独立计划 | 状态 | 返工计数 | 最近校验/审核结论（轮次、回执、高危数、停滞数） |\n"
                "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
                "| `T1` | 生产 | `./loops/plan/T1-plan.md` | BLOCKED | `2 / 2` | 第2轮；已回执；高危1；停滞0；只读复审未通过 |\n",
                encoding="utf-8",
            )
            res_stop = self._run_runner(tmp, *stop_args)
            self.assertEqual(res_stop.returncode, 0, res_stop.stderr)


if __name__ == "__main__":
    unittest.main()
