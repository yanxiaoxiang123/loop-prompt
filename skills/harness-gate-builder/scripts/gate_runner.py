#!/usr/bin/env python3
"""Run project-local gates on POSIX. Exit 0 on success, 2 on rejection.

Only the Stop hook may return 0 for a blocked delivery. Commands run with the
caller's permissions and must be reviewed together with any scripts they invoke.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import subprocess
import sys
import tempfile


DEFAULT_CONFIG = Path("loops/task/gates.json")
LEDGER = Path("loops/task/STATE.md")
HEX = re.compile(r"[a-fA-F0-9]{64}")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
REGEX_FIELDS = {"paths", "pattern", "multiline", "allow_empty_match"}
FIELDS = {
    "file_exists": {"paths", "non_empty"},
    "exact_files": {"dir", "dirs", "expected", "ignore"},
    "sha256_unchanged": {"files"},
    "regex_forbidden": REGEX_FIELDS,
    "regex_required": REGEX_FIELDS | {"min_count", "exact_count"},
    "command": {"cmd", "timeout"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def relative(value):
    require(isinstance(value, str) and value.strip() and "\0" not in value,
            f"无效路径 {value!r}")
    path = Path(value)
    require(not path.is_absolute() and ".." not in path.parts, f"需要项目内相对路径 {value!r}")
    return path


def cli_path(value, base):
    require(isinstance(value, str) and value.strip(), "命令行路径不能为空")
    path = Path(value).expanduser()
    if path.is_absolute():
        path = path.relative_to(base)
    return relative(str(path))


@contextmanager
def directory(root, path, create=False):
    """Walk from an open directory without following any symlink."""
    fd = os.dup(root)
    try:
        for part in path.parts:
            if create:
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def entry_stat(root, path):
    with directory(root, path.parent) as parent:
        return os.stat(path.name or ".", dir_fd=parent, follow_symlinks=False)


@contextmanager
def regular(root, path):
    with directory(root, path.parent) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            require(stat.S_ISREG(os.fstat(fd).st_mode), f"需要普通文件 {path}")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                yield stream
        finally:
            os.close(fd)


def stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def snapshot(root, path, capture=False):
    digest = hashlib.sha256()
    with regular(root, path) as stream:
        before = stamp(os.fstat(stream.fileno()))
        if capture:
            data = stream.read()
            digest.update(data)
        else:
            data = None
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        require(stamp(os.fstat(stream.fileno())) == before == stamp(entry_stat(root, path)),
                f"读取期间文件发生变化 {path}")
    return digest.hexdigest(), before, data


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"配置含重复键 {key}")
        result[key] = value
    return result


def string_list(values, name):
    require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values),
            f"{name} 必须是非空字符串组成的数组")
    return values


def validate(check):
    require(isinstance(check, dict), "检查项必须是对象")
    kind = check.get("type")
    require(isinstance(kind, str) and kind in FIELDS, f"未知检查类型 {kind!r}")
    unknown = check.keys() - FIELDS[kind] - {"type", "name"}
    require(not unknown, f"{kind} 含未知字段 {sorted(unknown)}")
    if "name" in check:
        require(isinstance(check["name"], str) and check["name"].strip(), "name 必须是非空字符串")
    for key in ("multiline", "allow_empty_match", "non_empty"):
        require(key not in check or type(check[key]) is bool, f"{key} 必须是布尔值")
    if kind.startswith("regex_") or kind == "file_exists":
        paths = string_list(check.get("paths"), "paths")
        require(paths, "paths 至少需要一项")
        for raw in paths:
            require(relative(raw).parts, "paths 需要文件名")
    if kind.startswith("regex_"):
        require(isinstance(check.get("pattern"), str) and check["pattern"], "需要非空正则")
        re.compile(check["pattern"])
        for key in ("min_count", "exact_count"):
            if key in check:
                require(type(check[key]) is int and check[key] >= 0, f"{key} 必须是非负整数")
        require(not {"min_count", "exact_count"} <= check.keys(), "两种计数要求只能选一项")
    if kind == "exact_files":
        relative(check.get("dir", "."))
        entries = []
        for key, default in (("expected", None), ("dirs", []), ("ignore", [".DS_Store", ".git"])):
            for item in string_list(check.get(key, default), key):
                require(relative(item).name == item, f"{key} 只接受直接子项名称")
                entries.append(item)
        require(len(entries) == len(set(entries)), "expected、dirs、ignore 的名称必须互不重复")
    if kind == "sha256_unchanged":
        files = check.get("files")
        require(isinstance(files, dict) and files, "files 需要至少一个基准")
        for raw, digest in files.items():
            require(relative(raw).parts and isinstance(digest, str) and HEX.fullmatch(digest),
                    f"基准需要文件名及 64 位 SHA-256 {raw}")
    if kind == "command":
        require(isinstance(check.get("cmd"), str) and check["cmd"].strip(), "cmd 不能为空")
        timeout = check.get("timeout", 120)
        require(not isinstance(timeout, bool) and math.isfinite(float(timeout)) and float(timeout) > 0,
                "timeout 必须为有限正数")


def glob_files(root, parts, prefix=Path(".")):
    """Expand globs one directory descriptor at a time, including hidden files."""
    part, *tail = parts
    recursive = part == "**"
    if recursive and tail:
        yield from glob_files(root, tail, prefix)
    for name in sorted(os.listdir(root)):
        if not recursive and not fnmatch.fnmatchcase(name, part):
            continue
        path = prefix / name
        mode = os.stat(name, dir_fd=root, follow_symlinks=False).st_mode
        if stat.S_ISLNK(mode):
            if recursive and tail:
                continue  # ** never descends through links
            raise ValueError(f"通配符命中符号链接 {path}")
        if stat.S_ISDIR(mode) and (recursive or tail):
            with directory(root, Path(name)) as sub:
                yield from glob_files(sub, parts if recursive else tail, path)
        elif not tail and not stat.S_ISDIR(mode):
            require(stat.S_ISREG(mode), f"通配符命中非普通文件 {path}")
            yield path


def regex_check(root, check):
    targets = set()
    for raw in check["paths"]:
        path = relative(raw)
        if any(ch in raw for ch in "*?["):
            matches = set(glob_files(root, path.parts))
            require(matches or check.get("allow_empty_match", False), f"通配符未匹配文件 {path}")
            targets.update(matches)
        else:
            targets.add(path)
    rx = re.compile(check["pattern"], re.MULTILINE if check.get("multiline", True) else 0)
    errors = []
    for path in sorted(targets):
        try:
            with regular(root, path) as stream:
                content = stream.read().decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError as exc:
            errors.append(f"{path} 非 UTF-8 文件（{exc}）")
            continue
        except (ValueError, OSError) as exc:
            errors.append(str(exc) if isinstance(exc, ValueError) else f"{path} 读取失败（{exc}）")
            continue
        count = sum(1 for _ in rx.finditer(content))
        if check["type"] == "regex_forbidden":
            if count != 0:
                errors.append(f"{path} 命中禁用表达式 {count} 处")
        elif "exact_count" in check:
            if count != check["exact_count"]:
                errors.append(f"{path} 匹配 {count} 处，要求 {check['exact_count']}")
        elif count < check.get("min_count", 1):
            errors.append(f"{path} 匹配次数不足（{count}）")
    if errors:
        raise ValueError("；".join(errors))


def command_check(check):
    # A regular output file keeps detached pipe writers from delaying wait().
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(check["cmd"], shell=True, start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT) as proc:
            try:
                status = proc.wait(timeout=float(check.get("timeout", 120)))
            except subprocess.TimeoutExpired:
                raise ValueError("命令超时") from None
            finally:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    remaining = False
                else:
                    remaining = True
                proc.wait()
            require(not remaining, "命令退出后仍有同组后台进程，已终止")
            if status:
                size = os.fstat(output.fileno()).st_size
                output.seek(max(0, size - 2048))
                detail = output.read(2048).decode("utf-8", "replace").strip()
                raise ValueError(f"命令退出码 {status} {detail}")


def inspect_files(root, check):
    kind = check["type"]
    if kind == "file_exists":
        errors = []
        for raw in check["paths"]:
            try:
                info = entry_stat(root, relative(raw))
            except (ValueError, OSError) as exc:
                errors.append(str(exc) if isinstance(exc, ValueError) else f"{raw} 缺失或无法读取（{exc}）")
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append(f"需要普通文件 {raw}")
            elif not info.st_size and check.get("non_empty", True):
                errors.append(f"文件为空 {raw}")
        if errors:
            raise ValueError("；".join(errors))
    elif kind == "exact_files":
        with directory(root, relative(check.get("dir", "."))) as target:
            actual = set(os.listdir(target)) - set(check.get("ignore", [".DS_Store", ".git"]))
            expected = set(check["expected"]) | set(check.get("dirs", []))
            require(actual == expected,
                    f"目录清单不符，多余 {sorted(actual - expected)}，缺少 {sorted(expected - actual)}")
            for key, predicate in (("expected", stat.S_ISREG), ("dirs", stat.S_ISDIR)):
                for name in check.get(key, []):
                    require(predicate(entry_stat(target, Path(name)).st_mode), f"类型不符 {name}")
    elif kind.startswith("regex_"):
        regex_check(root, check)


def ledger_value(value):
    value = value.strip()
    if value.startswith("`") and value.endswith("`") and len(value) >= 2:
        return value[1:-1]
    return value


def fields(section, names, header=False):
    result = {}
    for line in section.splitlines():
        line = re.sub(r"^(?:-[ \t]+)?", "", line.strip())
        parts = re.split(r"[：:]", line, maxsplit=1)
        key = parts[0].strip()
        value = parts[1].strip() if len(parts) == 2 else ""
        if key.startswith("**") and key.endswith("**"):
            key = key[2:-2]
        if header and key not in names:
            require(not line or line.startswith("# "), f"账本顶部含无效字段 {key}")
        if key in names:
            require(key not in result and value, f"账本字段缺失或重复 {key}")
            result[key] = value.strip()
    require(result.keys() == names, f"账本缺少字段 {sorted(names - result.keys())}")
    return result


def blocked_at_limit(contents):
    sections = re.split(r"(?m)^ {0,3}#{2,6}[ \t]+", contents)
    header = fields(sections[0], {"当前阶段", "当前子任务", "返工计数", "阻塞项"}, header=True)
    stage = ledger_value(header["当前阶段"])
    if stage not in {"BLOCKED", "待用户拍板", "BLOCKED/待用户拍板"}:
        require(stage in {f"N{i}" for i in range(7)} | {"DONE", "N6 DONE"}, "账本阶段无效")
        return False
    task = ledger_value(header["当前子任务"])
    require(task == "FINAL" or re.fullmatch(r"T[1-9][0-9]*", task), "停机需要当前子任务或 FINAL")
    require(ledger_value(header["阻塞项"]) not in {"", "无", "—"}, "停机需要具体阻塞项")
    decisions = [s for s in sections[1:] if s.partition("\n")[0].strip().split("（")[0] == "已拍板决策"]
    require(len(decisions) == 1, "需要唯一的已拍板决策段落")
    mode = ledger_value(fields(decisions[0], {"运行模式"})["运行模式"])
    require(mode in {"标准全流", "轻量流"}, "运行模式无效")
    require(mode != "轻量流" or task in {"T1", "FINAL"}, "轻量流只允许 T1 和 FINAL")
    limit = 1 if task == "FINAL" or mode == "轻量流" else 2
    match = re.fullmatch(r"(`?)([0-9]+)[ \t]*/[ \t]*([0-9]+)\1"
                         r"(?:（连续未减少高危问题轮次：(`?)([0-9]+)\4）)?", header["返工计数"])
    require(match, "返工计数格式无效")
    used, claimed = int(match[2]), int(match[3])
    stall = int(match[5] or 0)
    require(claimed == limit and 0 <= stall <= used <= limit, "额度、已用轮数或停滞次数不一致")
    require(used == limit or stall >= 2, "当前对象尚未触发停机条件")
    tables = [s for s in sections[1:] if s.partition("\n")[0].strip() == "子任务进度与返工记录"]
    require(len(tables) == 1, "需要唯一的子任务进度表")
    rows = []
    for line in tables[0].splitlines():
        if line.strip().startswith("|"):
            cells = [ledger_value(cell) for cell in line.strip().strip("|").split("|")]
            if cells and cells[0] == task:
                rows.append(cells)
    require(len(rows) == 1 and len(rows[0]) == 6, "当前对象在进度表中必须有唯一一行")
    row = rows[0]
    require(row[3] == "BLOCKED" and re.fullmatch(fr"{used}[ \t]*/[ \t]*{limit}", row[4]),
            "当前对象的表格状态或计数与顶部不一致")
    require("只读复审未通过" in {part.strip() for part in row[5].split("；")}, "停机前须记录只读复审未通过的裁决")
    return True


def initial_config(standard, project):
    paths = ["loops/task/spec.md", "loops/task/STATE.md"] if standard else ["deliverable.md"]
    config = {"workdir": "../.." if standard else ".", "checks": [
        {"name": "核心文件必须存在且非空", "type": "file_exists", "paths": paths},
        {"name": "禁止残留占位符", "type": "regex_forbidden", "paths": paths[:1],
         "pattern": "TODO|TBD|FIXME"}]}
    if standard:
        files = {}
        for path in (Path("loops/task/spec.md"), Path("loops/task/facts.md")):
            try:
                files[str(path)] = snapshot(project, path)[0]
            except FileNotFoundError:
                if path.name == "spec.md":
                    files[str(path)] = "<填入用户批准的 spec.md 摘要>"
        config["checks"].insert(0, {"type": "sha256_unchanged", "files": files})
    return config


def run(args, project, base, config_path):
    initial_config_snapshot = snapshot(project, config_path, capture=True)
    digest, config_stamp, data = initial_config_snapshot
    approved = args.config_sha256
    standard = config_path == DEFAULT_CONFIG
    require(approved is not None, "验收需要总控保存的 --config-sha256 批准摘要")
    require(HEX.fullmatch(approved) and approved.lower() == digest, "配置与批准摘要不符")
    config = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    require(isinstance(config, dict) and not config.keys() - {"checks", "workdir"}, "配置根字段无效")
    raw = config.get("workdir", ".")
    require(isinstance(raw, str) and raw.strip(), "workdir 必须是非空路径")
    if standard:
        require(raw == "../..", "流程配置的 workdir 必须为 ../..")
    # Resolve the configured relative directory component by component. Even a
    # component cancelled by '..' must be a real directory inside the project.
    configured = Path(raw)
    if configured.is_absolute():
        configured = configured.relative_to(base)
        location = Path(".")
    else:
        location = config_path.parent
    for part in configured.parts:
        if part == "..":
            require(location.parts, "workdir 超出项目目录")
            location = location.parent
        else:
            location /= part
            with directory(project, location):
                pass
    if args.workdir is not None:
        location = cli_path(args.workdir, base)
        require(not standard or location == Path("."), "流程运行须使用项目根目录")
    checks = config.get("checks")
    require(isinstance(checks, list) and checks, "checks 必须是非空数组")
    for check in checks:
        validate(check)
    with directory(project, location) as root:
        protected_ids = {config_stamp[:2]}
        for path in {LEDGER, config_path.parent / "STATE.md"}:
            try:
                protected_ids.add(stamp(entry_stat(project, path))[:2])
            except FileNotFoundError:
                pass
        locks = {}
        for check in checks:
            if check["type"] != "sha256_unchanged":
                continue
            for raw_path, expected in check["files"].items():
                path = relative(raw_path)
                require(location / path not in {LEDGER, config_path, config_path.parent / "STATE.md"},
                        f"禁止锁定配置或活体账本 {path}")
                try:
                    identity = stamp(entry_stat(root, path))[:2]
                except FileNotFoundError:
                    identity = None  # Missing protected input is a delivery failure, not a schema error.
                require(identity not in protected_ids, f"禁止锁定配置或账本的别名 {path}")
                require(path not in locks or locks[path] == expected.lower(), f"基准摘要冲突 {path}")
                locks[path] = expected.lower()
        if standard:
            require(Path("loops/task/spec.md") in locks, "流程配置必须锁定已批准的 spec.md")
            facts = Path("loops/task/facts.md")
            try:
                entry_stat(root, facts)
            except FileNotFoundError:
                pass
            else:
                require(facts in locks, "流程配置必须补锁已冻结的 facts.md")
        if args.allow_blocked_stop is not None:
            require(standard and cli_path(args.allow_blocked_stop, base) == LEDGER,
                    "Stop hook 仅使用流程配置及 loops/task/STATE.md")
            ledger_hash, ledger_stamp, ledger = snapshot(project, LEDGER, capture=True)
            if blocked_at_limit(ledger.decode("utf-8")):
                require(snapshot(project, config_path)[:2] == (digest, config_stamp), "配置发生变化")
                require(snapshot(project, LEDGER)[:2] == (ledger_hash, ledger_stamp), "停机账本发生变化")
                print("交付仍未通过，停机等待用户拍板", file=sys.stderr)
                return 0
        initial = {}
        for path, expected in locks.items():
            actual, state, _ = snapshot(root, path)
            require(actual == expected, f"基准摘要不一致 {path}")
            initial[path] = (actual, state)
        failed = False
        # Commands can generate or update outputs. Inspect declarative gates on
        # the resulting files, irrespective of where a command appeared in JSON.
        for check in sorted(checks, key=lambda c: c["type"] != "command"):
            name = check.get("name", check["type"])
            try:
                if check["type"] == "command":
                    os.fchdir(root)
                    try:
                        command_check(check)
                    finally:
                        os.fchdir(project)
                elif check["type"] == "sha256_unchanged":
                    continue  # Report only after the final comparison.
                else:
                    inspect_files(root, check)
                print(f"[PASS] {name}")
            except (ValueError, OSError) as exc:
                print(f"[FAIL] {name} {exc}", file=sys.stderr)
                failed = True
        if standard and facts not in locks:
            try:
                entry_stat(root, facts)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("运行期间出现未锁定的 facts.md")
        for path, state in initial.items():
            require(snapshot(root, path)[:2] == state, f"只读基准在运行期间发生变化 {path}")
        require(snapshot(project, config_path)[:2] == (digest, config_stamp), "配置在运行期间发生变化")
        require(stamp(entry_stat(project, location))[:2] == stamp(os.fstat(root))[:2], "工作目录已被替换")
        for check in checks:
            if check["type"] == "sha256_unchanged":
                print(f"[PASS] {check.get('name', 'sha256_unchanged')}（首末一致）")
        if failed:
            return 2
        print(f"硬闸门全部通过：{len(checks)}/{len(checks)} 项。")
        return 0


def main():
    parser = argparse.ArgumentParser(description="从项目根目录运行门禁。通过返回 0，拦截返回 2。", allow_abbrev=False)
    parser.add_argument("--config", help=f"配置文件（默认 {DEFAULT_CONFIG}）")
    parser.add_argument("--workdir", help="覆盖运行目录，须位于当前项目内")
    parser.add_argument("--config-sha256", metavar="HEX", help="总控独立保存的批准摘要")
    parser.add_argument("--allow-blocked-stop", metavar="STATE.md", help="仅 Stop hook 使用")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--hash", metavar="FILE", help="输出项目内普通文件的 SHA-256")
    modes.add_argument("--init", action="store_true", help="独占创建示例配置")
    args = parser.parse_args()
    if args.init or args.hash is not None:
        require(args.workdir is None and args.config_sha256 is None and args.allow_blocked_stop is None,
                "--init 和 --hash 不接受运行参数")
    base = Path.cwd()
    project = os.open(".", DIR_FLAGS)
    try:
        if args.hash is not None:
            require(args.config is None, "--hash 不接受 --config")
            digest, _, _ = snapshot(project, cli_path(args.hash, base))
            print(f"{digest}  {args.hash}")
            return 0
        path = cli_path(str(DEFAULT_CONFIG) if args.config is None else args.config, base)
        if args.init:
            with directory(project, path.parent, create=True) as parent:
                data = json.dumps(initial_config(path == DEFAULT_CONFIG, project), indent=2, ensure_ascii=False)
                # Publish complete bytes without replacing a competing initializer.
                temporary = ".gate-init-" + secrets.token_hex(12)
                fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                             0o600, dir_fd=parent)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as output:
                        output.write(data + "\n")
                    os.link(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent,
                            follow_symlinks=False)
                finally:
                    os.unlink(temporary, dir_fd=parent)
            print(f"已生成示例配置 {path}")
            return 0
        return run(args, project, base, path)
    finally:
        os.close(project)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, TypeError, OverflowError, RecursionError, re.error) as exc:
        print(f"硬闸门拦截：{exc}", file=sys.stderr)
        sys.exit(2)
