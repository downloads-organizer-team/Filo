"""Read-only evaluation CLI for Filo analysis output."""
from __future__ import annotations

import argparse
from collections import Counter
import inspect
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from organizer.analysis import engine


def _tier_of(group) -> str:
    if group.title_kind == "duplicate":
        return "duplicate"
    if group.title_kind == "category":
        return "category"
    if group.title_kind == "folder" or group.destination is not None:
        return "reuse"
    return "task"


def _is_duplicate_copy(file) -> bool:
    return file.state == "중복 사본" or file.hold_reason.startswith("동일 내용")


def evaluate(roots: list[str], mode: str, folder_mode: str, min_confidence: float,
             dedupe: bool, universal: bool) -> dict:
    resolved = [str(Path(p).resolve()) for p in roots]
    kwargs = dict(roots=resolved, min_confidence=min_confidence, folder_mode=folder_mode, group_by=mode)
    params = inspect.signature(engine.analyze).parameters
    if "dedupe" in params:
        kwargs["dedupe"] = dedupe
    if "universal" in params:
        kwargs["universal"] = universal
    start = perf_counter()
    study = engine.analyze(resolved[0], False, True, **kwargs)
    elapsed = round(perf_counter() - start, 3)

    files = study.files
    total = len(files)
    dup_files = [f for f in files if _is_duplicate_copy(f)]
    other_holds = [f for f in files if f.hold_reason and not _is_duplicate_copy(f)]
    non_dup = total - len(dup_files)

    tier_counts: Counter[str] = Counter()
    tier_groups: Counter[str] = Counter()
    group_rows = []
    dest_groups = 0
    for g in sorted(study.groups, key=lambda g: (-len(g.members), g.title)):
        tier = _tier_of(g)
        tier_counts[tier] += len(g.members)
        tier_groups[tier] += 1
        if g.destination is not None:
            dest_groups += 1
        group_rows.append({
            "title": g.title,
            "kind": g.title_kind,
            "tier": tier,
            "count": len(g.members),
            "destination": str(g.destination) if g.destination else "",
            "destination_reason": g.destination_reason,
            "members": [f.name for f in g.members],
        })

    placed_non_dup = sum(
        1 for f in files if f.group is not None and f.group.title_kind != "duplicate"
    )
    ungrouped = [f for f in files if f.group is None and not _is_duplicate_copy(f)]
    ungrouped_no_hold = [f for f in ungrouped if not f.hold_reason]

    def pct(n: int, denom: int) -> float:
        return round(100.0 * n / denom, 2) if denom else 0.0

    return {
        "roots": resolved,
        "mode": mode,
        "folder_mode": folder_mode,
        "min_confidence": min_confidence,
        "dedupe": dedupe,
        "universal": universal,
        "elapsed_sec": elapsed,
        "total_files": total,
        "duplicate_copies": len(dup_files),
        "other_holds": len(other_holds),
        "non_duplicate_files": non_dup,
        "placed_non_dup": placed_non_dup,
        "coverage_pct": pct(placed_non_dup, non_dup),
        "grouped_total": sum(tier_counts.values()),
        "grouped_total_pct": pct(sum(tier_counts.values()), total),
        "tiers": {
            t: {
                "groups": tier_groups[t],
                "files": tier_counts[t],
                "pct_of_total": pct(tier_counts[t], total),
                "pct_of_non_dup": pct(tier_counts[t], non_dup),
            }
            for t in ("duplicate", "reuse", "task", "category")
        },
        "groups_with_destination": dest_groups,
        "group_count": len(study.groups),
        "ungrouped_count": len(ungrouped_no_hold),
        "ungrouped_by_ext": Counter(f.path.suffix.lower() or "<none>" for f in ungrouped_no_hold).most_common(30),
        "ungrouped_notes": Counter(f.note for f in ungrouped).most_common(20),
        "groups": group_rows,
    }


def format_text(result: dict) -> str:
    lines = [
        f"=== Filo Evaluation ({result['mode']} / folder_mode={result['folder_mode']}) ===",
        f"elapsed: {result['elapsed_sec']}s | total={result['total_files']} | "
        f"non_dup={result['non_duplicate_files']} | dup_copies={result['duplicate_copies']} | "
        f"other_holds={result['other_holds']}",
        f"placed(tiers 2-4): {result['placed_non_dup']}/{result['non_duplicate_files']} "
        f"({result['coverage_pct']}%) | groups={result['group_count']} | "
        f"with_destination={result['groups_with_destination']}",
        "tiers:",
    ]
    for tier, stats in result["tiers"].items():
        lines.append(
            f"  - {tier:9s}: groups={stats['groups']:3d} files={stats['files']:4d} "
            f"(total {stats['pct_of_total']:5.2f}% / non_dup {stats['pct_of_non_dup']:5.2f}%)"
        )
    lines.append(f"ungrouped (no hold): {result['ungrouped_count']}")
    lines.append("ungrouped_by_ext: " + ", ".join(f"{e}:{c}" for e, c in result["ungrouped_by_ext"][:20]))
    lines.append("ungrouped_notes:")
    for note, count in result["ungrouped_notes"]:
        lines.append(f"  - ({count}) {note}")
    lines.append("groups:")
    for g in result["groups"]:
        dest = f" -> {g['destination']}" if g["destination"] else ""
        lines.append(f"  [{g['tier']}/{g['kind']}] {g['title']} (n={g['count']}){dest}")
        lines.append("    " + ", ".join(g["members"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only evaluation of Filo file organization.")
    parser.add_argument("--roots", nargs="+", required=True, help="Directories to analyze.")
    parser.add_argument("--mode", choices=("related", "extension"), default="related")
    parser.add_argument("--folder-mode", choices=("new", "reuse"), default="reuse")
    parser.add_argument("--min-confidence", type=float, default=0.7)
    parser.add_argument("--no-dedupe", action="store_true")
    parser.add_argument("--universal", action="store_true", help="Enable Tier-4 universal category fallback (default OFF).")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    result = evaluate(
        args.roots,
        args.mode,
        args.folder_mode,
        args.min_confidence,
        dedupe=not args.no_dedupe,
        universal=args.universal,
    )
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
