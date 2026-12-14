"""基线调大的留痕校验（默认不阻断）。

为什么是"留痕"而不是"审批"：
这个仓库是单人自己推的（CODEOWNERS 只有仓库所有者）。GitHub 不承认 PR 作者的
自我批准，所以 Require review from Code Owners 在单人仓库里等于永远红——只能
管理员强制合并，规则也就不存在了。审批制需要第二个身份，这里退一步：
**把放宽记录下来、在 PR 上显示出来，但不阻断**。

真正的硬约束仍在 size_rules.py 里，这条脚本不替代它们：
- 坏东西计数超过基线 -> Size Gate 直接失败（这是主门禁）
- 无 --reason 的调大 -> --update-budget 直接拒绝
- 手改 JSON -> sha256 指纹锁报 SIZE015

本脚本负责三件事：
1. 列出本 PR 调大了哪些基线（对比 base 分支），并贴出对应理由
2. 标出"有调大但 exceptions 里没理由"的项——那说明不是走 CLI 写的，值得人看一眼
3. 尽力查询 code owner 的 APPROVED review，有就记下来；查不到就注明"仅留痕"

如果将来加了第二个审批人，把 --mode 改成 enforce，这条就会开始阻断。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

BUDGET_PATH = "backend/size_budget.json"
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def _git_show(ref: str, path: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def _loads(text: str | None) -> dict:
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def raised_items(before: dict, after: dict) -> list[dict]:
    """找出被调大的计数项。基线里没有该项时不算调大（那是门禁升级/迁移）。"""
    out: list[dict] = []
    base_counts = before.get("counts", {})
    for key, value in after.get("counts", {}).items():
        if key not in base_counts:
            continue
        if isinstance(value, int) and value > base_counts[key]:
            out.append(
                {
                    "metric": key,
                    "before": base_counts[key],
                    "after": value,
                    "delta": value - base_counts[key],
                }
            )
    return out


def floor_violations(before: dict, after: dict) -> list[dict]:
    """测试规模只允许增加：下限被调小同样是放宽，而且更隐蔽。"""
    out: list[dict] = []
    base_floors = before.get("floors", {})
    for key, value in after.get("floors", {}).items():
        if key in base_floors and value < base_floors[key]:
            out.append({"metric": key, "before": base_floors[key], "after": value})
    return out


def exception_for(exceptions: list[dict], item: dict) -> dict | None:
    for entry in exceptions:
        if not isinstance(entry, dict):
            continue
        if entry.get("metric") == item["metric"] and entry.get("after") == item["after"]:
            if str(entry.get("reason", "")).strip():
                return entry
    return None


def code_owners(root: Path) -> set[str]:
    for rel in CODEOWNERS_PATHS:
        path = root / rel
        if not path.is_file():
            continue
        owners: set[str] = set()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            for token in line.split()[1:]:
                match = re.fullmatch(r"@([\w.-]+)", token)
                if match:
                    owners.add(match.group(1).lower())
        return owners
    return set()


def approved_reviewers(repo: str, pr: str, token: str) -> set[str] | None:
    """返回已批准的人；查询失败返回 None（与"没人批"区分开）。"""
    url = f"https://api.github.com/repos/{repo}/pulls/{pr}/reviews?per_page=100"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            reviews = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return None

    # 同一个人可能先 request changes 后 approve，取每人最新一次的状态
    latest: dict[str, str] = {}
    for review in reviews:
        login = (review.get("user") or {}).get("login", "").lower()
        state = review.get("state", "")
        if not login:
            continue
        if state in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[login] = state
    return {login for login, state in latest.items() if state == "APPROVED"}


def _emit(lines: list[str]) -> None:
    """同时写到 stdout 和 job summary。summary 是 PR 页面上能看到的留痕。"""
    text = "\n".join(lines)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    try:
        path = Path(summary)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="基线调大留痕校验")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--pr", default="")
    parser.add_argument("--budget", default=BUDGET_PATH)
    parser.add_argument(
        "--mode",
        choices=("warn", "enforce"),
        default="warn",
        help="warn：只记录不阻断（默认）；enforce：需要 code owner 批准才放行",
    )
    args = parser.parse_args(argv)

    root = Path.cwd()
    budget_file = root / args.budget
    after = _loads(budget_file.read_text(encoding="utf-8") if budget_file.is_file() else "")
    before = _loads(_git_show(args.base, args.budget))

    if not before:
        _emit(["### 基线变更留痕", "", f"base 分支没有 `{args.budget}`，视为首次引入，无需留痕。"])
        return 0

    raised = raised_items(before, after)
    shrunk = floor_violations(before, after)
    exceptions = after.get("exceptions", [])

    if shrunk:
        lines = ["### ⚠️ 测试规模下限被调小", ""]
        for item in shrunk:
            lines.append(f"- `{item['metric']}`：{item['before']} → {item['after']}")
        lines += [
            "",
            "测试只允许增加，删除测试不能算作减熵。",
            "Size Gate 的 SIZE008/SIZE009 会在下一次检查时直接失败，这里先提示。",
        ]
        _emit(lines)
        return 1 if args.mode == "enforce" else 0

    if not raised:
        _emit(["### 基线变更留痕", "", "本次变更没有调大任何计数项，无需记录。"])
        return 0

    lines = ["### 基线调大记录", "", "| 指标 | 前 | 后 | 理由 |", "|---|---|---|---|"]
    unrecorded: list[dict] = []
    for item in raised:
        entry = exception_for(exceptions, item)
        if entry is None:
            unrecorded.append(item)
            reason = "**未记录（疑似绕过 --update-budget）**"
        else:
            reason = str(entry["reason"]).strip().replace("|", "\\|")
        lines.append(f"| `{item['metric']}` | {item['before']} | {item['after']} | {reason} |")

    if unrecorded:
        lines += [
            "",
            "> 无理由的调大说明基线不是走 `--update-budget --reason` 写的。"
            "手改数字即使指纹被同步刷新，也不会留下理由，人工复核时看不出发生过什么。",
        ]

    # 尽力查一次审批状态：单人仓库查不到是正常的，不要因此红
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    approvers: set[str] | None = None
    if token and repo and args.pr:
        approvers = approved_reviewers(repo, args.pr, token)

    owners = code_owners(root)
    if approvers is None:
        lines += ["", "_审批状态：未查询（本地运行或缺 token）。此项仅留痕，不阻断。_"]
    elif not approvers:
        lines += ["", "_审批状态：暂无 APPROVED review。此项仅留痕，不阻断。_"]
    else:
        names = ", ".join(f"@{name}" for name in sorted(approvers))
        hit = ", ".join(f"@{name}" for name in sorted(owners & approvers)) or "无 code owner"
        lines += ["", f"_审批状态：已批准（{names}）；其中 code owner：{hit}。_"]

    _emit(lines)

    if args.mode == "enforce":
        if unrecorded:
            print("\nenforce 模式：存在无理由的调大，拒绝放行。")
            return 1
        if not (owners & (approvers or set())):
            print("\nenforce 模式：调大基线需要 code owner 的 APPROVED review。")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
