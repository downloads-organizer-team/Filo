"""Tier-4 fallback: group remaining ungrouped files by universal file category per source root."""
from __future__ import annotations

from collections import defaultdict
import os
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from organizer.files.scanner import check_directory
from organizer.models import Group

SCREENSHOT_RE = re.compile(r"^(?:screenshot|screen shot|스크린샷|화면 캡처|캡처)", re.I)

IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "gif", "webp", "heic", "heif", "bmp", "svg"})

EXT_TO_CATEGORY: dict[str, str] = {}
for _cat, _exts in (
    ("설치 파일", ("exe", "msi", "msix", "appx", "appxbundle", "msixbundle")),
    ("압축 파일", ("zip", "7z", "rar", "alz", "egg", "gz", "tgz", "tar", "bz2", "xz")),
    ("동영상", ("mp4", "mov", "avi", "mkv", "wmv", "webm", "m4v")),
    ("오디오", ("mp3", "m4a", "wav", "flac", "aac", "ogg")),
    ("문서", ("pdf", "hwp", "hwpx", "doc", "docx", "odt", "rtf")),
    ("스프레드시트", ("xls", "xlsx", "csv", "tsv", "ods")),
    ("프레젠테이션", ("ppt", "pptx", "odp", "key")),
    (
        "텍스트·코드",
        (
            "txt", "md", "log", "json", "jsonl", "py", "ipynb", "js", "ts",
            "html", "htm", "css", "c", "cpp", "h", "java", "conf", "yaml",
            "yml", "xml", "sh", "bat", "ps1",
        ),
    ),
):
    for _ext in _exts:
        EXT_TO_CATEGORY[_ext] = _cat

CATEGORY_ALIASES: dict[str, frozenset[str]] = {
    "설치 파일": frozenset({"설치파일", "설치 파일", "installer", "installers", "setup", "프로그램"}),
    "압축 파일": frozenset({"압축", "압축파일", "압축 파일", "archive", "archives", "zip"}),
    "이미지": frozenset({"이미지", "사진", "image", "images", "picture", "pictures", "photo", "photos"}),
    "스크린샷": frozenset({"스크린샷", "screenshot", "screenshots", "캡처"}),
    "동영상": frozenset({"동영상", "영상", "video", "videos"}),
    "오디오": frozenset({"오디오", "음악", "음성", "audio", "music"}),
    "문서": frozenset({"문서", "document", "documents", "docs"}),
    "스프레드시트": frozenset({"스프레드시트", "엑셀", "spreadsheet", "spreadsheets"}),
    "프레젠테이션": frozenset({"프레젠테이션", "발표", "ppt", "presentation", "presentations"}),
    "텍스트·코드": frozenset({"텍스트·코드", "텍스트코드", "코드", "code", "text"}),
}


def _norm_label(name: str) -> str:
    return re.sub(r"[\s_\-·]+", "", name.strip()).casefold()


NORMALIZED_ALIASES: dict[str, frozenset[str]] = {
    cat: frozenset(_norm_label(a) for a in aliases)
    for cat, aliases in CATEGORY_ALIASES.items()
}


def classify_file(file) -> str | None:
    ext = (file.ext or file.path.suffix.lstrip(".")).lower()
    if not ext:
        return None
    if ext in IMAGE_EXTS:
        if SCREENSHOT_RE.match(file.path.stem.strip()):
            return "스크린샷"
        return "이미지"
    return EXT_TO_CATEGORY.get(ext)


def _owner_root(file_path: Path, roots: list[Path], fallback: Path) -> Path:
    for root in roots:
        if file_path.parent == root or file_path.is_relative_to(root):
            return root
    return fallback


def _existing_category_folder(root: Path, category: str) -> Path | None:
    targets = NORMALIZED_ALIASES.get(category, frozenset())
    if not targets:
        return None
    matches: list[Path] = []
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                if _norm_label(entry.name) in targets:
                    path = Path(entry.path)
                    try:
                        check_directory(path)
                        matches.append(path)
                    except OSError:
                        continue
    except OSError:
        return None
    if not matches:
        return None
    exact_norm = _norm_label(category)
    matches.sort(key=lambda p: (0 if _norm_label(p.name) == exact_norm else 1, str(p).casefold()))
    return matches[0]


def assign_universal(study, stop=lambda: None, status=lambda text: None):
    """Group remaining unclassified files into universal categories per source root."""
    status("남은 파일 종류별 정리 중")
    roots = list(study.roots or [study.root])
    blocked = set()
    if study.rules is not None:
        blocked = study.rules.fixed | study.rules.hold

    buckets: dict[tuple[Path, str], list] = defaultdict(list)
    for f in study.files:
        stop()
        if f.group is not None or f.hold_reason or f.index in blocked:
            continue
        category = classify_file(f)
        if not category:
            continue
        owner = _owner_root(f.path, roots, study.root)
        buckets[(owner, category)].append(f)

    for (root, category), members in sorted(buckets.items(), key=lambda kv: (str(kv[0][0]).casefold(), kv[0][1])):
        stop()
        gid = str(uuid5(NAMESPACE_URL, f"category/{root}/{category}"))
        note = "종류 · " + category
        destination = _existing_category_folder(root, category) if study.folder_mode == "reuse" else None
        destination_reason = ""
        if destination is not None:
            destination_reason = "종류 폴더"
            note += " · 기존 폴더 " + str(destination)
        group = Group(
            gid=gid,
            title=category,
            members=members,
            title_kind="category",
            title_note=note,
            destination=destination,
            destination_reason=destination_reason,
            new_parent=root,
        )
        for f in members:
            f.group = group
            f.state = "종류별 정리"
            f.note = "작업 묶음 근거가 없어 파일 종류로 정리합니다"
        study.groups.append(group)
