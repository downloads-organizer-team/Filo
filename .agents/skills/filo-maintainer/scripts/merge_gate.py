"""Check a reviewed Filo PR using GitHub's current evidence. Only --merge can write."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

from github_inbox import REPOSITORY


PATH = f"repos/{REPOSITORY}"
WINDOWS_JOB = "Filo Windows tests"
WORKFLOW = ".github/workflows/filo-checks.yml"
ACTIONS_APP = 15368
GITGUARDIAN_APP = 46505
GUARDIAN_NAMES = {"gitguardian security checks", "gitguardian secret scanning", "gitguardian secrets detection"}


def command(*args):
    return subprocess.run(["gh", *args], capture_output=True, encoding="utf-8", timeout=60)


def output(*args):
    result = command(*args)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "GitHub request failed")
    return result.stdout


def api(path):
    return json.loads(output("api", "--hostname", "github.com", path))


def pages(path, key=None):
    separator = "&" if "?" in path else "?"
    data = json.loads(output("api", "--hostname", "github.com", "--paginate", "--slurp",
                             f"{path}{separator}per_page=100"))
    return [row for page in data for row in (page[key] if key else page)]


def team_approval(reviews, author, head, can_write):
    decisions = {}
    for review in sorted(reviews, key=lambda row: row["id"]):
        user = review.get("user") or {}
        login = user.get("login", "")
        if (not login or login.casefold() == author.casefold() or user.get("type") != "User"
                or review["state"] not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")):
            continue
        decisions[login.casefold()] = review
    approved = False
    for login, review in decisions.items():
        if review["state"] == "DISMISSED" or not can_write(login):
            continue
        if review["state"] == "CHANGES_REQUESTED":
            return False
        if review["commit_id"] == head:
            approved = True
    return approved


def check_results(checks, number, head, base, get_run):
    relevant = [run for run in checks if run.get("head_sha") == head]
    windows = [run for run in relevant if (run.get("app") or {}).get("id") == ACTIONS_APP
               and run["name"] == WINDOWS_JOB]
    guardian = [run for run in relevant if (run.get("app") or {}).get("id") == GITGUARDIAN_APP
                and run["name"].strip().casefold() in GUARDIAN_NAMES]
    reasons = []
    if not guardian or not all(successful(run) for run in guardian):
        reasons.append("현재 커밋에 공식 GitGuardian 비밀정보 검사 성공 결과가 필요합니다.")
    if not windows or not all(successful(run) for run in windows):
        reasons.append("현재 커밋의 Filo Windows tests 성공 결과가 필요합니다.")
        return reasons
    prefix = f"https://github.com/{REPOSITORY}/actions/runs/"
    for check in windows:
        match = re.fullmatch(re.escape(prefix) + r"(\d+)/job/\d+(?:\?[^#]*)?", check.get("details_url") or "")
        if match:
            run = get_run(match.group(1))
            correct_pr = any(pr["number"] == number and pr["base"]["sha"] == base
                             for pr in run.get("pull_requests", []))
            if not run.get("pull_requests"):
                correct_pr = run.get("display_title") == f"Filo PR {number} / {base} / {head}"
            if (run["path"] == WORKFLOW and run["event"] == "pull_request"
                    and run["head_sha"] == head and run["conclusion"] == "success" and correct_pr):
                return reasons
    reasons.append("Windows 검사에서 검토한 PR 번호와 base/head 조합을 확인할 수 없습니다.")
    return reasons


def successful(check):
    return check.get("status") == "completed" and check.get("conclusion") == "success"


def trusted_workflow_blob():
    # The coordinator loads this file from its installation, outside contributor worktrees.
    file = Path(__file__).resolve().parents[4] / WORKFLOW
    data = file.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


def required_checks(number):
    response = command("pr", "checks", str(number), "--repo", REPOSITORY, "--required",
                       "--json", "name,bucket")
    if response.returncode and "no required checks reported" in response.stderr.lower():
        return []
    if response.returncode and "no checks reported" in response.stderr.lower():
        return ["GitHub에 등록된 검사 결과 없음"]
    if not response.stdout.strip():
        raise ValueError(response.stderr.strip() or "Required-check response missing")
    rows = json.loads(response.stdout)
    if not isinstance(rows, list) or (response.returncode and not rows):
        raise ValueError("Could not establish required checks")
    return [row["name"] for row in rows if row["bucket"] != "pass"]


def gate(number, head, base):
    pull = api(f"{PATH}/pulls/{number}")
    if (pull["state"] != "open" or pull["base"]["ref"] != "main"
            or pull["head"]["sha"] != head or pull["base"]["sha"] != base):
        return ["이 PR의 상태나 기준 커밋이 변경됐습니다. 최신 변경을 다시 검토하세요."]
    reasons = []
    if pull["draft"]:
        reasons.append("초안 PR입니다.")
    if pull.get("mergeable") is not True or pull.get("mergeable_state") != "clean":
        reasons.append("GitHub가 현재 PR을 병합 가능한 상태로 확인해야 합니다.")

    def can_write(login):
        permission = api(f"{PATH}/collaborators/{quote(login, safe='')}/permission")["permission"]
        return permission in {"admin", "maintain", "write"}

    if not team_approval(pages(f"{PATH}/pulls/{number}/reviews"), pull["user"]["login"], head, can_write):
        reasons.append("작성자 이외의 쓰기 권한 있는 팀원이 현재 커밋을 승인해야 합니다.")
    checks = pages(f"{PATH}/commits/{head}/check-runs?filter=latest", "check_runs")
    reasons.extend(check_results(checks, number, head, base, lambda rid: api(f"{PATH}/actions/runs/{rid}")))
    if any((check.get("app") or {}).get("id") == ACTIONS_APP and check["name"] == WINDOWS_JOB for check in checks):
        merge_ref = pull.get("merge_commit_sha") or ""
        if not re.fullmatch("[a-f0-9]{40}", merge_ref):
            reasons.append("Windows 검사를 실행한 PR 병합 트리가 필요합니다.")
        elif api(f"{PATH}/contents/{WORKFLOW}?ref={merge_ref}")["sha"] != trusted_workflow_blob():
            reasons.append("PR의 Windows 검사 정의가 설치된 검증본과 다릅니다. 변경된 검사를 먼저 검토하세요.")
    missing = required_checks(number)
    if missing:
        reasons.append("통과를 기다리는 저장소 필수 검사 — " + ", ".join(missing))
    return reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--head", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--merge", action="store_true", help="Merge only after a fresh, successful gate")
    args = parser.parse_args()
    if args.number < 1 or not all(re.fullmatch("[a-f0-9]{40}", sha) for sha in (args.head, args.base)):
        parser.error("Supply a PR number and both full reviewed SHAs")
    reasons = gate(args.number, args.head, args.base)
    result = {"number": args.number, "head": args.head, "eligible": not reasons, "reasons": reasons}
    if args.merge and not reasons:
        latest = api(f"{PATH}/pulls/{args.number}")
        if (latest["base"]["sha"] != args.base or latest["head"]["sha"] != args.head
                or latest["state"] != "open" or latest["draft"] or latest.get("mergeable_state") != "clean"):
            raise ValueError("GitHub changed during the check. Rescan before merging")
        # The server rejects a concurrent head change. Never pass an administrator override.
        output("pr", "merge", str(args.number), "--repo", REPOSITORY, "--squash", "--match-head-commit", args.head)
        result["merged"] = api(f"{PATH}/pulls/{args.number}")["merged"]
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"Filo merge gate: {error}")
