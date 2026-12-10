"""Compare two versions of the organizing engine on a real folder. Read-only: no file is moved or renamed.

    git worktree add ..\\filo-base origin/main          (the version to compare against, once)
    python tools\\compare_scan.py "%USERPROFILE%\\Downloads" --base ..\\filo-base --out compare.md

Each side runs in its own process with a fresh, empty settings folder, so saved feedback rules
do not change the result. The report lists, per side, the scan time and the folders it would make,
then the folders only one side makes and the folders whose members changed.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def child(folder, ocr):
    """Run inside one repository: print the groups it would make as JSON."""
    from time import perf_counter
    from organizer.files import storage
    storage.HOME = Path(tempfile.mkdtemp(prefix="filo-compare-"))
    from organizer.analysis import engine
    options = {"ocr": True} if ocr else {}
    try:
        start = perf_counter()
        study = engine.analyze(folder, deep=True, folder_mode="new", **options)
    except TypeError:  # an engine without the ocr switch
        start = perf_counter()
        study = engine.analyze(folder, deep=True, folder_mode="new")
    seconds = perf_counter() - start
    groups = [dict(title=g.title, kind=g.title_kind, files=sorted(f.name for f in g.members))
              for g in study.groups if g.title_kind != "duplicate"]
    print(json.dumps(dict(seconds=round(seconds, 2), files=len(study.files), groups=groups), ensure_ascii=False))


def run(repo, folder, ocr):
    env = dict(os.environ, PYTHONPATH=str(repo), PYTHONIOENCODING="utf-8")
    result = subprocess.run([sys.executable, "-X", "utf8", __file__, "--child", folder] + (["--ocr"] if ocr else []),
                            cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise SystemExit(f"{repo}: {result.stderr.strip()[-800:]}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def report(base, new, folder):
    def keyed(side):
        return {frozenset(g["files"]): g for g in side["groups"]}
    a, b = keyed(base), keyed(new)
    grouped = lambda side: sum(len(g["files"]) for g in side["groups"])
    lines = [f"# 정리 결과 비교: {folder}", "",
             "| | 이전 | 새 버전 |", "|---|---|---|",
             f"| 파일 수 | {base['files']} | {new['files']} |",
             f"| 분석 시간(초) | {base['seconds']} | {new['seconds']} |",
             f"| 만들 폴더 수 | {len(base['groups'])} | {len(new['groups'])} |",
             f"| 폴더에 들어간 파일 수 | {grouped(base)} | {grouped(new)} |", ""]
    def section(title, items):
        lines.extend([f"## {title} ({len(items)})", ""])
        for g in items:
            shown = ", ".join(g["files"][:8]) + (f" 외 {len(g['files']) - 8}개" if len(g["files"]) > 8 else "")
            lines.append(f"- **{g['title']}** ({g['kind']}, {len(g['files'])}개): {shown}")
        lines.append("")
    section("새 버전에만 있는 폴더 (새로 묶인 것: 맞게 묶였는지 확인)", [b[k] for k in b if k not in a])
    section("이전에만 있던 폴더 (새 버전에서 풀리거나 바뀐 것)", [a[k] for k in a if k not in b])
    renamed = [dict(b[k], title=f"{a[k]['title']} → {b[k]['title']}") for k in a.keys() & b.keys()
               if a[k]["title"] != b[k]["title"]]
    section("같은 파일인데 이름만 바뀐 폴더", renamed)
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder")
    parser.add_argument("--base", type=Path, help="checkout of the version to compare against")
    parser.add_argument("--ocr", action="store_true", help="also read text in images on the new side")
    parser.add_argument("--out", type=Path, default=Path("compare.md"))
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args.folder, args.ocr)
    if args.base is None:
        parser.error("--base 에 비교할 이전 버전 폴더를 주세요 (예: git worktree add ..\\filo-base origin/main).")
    base = run(args.base.resolve(), args.folder, False)
    new = run(HERE, args.folder, args.ocr)
    args.out.write_text(report(base, new, args.folder), encoding="utf-8")
    print(f"{args.out}: 이전 {len(base['groups'])}개 → 새 버전 {len(new['groups'])}개 폴더, "
          f"분석 {base['seconds']}초 → {new['seconds']}초")


if __name__ == "__main__":
    main()
