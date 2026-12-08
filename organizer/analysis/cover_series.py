"""Site-agnostic Page-1 repeated cover header grouping for unclassified numbered documents."""
from collections import Counter, defaultdict
import os
import re
from uuid import uuid5, NAMESPACE_URL

from organizer.analysis import readers
from organizer.models import Group

MAX_COVER_BYTES = 15 * 1024 * 1024
COVER_EXTS = {"pdf", "pptx", "docx"}

HEADER_EXACT_SKIP = {
    "목차", "차례", "개요", "소개", "표지", "제목", "과제", "보고서", "발표자료", "강의자료", "수업자료",
    "table of contents", "contents", "outline", "overview", "introduction", "untitled",
    "powerpoint 프레젠테이션", "powerpoint presentation", "draft", "confidential",
}

HEADER_PREFIX_SKIP = re.compile(
    r"^(?:chapter|chap\.?|ch\.?|part|section|sec\.?|unit|week|wk|lecture|lec\.?|slide|"
    r"제?\s*\d+\s*(?:장|절|부|주차|차시|강)|[\d._/\-:\s]+$)",
    re.I,
)


def _norm_header_key(text: str) -> str:
    return re.sub(r"[\s_.\-·:]+", "", text).casefold()


def extract_page1_header(f, cache=None) -> tuple[str, str] | None:
    """Return (display_header, normalized_key) from the first meaningful top line of page 1 / slide 1."""
    try:
        if f.ext == "pdf":
            raw, _ = readers.read_pdf_cover(f, cache)
        else:
            raw = readers.office(f.path)
    except Exception:
        return None
    if not raw:
        return None

    lines = [" ".join(line.split()) for line in raw.splitlines()]
    lines = [line for line in lines if line]
    for line in lines[:3]:
        if len(line) < 2 or len(line) > 50:
            continue
        if "@" in line or "http://" in line.lower() or "https://" in line.lower():
            continue
        if line.casefold() in HEADER_EXACT_SKIP:
            continue
        if HEADER_PREFIX_SKIP.match(line):
            continue
        letters = sum(1 for ch in line if ch.isalpha())
        if letters < 2:
            continue
        norm = _norm_header_key(line)
        if len(norm) < 2:
            continue
        return line, norm
    return None


def _is_unpinned_small_group(group, rules) -> bool:
    return (
        group is not None
        and len(group.members) < 3
        and group.title_kind not in {"duplicate", "category", "extension"}
        and not any(m.index in rules.fixed for m in group.members)
    )


def _detach_small_group(f):
    old = f.group
    if old is not None and f in old.members:
        old.members.remove(f)
    f.group = None


def group_by_cover_header(study, rules, stop, status=lambda text: None):
    """Group unclassified or unpinned <3-file numbered documents sharing an identical Page-1 top header."""
    if not study.deep:
        return
    candidates = [
        f for f in study.files
        if (f.group is None or _is_unpinned_small_group(f.group, rules))
        and not f.hold_reason
        and f.index not in rules.fixed
        and f.index not in rules.hold
        and f.ext in COVER_EXTS
        and not f.offline
        and f.size <= MAX_COVER_BYTES
        and (bool(f.sequence) or f.number is not None)
    ]
    if not candidates:
        return

    # Count candidates per parent; skip lone files unless a viable existing group lives in the same parent.
    existing_by_parent = defaultdict(list)
    for g in study.groups:
        if g.title_kind in {"duplicate", "category", "extension"} or len(g.members) < 3:
            continue
        parents = {os.path.normcase(os.path.abspath(m.path.parent)) for m in g.members}
        if len(parents) == 1:
            existing_by_parent[next(iter(parents))].append(g)

    by_parent_raw = defaultdict(list)
    for f in candidates:
        p_key = os.path.normcase(os.path.abspath(f.path.parent))
        by_parent_raw[p_key].append(f)

    work = []
    for p_key, files in by_parent_raw.items():
        if len(files) >= 2 or existing_by_parent.get(p_key):
            work.extend((p_key, f) for f in files)
    if not work:
        return

    status("연번 문서 표지 제목 확인 중")
    buckets = defaultdict(list)
    for p_key, f in work:
        stop()
        header = extract_page1_header(f, study.pdf_cover_cache)
        if header:
            display_line, norm_key = header
            buckets[(p_key, norm_key)].append((display_line, f))

    if not buckets:
        return

    # Map viable existing groups in each parent by normalized title and shared literal tokens.
    existing_keys = defaultdict(list)
    for p_key, groups in existing_by_parent.items():
        for g in groups:
            keys = set()
            if g.title:
                keys.add(_norm_header_key(g.title))
            tok_counts = Counter(w for m in g.members for w in study.vectors[m.index].literal)
            need = max(2, int(0.60 * len(g.members) + 0.9999))
            for w, c in tok_counts.items():
                if c >= need:
                    keys.add(_norm_header_key(w))
            for k in keys:
                if k:
                    existing_keys[(p_key, k)].append(g)

    min_distinct_nums = 3 if study.min_confidence >= 0.85 else 2

    for (p_key, norm_key), rows in buckets.items():
        stop()
        # Case A: attach to an unambiguous existing group matching this Page-1 header.
        matching_groups = existing_keys.get((p_key, norm_key), [])
        if len(matching_groups) == 1:
            target = matching_groups[0]
            target_years = {m.year for m in target.members if m.year}
            attached = False
            for display_line, f in rows:
                if f.group is target:
                    continue
                if f.group is not None and not _is_unpinned_small_group(f.group, rules):
                    continue
                if len(target_years) == 1 and f.year and f.year not in target_years:
                    continue
                if any(not rules.allowed(f.index, m.index) for m in target.members):
                    continue
                _detach_small_group(f)
                f.group = target
                f.state = "2차 추천"
                f.note = f"문서 첫 페이지의 공통 제목 · {display_line}"
                target.members.append(f)
                attached = True
            if attached:
                continue

        # Case B: form a new series group (MIN_UNIQUE >= 3 fixed!).
        remaining = [(disp, f) for disp, f in rows if f.group is None or _is_unpinned_small_group(f.group, rules)]
        if len(remaining) < 3:
            continue
        members = [f for _, f in remaining]
        distinct_nums = {f.number for f in members if f.number is not None}
        if len(distinct_nums) < min_distinct_nums:
            continue
        years = {f.year for f in members if f.year}
        if len(years) > 1:
            continue
        if any(not rules.allowed(a.index, b.index) for idx, a in enumerate(members) for b in members[:idx]):
            continue
        title = Counter(disp for disp, _ in remaining).most_common(1)[0][0]
        gid = str(uuid5(NAMESPACE_URL, "header/" + p_key + "/" + norm_key))
        group = Group(
            gid=gid,
            title=title,
            members=members,
            title_kind="header",
            title_note=f"문서 첫 페이지의 공통 제목 · {title}",
        )
        for f in members:
            _detach_small_group(f)
            f.group = group
            f.state = "2차 추천"
            f.note = group.title_note
        study.groups.append(group)

    study.groups = [g for g in study.groups if g.members]
