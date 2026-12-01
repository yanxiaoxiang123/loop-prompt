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
            for target in re.findall(r"\[[^\]]+\]\(([^)#]+)\)", text):
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = (md_file.parent / target).resolve()
                self.assertTrue(
                    resolved.exists(),
                    f"Broken link {target!r} in {md_file.relative_to(REPO_ROOT)}",
                )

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
