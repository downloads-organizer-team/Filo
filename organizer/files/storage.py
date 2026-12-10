from datetime import datetime
from dataclasses import dataclass, replace
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from organizer import APP_ROOT
from zipfile import ZipFile
from uuid import UUID, uuid4
from urllib.parse import quote
import ctypes
import json
import os
import re
import stat
from threading import Lock
from organizer.models import File, HistoryEvent
from organizer.files.scanner import check_directory, file_uid
from organizer.analysis.eligibility import MIN_UNIQUE, check_source, checksum, minimum_reason
from organizer.analysis.scan_progress import item_work

_DEFAULT_CHECKSUM = checksum

HOME=Path(os.environ["MOA_HOME"]) if os.environ.get("MOA_HOME") else Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"MoaFileReview"

def downloads_folder():
    """Use the current user's Windows Downloads location, including redirections."""
    if os.environ.get("MOA_DOWNLOADS"):return Path(os.environ["MOA_DOWNLOADS"]).absolute()
    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(
        UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le)
    get_path = ctypes.windll.shell32.SHGetKnownFolderPath
    get_path.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                         ctypes.POINTER(ctypes.c_wchar_p)]
    get_path.restype = ctypes.c_long
    release = ctypes.windll.ole32.CoTaskMemFree
    release.argtypes = [ctypes.c_void_p]
    release.restype = None
    result = ctypes.c_wchar_p()
    try:
        # KF_FLAG_DONT_VERIFY lets the scanner report unavailable drives in its worker.
        hr = get_path(ctypes.byref(folder_id), 0x4000, None, ctypes.byref(result))
        if hr or not result.value:
            raise OSError(f"Windows 다운로드 폴더 위치를 확인할 수 없습니다 (0x{hr & 0xffffffff:08X}).")
        return Path(result.value)
    finally:
        release(result)

def scan_options():
    for name in ("download-settings.json", "campus-session.json"):
        try:
            value=json.loads((HOME/name).read_text(encoding="utf-8"))
            if isinstance(value, dict):
                recursive=name=="download-settings.json" and value.get("recursive") is True
                return recursive,value.get("deep") is not False,value.get("course_covers") is not False
        except (OSError,ValueError):
            continue
    return False,True,True

def source_roots():
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        roots=value.get("roots") if isinstance(value,dict) else None
        if isinstance(roots,list):
            return list(dict.fromkeys(str(Path(p)) for p in roots if isinstance(p,str) and Path(p).is_absolute()))
    except (OSError,ValueError):pass
    return [str(downloads_folder().absolute())]


def organization_options():
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        return validate_criteria(value.get("minConfidence",.7),value.get("folderMode","reuse"))
    except (OSError,ValueError,AttributeError):
        return .7,"reuse"


def validate_criteria(minimum,mode):
    if type(minimum) not in (int,float) or minimum not in [i/10 for i in range(11)]:
        raise ValueError("최소 신뢰도는 0부터 1까지 0.1 단위로 선택하세요.")
    if mode not in ("new","reuse"):
        raise ValueError("기존 폴더 활용 방식을 선택하세요.")
    return minimum,mode


def validate_roots(roots):
    if not isinstance(roots,list) or any(not isinstance(p,str) for p in roots):
        raise ValueError("원본 폴더 목록을 확인하세요.")
    result=[]
    keys=set()
    for value in roots:
        path=check_directory(Path(value))
        key=os.path.normcase(str(path))
        if key not in keys:result.append(str(path));keys.add(key)
    return result


def grouping_option():
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        return "extension" if value.get("groupBy")=="extension" else "related"
    except (OSError,ValueError,AttributeError):
        return "related"


def validate_dedupe(dedupe, method):
    if not isinstance(dedupe, bool):
        raise ValueError("중복 파일 정리 옵션을 확인하세요.")
    if method not in ("trash", "delete"):
        raise ValueError("중복 파일 처리 방식은 휴지통 이동 또는 영구 삭제 중에서 선택하세요.")
    return dedupe, method


def dedupe_options():
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        if isinstance(value, dict):
            return validate_dedupe(value.get("dedupe") is not False, value.get("dedupeMethod", "trash"))
    except (OSError,ValueError,AttributeError):
        pass
    return True, "trash"


SETTINGS_VERSION = 2

def universal_option():
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        if isinstance(value, dict):
            if value.get("settingsVersion", 1) < SETTINGS_VERSION:
                return False
            return value.get("universal") is True
    except (OSError,ValueError,AttributeError):
        pass
    return False


# Photos, file-content names, name patterns and HWP text always run; they need no extra download.
# Only the two costly analyses stay optional and start switched off.
FEATURES={"semantic":False,"ocr":False}


def feature_options():
    """Optional analyses: PC 안 AI 모델(선택 팩), 이미지 속 글자 읽기(OCR)."""
    try:
        value=json.loads((HOME/"download-settings.json").read_text(encoding="utf-8"))
        if not isinstance(value,dict):value={}
    except (OSError,ValueError):
        value={}
    return {key:(value.get(key) is True if not default else value.get(key) is not False)
            for key,default in FEATURES.items()}


def remember_options(recursive,deep,course_covers=True,roots=None,minimum=None,mode=None,group_by=None,
                     dedupe=None,dedupe_method=None,universal=None,features=None):
    old_min,old_mode=organization_options()
    old_dedupe,old_method=dedupe_options()
    old_universal=universal_option()
    try:
        HOME.mkdir(parents=True,exist_ok=True)
        save(HOME/"download-settings.json",dict(settingsVersion=SETTINGS_VERSION,
                                               recursive=recursive,deep=deep,course_covers=course_covers,
                                               roots=source_roots() if roots is None else list(map(str,roots)),
                                               minConfidence=old_min if minimum is None else minimum,
                                               folderMode=old_mode if mode is None else mode,
                                               groupBy=group_by or grouping_option(),
                                               dedupe=old_dedupe if dedupe is None else dedupe,
                                               dedupeMethod=old_method if dedupe_method is None else dedupe_method,
                                               universal=old_universal if universal is None else universal,
                                               **{**feature_options(),**(features or {})}))
    except OSError:pass

def sample():
    root=HOME/"Samples"/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6])
    root.mkdir(parents=True)
    with ZipFile(APP_ROOT / "demo.zip") as z:
        for i in z.infolist():
            p=root/i.filename
            p.resolve().relative_to(root.resolve())
            p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read(i))
            day=12
            if os.name=="nt" and p.suffix.lower() in (".pdf",".pptx"):
                try:
                    with open(str(p)+":Zone.Identifier","w",encoding="utf-8") as ads:
                        ads.write("[ZoneTransfer]\nZoneId=3\nHostUrl=https://campus.example/downloads/"+quote(p.name)+"\n")
                except OSError:pass
            stamp=datetime(2026,3,day,10).timestamp();os.utime(p,(stamp,stamp))
    return root

def save(p,batch):
    temp=p.with_name(p.name+"."+uuid4().hex+".tmp")
    try:
        with temp.open("x",encoding="utf-8") as f:
            json.dump(batch,f,ensure_ascii=False,indent=1);f.flush();os.fsync(f.fileno())
        os.replace(temp,p)
    finally:temp.unlink(missing_ok=True)


def wal_path(log: Path) -> Path:
    return log.with_suffix(".wal")


def replay_wal(log: Path, rows: list[dict]) -> bool:
    wal = wal_path(log)
    if not wal.is_file():
        return False
    try:
        with wal.open("r", encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    break  # Ignore a torn trailing line from an unexpected shutdown.
                idx = entry.get("i")
                updates = entry.get("u")
                if isinstance(idx, int) and 0 <= idx < len(rows) and isinstance(updates, dict):
                    rows[idx].update(updates)
    except OSError:
        return False
    return True


class BatchJournal:
    """Append-only WAL flushed to OS kernel per transition, compacted with 1 fsync on commit."""

    def __init__(self, log: Path, rows: list[dict]):
        self.log = log
        self.rows = rows
        self._wal = wal_path(log)
        self._fp = self._wal.open("a", encoding="utf-8")

    def record(self, index: int, **updates):
        self.rows[index].update(updates)
        if self._fp is not None:
            self._fp.write(json.dumps({"i": index, "u": updates}, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._fp.flush()

    def close(self):
        if self._fp is not None:
            try:
                self._fp.close()
            finally:
                self._fp = None

    def commit(self):
        self.close()
        save(self.log, self.rows)
        self._wal.unlink(missing_ok=True)

def relocate(src,dst):
    # On Windows MoveFileEx without REPLACE_EXISTING refuses a competing destination.
    if os.name=="nt":
        native=ctypes.WinDLL("kernel32",use_last_error=True).MoveFileExW
        native.argtypes=[ctypes.c_wchar_p,ctypes.c_wchar_p,ctypes.c_uint];native.restype=ctypes.c_int
        if not native(str(src),str(dst),2):raise ctypes.WinError(ctypes.get_last_error())
        if src.exists():raise OSError("원본을 제거할 수 없어 두 위치를 확인해야 합니다.")
    else:
        os.link(src,dst);src.unlink()

FO_DELETE = 3
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400
DRIVE_FIXED = 3


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("wFunc", ctypes.c_uint),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", ctypes.c_int),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_void_p),
    ]


def is_fixed_drive(path: Path) -> bool:
    if os.name != "nt":
        return False
    drive = os.path.splitdrive(os.path.abspath(str(path)))[0]
    if not drive:
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == DRIVE_FIXED


def send_to_trash(path: Path):
    if not is_fixed_drive(path):
        raise OSError("휴지통을 쓸 수 없는 드라이브입니다.")
    abs_path = os.path.abspath(str(path))
    buf = ctypes.create_unicode_buffer(abs_path + "\0")
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = ctypes.addressof(buf)
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op.fAnyOperationsAborted = 0
    op.hNameMappings = None
    op.lpszProgressTitle = None
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0 or op.fAnyOperationsAborted or os.path.lexists(abs_path):
        raise OSError(f"휴지통으로 이동하지 못했습니다 (오류 코드 {res}).")


@dataclass(frozen=True)
class FolderMove:
    file: File
    target: Path
    skip: str = ""
    roots: tuple[Path,...] = ()
    destination: Path | None = None
    mode: str = "new"
    destination_id: tuple[int,int] | None = None
    digest: str = ""
    representative: File | None = None


def folder_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:100].rstrip(" .") or "그룹"
    device = name.split(".", 1)[0].rstrip().upper()
    if re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", device):
        name = "_" + name
    return name


def _check_regular_entry_path(path: Path, parent_verified: bool) -> bool:
    if not path.is_absolute():
        return False
    if parent_verified and path.name not in ("", ".", ".."):
        try:
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False
    return path.resolve() == path


def check_group_paths(root, source, target, roots=None, mode="new", *, verified=None):
    root=check_directory(root, verified)
    roots=tuple(map(Path,roots)) if roots else (root,)
    for source_root in roots:check_directory(source_root, verified)
    check_directory(source.parent, verified)
    src_parent_ok = verified is not None and os.path.normcase(str(source.parent)) in verified
    tgt_parent_ok = verified is not None and (
        os.path.normcase(str(target.parent)) in verified
        or (mode == "new" and os.path.normcase(str(target.parent.parent)) in verified)
    )
    if (not source.is_absolute() or not target.is_absolute()
            or not any(source.is_relative_to(p) and source!=p for p in roots)
            or not _check_regular_entry_path(source, src_parent_ok)
            or not _check_regular_entry_path(target.parent, tgt_parent_ok)
            or (target.parent.parent!=root if mode=="new" else target.parent!=root)):
        raise OSError("다운로드 안의 원래 경로를 확인할 수 없습니다.")
    if os.path.lexists(target.parent):
        info = target.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("그룹 폴더 위치에 파일 또는 연결 경로가 있습니다.")


def plan_group_folders(study, selected=None, destination=None, mode="new", *, file_ids=None, progress=None):
    if mode not in ("new","existing","reuse"):raise ValueError("대상 폴더 방식을 확인하세요.")
    if mode=="existing" and destination is None:raise ValueError("대상 폴더를 선택하세요.")
    verified = set()
    explicit_destination = check_directory(Path(destination), verified) if destination is not None else None
    default_destination = explicit_destination or check_directory(study.root, verified)
    roots=tuple(study.roots or [study.root])
    plan = []
    names_by_parent = defaultdict(set)
    reserved = set()
    if progress:
        total = sum(1 for g in study.groups if selected is None or g is selected
                    for f in g.members if file_ids is None or f.index in file_ids)
        progress(0, total)
    planned_deletions = {
        f.path
        for g in study.groups
        if g.title_kind == "duplicate" and (selected is None or g is selected)
        for f in g.members
        if file_ids is None or f.index in file_ids
    }
    for group in sorted(study.groups, key=lambda g: (g.title.casefold(), g.gid)):
        if group.title_kind == "duplicate":
            if selected is not None and group is not selected:
                continue
            members = [f for f in group.members if file_ids is None or f.index in file_ids]
            if not members:
                continue
            delete_mode = study.dedupe_method
            for file in sorted(members, key=lambda f: str(f.path).casefold()):
                rep = file.duplicate_of
                target = rep.path if rep is not None else file.path
                skip = ""
                if rep is None:
                    skip = "대표 파일을 확인할 수 없습니다."
                elif rep.path in planned_deletions:
                    skip = "대표 파일이 삭제 대상에 포함되어 있습니다."
                else:
                    try:
                        for source_root in roots:
                            check_directory(source_root, verified)
                        check_directory(file.path.parent, verified)
                        if not any(file.path.is_relative_to(p) and file.path != p for p in roots) or not _check_regular_entry_path(file.path, True):
                            raise OSError("원본 폴더 안의 원래 경로를 확인할 수 없습니다.")
                        check_source(file)
                        check_source(rep)
                    except (OSError, RuntimeError) as error:
                        skip = str(error)
                plan.append(FolderMove(file, target, skip, roots, None, delete_mode, None, file.digest, rep))
                if progress:
                    progress(len(plan), total)
            continue
        reuse=group.destination if mode=="reuse" else None
        move_mode="existing" if reuse or mode=="existing" else "new"
        if move_mode=="existing":
            parent=reuse or default_destination
        else:
            parent=explicit_destination if explicit_destination is not None else (group.new_parent or default_destination)
        parent_key=os.path.normcase(str(parent))
        names=names_by_parent[parent_key]
        base = folder_name(group.title)
        name = base
        suffix = 2
        while name.casefold() in names or (mode!="existing" and os.path.lexists(parent/name)):
            name = f"{base} ({suffix})"
            suffix += 1
        names.add(name.casefold())
        if selected is not None and group is not selected:
            continue
        members=[f for f in group.members if file_ids is None or f.index in file_ids]
        if not members:
            continue
        folder_id=None
        parent_error=""
        if move_mode=="existing":
            try:
                info=check_directory(parent, verified).stat()
                folder_id=(info.st_dev,info.st_ino)
            except OSError as error:
                parent_error=str(error)
        for file in sorted(members, key=lambda f: str(f.path).casefold()):
            target = parent / name / file.name if move_mode=="new" else parent / file.name
            skip = ""
            try:
                if parent_error or file.hold_reason:raise OSError(parent_error or file.hold_reason)
                check_source(file)
                check_group_paths(parent, file.path, target, roots, move_mode, verified=verified)
                if target == file.path:
                    skip = "이미 정리됨"
                elif os.path.lexists(target) or target in reserved:
                    skip = "같은 이름의 파일이 있습니다"
                else:
                    reserved.add(target)
            except (OSError, RuntimeError) as error:
                skip = str(error)
            plan.append(FolderMove(file, target, skip, roots, parent, move_mode, folder_id))
            if progress:
                progress(len(plan), total)
    return apply_minimum(plan)


def apply_minimum(plan):
    counts = Counter(p.target.parent for p in plan if p.mode == "new" and not p.skip)
    return [replace(p,skip=minimum_reason(counts[p.target.parent]))
            if p.mode=="new" and not p.skip and counts[p.target.parent]<MIN_UNIQUE else p for p in plan]


def _plan_item_work(item, *, hash_reads: int = 1, io_ops: int = 1) -> int:
    if item.skip:
        return item_work(0, hash_reads=0, io_ops=1)
    size = item.file.size
    if item.mode in ("trash", "delete") and item.representative is not None:
        size += item.representative.size
    return item_work(size, hash_reads=hash_reads, io_ops=io_ops)


def _parallel_hashes(entries, *, check=None, on_progress=None):
    """Hash unique (path, size, work) entries across up to 4 worker threads."""
    results = {}
    errors = {}
    if not entries:
        return results, errors
    lock = Lock()
    done_work = 0
    done_files = 0
    total_work = sum(w for _, _, w in entries)
    total_files = len(entries)

    def _run_one(path, size, work):
        nonlocal done_work, done_files
        if check:
            check()
        reported = 0

        def on_chunk(n):
            nonlocal done_work, reported
            if check:
                check()
            step = min(n, max(0, (work - 1) - reported))
            if step > 0:
                reported += step
                if on_progress:
                    with lock:
                        done_work = min(total_work, done_work + step)
                        on_progress(done_work, total_work, done_files, total_files)

        try:
            digest = checksum(path, on_chunk) if (check or on_progress) and size > 1024 * 1024 else checksum(path)
            return digest, None
        except InterruptedError:
            raise
        except OSError as error:
            return None, error
        finally:
            rem = work - reported
            with lock:
                done_work = min(total_work, done_work + max(0, rem))
                done_files += 1
                if on_progress:
                    on_progress(done_work, total_work, done_files, total_files)

    workers = min(4, os.cpu_count() or 2)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {pool.submit(_run_one, p, s, w): p for p, s, w in entries}
        for fut in as_completed(future_map):
            path = future_map[fut]
            try:
                digest, err = fut.result()
                if err is not None:
                    errors[path] = err
                else:
                    results[path] = digest
            except InterruptedError:
                for pending_f in future_map:
                    pending_f.cancel()
                raise
    return results, errors


def confirm_plan(plan, *, check=None, progress=None, verify_bytes: bool = False):
    """Recheck paths, metadata (and optionally byte hashes), and the folder threshold."""
    result = []
    seen = set()
    reserved = set()
    verified = set()
    planned_deletions = {item.file.path for item in plan if item.mode in ("trash", "delete") and not item.skip}
    works = [_plan_item_work(item, hash_reads=1 if verify_bytes else 0, io_ops=1) for item in plan]
    total_work = sum(works)
    total_files = len(plan)
    done_work = 0
    if progress:
        progress(0, total_work, 0, total_files, force=True)

    pre_hashes = {}
    pre_errors = {}
    use_parallel = verify_bytes and len(plan) >= 8 and checksum is _DEFAULT_CHECKSUM
    if use_parallel:
        unique_targets = {}
        for item, work in zip(plan, works):
            if item.skip:
                continue
            unique_targets.setdefault(item.file.path, (item.file.size, work))
            if item.mode in ("trash", "delete") and item.representative is not None:
                unique_targets.setdefault(item.representative.path, (item.representative.size, item_work(item.representative.size, hash_reads=1, io_ops=1)))
        entries = [(p, s, w) for p, (s, w) in unique_targets.items()]
        pre_hashes, pre_errors = _parallel_hashes(entries, check=check, on_progress=progress)

    for idx, (item, work) in enumerate(zip(plan, works)):
        if check:
            check()
        read_bytes = 0

        def on_chunk(size):
            nonlocal read_bytes
            if check:
                check()
            read_bytes += size
            if progress:
                progress(done_work + min(read_bytes, max(0, work - 1)), total_work, idx, total_files)

        def hash_file(path, size):
            if path in pre_errors:
                raise pre_errors[path]
            if path in pre_hashes:
                return pre_hashes[path]
            if (check or progress) and size > 1024 * 1024:
                return checksum(path, on_chunk)
            return checksum(path)

        if not item.skip:
            if item.mode in ("trash", "delete"):
                try:
                    rep = item.representative
                    if rep is None or not os.path.lexists(rep.path):
                        raise OSError("대표 파일이 없어 중복 정리를 건너뜁니다.")
                    if rep.path in planned_deletions:
                        raise OSError("대표 파일이 삭제 대상에 포함되어 있습니다.")
                    if item.mode == "trash" and not is_fixed_drive(item.file.path):
                        raise OSError("휴지통을 쓸 수 없는 드라이브입니다.")
                    check_source(item.file)
                    check_source(rep)
                    if verify_bytes:
                        digest = hash_file(item.file.path, item.file.size)
                        rep_digest = hash_file(rep.path, rep.size)
                        check_source(item.file)
                        check_source(rep)
                        if not item.file.digest or digest != rep_digest or digest != item.file.digest:
                            raise OSError("분석 후 파일 내용이 바뀌었습니다.")
                        item = replace(item, digest=digest)
                    elif not item.file.digest:
                        raise OSError("분석 후 파일 내용이 바뀌었습니다.")
                except InterruptedError:
                    raise
                except (OSError, RuntimeError) as error:
                    item = replace(item, skip=str(error))
            else:
                try:
                    if item.destination:
                        check_group_paths(item.destination,item.file.path,item.target,item.roots,item.mode,verified=verified)
                    if os.path.lexists(item.target) or item.target in reserved:
                        raise OSError("목적지에 같은 이름이 있습니다.")
                    check_source(item.file)
                    if verify_bytes:
                        digest = hash_file(item.file.path, item.file.size)
                        check_source(item.file)
                        if item.file.digest and digest != item.file.digest:
                            raise OSError("분석 후 파일 내용이 바뀌었습니다.")
                        if digest in seen:
                            raise OSError("동일 내용의 사본")
                        seen.add(digest)
                        item = replace(item,digest=digest)
                    reserved.add(item.target)
                except InterruptedError:
                    raise
                except OSError as error:
                    item = replace(item,skip=str(error))
        result.append(item)
        done_work += work
        if progress and not use_parallel:
            progress(done_work, total_work, idx + 1, total_files)
    if progress and use_parallel:
        progress(total_work, total_work, total_files, total_files, force=True)
    return apply_minimum(result)


def move(items,dest):
    return move_files(FolderMove(f,Path(dest)/f.name,mode="existing") for f in items)


@contextmanager
def history_lock():
    # The OS releases the lock on process exit, including a crash during a rename.
    directory = HOME / "History"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield directory
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def file_identity(directory, verified=None):
    info = check_directory(directory, verified).stat()
    return [info.st_dev,info.st_ino]


def validate_destination(row, created=None, *, verified=None):
    if not row.get("group_root"):
        return
    root = Path(row["group_root"])
    src, dst = Path(row["src"]), Path(row["dst"])
    check_group_paths(root,src,dst,row.get("source_roots"),row.get("destination_mode","new"),verified=verified)
    expected = created or row.get("destination_id")
    if expected and file_identity(dst.parent, verified) != expected:
        raise OSError("대상 폴더가 바뀌었습니다.")


def move_files(
    plan,
    group_root=None,
    *,
    check=None,
    is_cancelled=None,
    reporter=None,
    return_details=False,
    kind="organize",
):
    with history_lock() as directory:
        recover_locked(directory)
        return execute_moves(
            list(plan),
            group_root,
            directory,
            check=check,
            is_cancelled=is_cancelled,
            reporter=reporter,
            return_details=return_details,
            kind=kind,
        )


def _check_moved_representative(rep_path: Path, expected_uid: str):
    info = rep_path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or file_uid(rep_path, info) != expected_uid
    ):
        raise OSError("대표 파일이 변경되어 중복 정리를 건너뜁니다.")


def execute_moves(
    plan,
    group_root,
    directory,
    *,
    check=None,
    is_cancelled=None,
    reporter=None,
    return_details=False,
    kind="organize",
):
    def cancelled() -> bool:
        return bool(is_cancelled and is_cancelled())

    def check_cancel():
        if cancelled():
            raise InterruptedError("작업을 취소했습니다.")
        if check:
            check()

    rows = []
    reserved = set()
    seen = set()
    verified = set()
    planned_deletions = {item.file.path for item in plan if item.mode in ("trash", "delete") and not item.skip}

    check_works = [_plan_item_work(item, hash_reads=1, io_ops=1) for item in plan]
    total_check_work = sum(check_works)
    total_plan = len(plan)
    if reporter and total_plan:
        reporter.start("이동할 파일 상태 확인 중", total_check_work, total_plan, phase="execute", cancelable=True)

    done_check = 0
    try:
        pre_hashes = {}
        pre_errors = {}
        use_parallel = total_plan >= 8 and checksum is _DEFAULT_CHECKSUM
        if use_parallel:
            unique_targets = {}
            for item, work in zip(plan, check_works):
                if item.skip:
                    continue
                unique_targets.setdefault(item.file.path, (item.file.size, work))
                if item.mode in ("trash", "delete") and item.representative is not None:
                    unique_targets.setdefault(
                        item.representative.path,
                        (item.representative.size, item_work(item.representative.size, hash_reads=1, io_ops=1)),
                    )
            entries = [(p, s, w) for p, (s, w) in unique_targets.items()]
            pre_hashes, pre_errors = _parallel_hashes(
                entries,
                check=check_cancel,
                on_progress=reporter.update if reporter else None,
            )

        for idx, (item, work) in enumerate(zip(plan, check_works)):
            check_cancel()
            f, target = item.file, item.target
            read_bytes = 0

            def on_check_chunk(size):
                nonlocal read_bytes
                check_cancel()
                read_bytes += size
                if reporter:
                    reporter.update(done_check + min(read_bytes, max(0, work - 1)), total_check_work, idx, total_plan)

            def hash_for_check(path, size):
                if path in pre_errors:
                    raise pre_errors[path]
                if path in pre_hashes:
                    return pre_hashes[path]
                if (is_cancelled or check or reporter) and size > 1024 * 1024:
                    return checksum(path, on_check_chunk)
                return checksum(path)

            if item.mode in ("trash", "delete"):
                rep = item.representative
                row = dict(src=str(f.path),dst=str(target),uid=f.uid,size=f.size,mtime_ns=f.mtime_ns,
                           destination_mode=item.mode,operation=item.mode,
                           representative=str(rep.path) if rep is not None else str(target),
                           status="planned",sha="")
                rows.append(row)
                try:
                    if item.skip:
                        raise OSError(item.skip)
                    if rep is None or not os.path.lexists(rep.path):
                        raise OSError("대표 파일이 없어 중복 정리를 건너뜁니다.")
                    if rep.path in planned_deletions:
                        raise OSError("대표 파일이 삭제 대상에 포함되어 있습니다.")
                    if item.mode == "trash" and not is_fixed_drive(f.path):
                        raise OSError("휴지통을 쓸 수 없는 드라이브입니다.")
                    check_source(f)
                    check_source(rep)
                    row["sha"] = hash_for_check(f.path, f.size)
                    rep_sha = hash_for_check(rep.path, rep.size)
                    expected = item.digest or f.digest
                    if not expected or row["sha"] != rep_sha or row["sha"] != expected:
                        raise OSError("미리보기 후 파일 내용이 바뀌었습니다.")
                except InterruptedError:
                    raise
                except (OSError, RuntimeError) as error:
                    row.update(status="skipped",reason=str(error))
                done_check += work
                if reporter and not use_parallel:
                    reporter.update(done_check, total_check_work, idx + 1, total_plan)
                continue
            root = item.destination or group_root
            row = dict(src=str(f.path),dst=str(target),uid=f.uid,size=f.size,mtime_ns=f.mtime_ns,
                       destination_mode=item.mode,status="planned",sha="")
            rows.append(row)
            if root:
                row.update(group_root=str(root),source_roots=list(map(str,item.roots or [root])))
            if item.destination_id:
                row["destination_id"] = list(item.destination_id)
            try:
                if item.skip:
                    raise OSError(item.skip)
                validate_destination(row, verified=verified)
                if item.mode == "new" and os.path.lexists(target.parent):
                    raise OSError("미리보기 후 새 폴더 위치가 사용 중입니다.")
                check_source(f)
                if os.path.lexists(target) or target in reserved:
                    raise OSError("목적지에 같은 이름이 있습니다.")
                row["sha"] = hash_for_check(f.path, f.size)
                if (item.digest or f.digest) and row["sha"] != (item.digest or f.digest):
                    raise OSError("미리보기 후 파일 내용이 바뀌었습니다.")
                if row["sha"] in seen:
                    raise OSError("동일 내용의 사본")
                seen.add(row["sha"])
                reserved.add(target)
            except InterruptedError:
                raise
            except (OSError, RuntimeError) as error:
                row.update(status="skipped",reason=str(error))
            done_check += work
            if reporter and not use_parallel:
                reporter.update(done_check, total_check_work, idx + 1, total_plan)
        if reporter and use_parallel:
            reporter.update(total_check_work, total_check_work, total_plan, total_plan, force=True)
    except InterruptedError:
        if return_details:
            return build_execution_result([], kind=kind, cancelled=True, unprocessed_count=total_plan)
        return ["작업 취소   이동된 파일 없이 작업을 취소했습니다."]

    grouped = new_folder_rows(rows)
    for members in grouped.values():
        ready = [r for r in members if r["status"]=="planned"]
        if len(ready) < MIN_UNIQUE:
            for r in ready:
                r.update(status="skipped",reason=minimum_reason(len(ready)))

    if not rows:
        return build_execution_result([], kind=kind, cancelled=False) if return_details else []
    log = directory / (datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+uuid4().hex[:6]+".json")
    rows[0]["transaction"] = "moving"
    save(log,rows)

    journal = BatchJournal(log, rows)
    try:
        # Phase 2: Perform file moves BEFORE duplicate deletions so cancelling mid-move never
        # prematurely trashes or deletes duplicate files.
        move_pairs = [
            (row_idx, row, item)
            for row_idx, (row, item) in enumerate(zip(rows, plan))
            if item.mode not in ("trash", "delete") and row["status"] == "planned"
        ]
        move_works = [item_work(0, hash_reads=0, io_ops=1) for _, _, _ in move_pairs]
        total_move_work = sum(move_works)
        total_move_files = len(move_pairs)
        if reporter and total_move_files:
            reporter.start("파일 이동 중", total_move_work, total_move_files, phase="execute", cancelable=True)

        created = {}
        moved_rows = []
        moved_targets = {}
        moved_uids = {}
        cancelled_flag = False
        done_move = 0

        for idx, ((row_idx, row, item), work) in enumerate(zip(move_pairs, move_works)):
            if cancelled():
                cancelled_flag = True
                break
            src, dst = item.file.path, item.target
            try:
                validate_destination(row, created.get(dst.parent), verified=verified)
                check_source(item.file)
                if cancelled():
                    cancelled_flag = True
                    break
                updates = {}
                if item.mode == "new" and dst.parent not in created:
                    dst.parent.mkdir()
                    created[dst.parent] = file_identity(dst.parent, verified)
                    updates["created_dir"] = created[dst.parent]
                if dst.parent in created:
                    updates["destination_id"] = created[dst.parent]
                if updates:
                    row.update(updates)
                validate_destination(row, created.get(dst.parent), verified=verified)
                updates["status"] = "moving"
                journal.record(row_idx, **updates)
                relocate(src, dst)
                dst_uid = file_uid(dst, dst.lstat())
                journal.record(row_idx, status="moved", dst_uid=dst_uid)
                moved_rows.append((row_idx, row))
                moved_targets[src] = dst
                moved_uids[src] = dst_uid
            except InterruptedError:
                cancelled_flag = True
                break
            except (OSError, RuntimeError) as error:
                if row["status"] == "moving":
                    reconcile(row)
                if row["status"] != "moved":
                    journal.record(row_idx, status="skipped", reason=str(error))
                else:
                    journal.record(row_idx, status=row["status"], reason=row.get("reason", ""))
            done_move += work
            if reporter:
                reporter.update(done_move, total_move_work, idx + 1, total_move_files)

        # Phase 3: Process duplicate trash/delete AFTER moves succeed, resolving any moved representative.
        dup_pairs = [
            (row_idx, row, item)
            for row_idx, (row, item) in enumerate(zip(rows, plan))
            if item.mode in ("trash", "delete") and row["status"] == "planned"
        ]
        if not cancelled_flag and dup_pairs:
            dup_works = [item_work(0, hash_reads=0, io_ops=2) for _, _, _ in dup_pairs]
            total_dup_work = sum(dup_works)
            total_dup_files = len(dup_pairs)
            if reporter:
                reporter.start("중복 파일 정리 중", total_dup_work, total_dup_files, phase="execute", cancelable=True)
            done_dup = 0
            for idx, ((row_idx, row, item), work) in enumerate(zip(dup_pairs, dup_works)):
                if cancelled():
                    cancelled_flag = True
                    break
                src = item.file.path
                rep = item.representative
                try:
                    rep_path = moved_targets.get(rep.path, rep.path) if rep is not None else None
                    if rep is None or rep_path is None or not os.path.lexists(rep_path):
                        raise OSError("대표 파일이 없어 중복 정리를 건너뜁니다.")
                    check_source(item.file)
                    if rep.path in moved_targets:
                        _check_moved_representative(rep_path, moved_uids[rep.path])
                    else:
                        check_source(rep)
                    if cancelled():
                        cancelled_flag = True
                        break
                    journal.record(row_idx, representative=str(rep_path), dst=str(rep_path), status="deleting")
                    if item.mode == "trash":
                        send_to_trash(src)
                        journal.record(row_idx, status="trashed")
                    else:
                        os.remove(src)
                        journal.record(row_idx, status="deleted")
                except InterruptedError:
                    cancelled_flag = True
                    break
                except (OSError, RuntimeError) as error:
                    if row["status"] == "deleting":
                        reconcile(row)
                    if row["status"] not in ("trashed", "deleted"):
                        journal.record(row_idx, status="skipped", reason=str(error))
                    else:
                        journal.record(row_idx, status=row["status"], reason=row.get("reason", ""))
                done_dup += work
                if reporter:
                    reporter.update(done_dup, total_dup_work, idx + 1, total_dup_files)

        if cancelled_flag:
            unprocessed_ids = set()
            for row_idx, row in enumerate(rows):
                reconcile(row)
                if row["status"] == "planned":
                    journal.record(row_idx, status="skipped", reason="사용자 취소로 처리하지 않음")
                    unprocessed_ids.add(id(row))
            rolled_back_ids = set()
            rollback_failed_ids = set()
            if moved_rows:
                rb_works = [item_work(int(r.get("size", 0)), hash_reads=1, io_ops=1) for _, r in moved_rows]
                total_rb_work = sum(rb_works)
                total_rb_files = len(moved_rows)
                if reporter:
                    reporter.start(
                        f"작업 취소됨 · 이미 이동한 {total_rb_files}개 파일 원위치 복구 중",
                        total_rb_work,
                        total_rb_files,
                        phase="rollback",
                        cancelable=False,
                    )
                done_rb = 0
                restored_back = {}
                for idx, ((row_idx, row), work) in enumerate(zip(reversed(moved_rows), reversed(rb_works))):
                    restore_row(log, rows, row, row_index=row_idx, journal=journal, verified=verified)
                    if row["status"] == "undone":
                        journal.record(row_idx, reason="작업 취소로 원위치 복구됨")
                        rolled_back_ids.add(id(row))
                        restored_back[row["dst"]] = row["src"]
                    else:
                        rollback_failed_ids.add(id(row))
                    done_rb += work
                    if reporter:
                        reporter.update(done_rb, total_rb_work, idx + 1, total_rb_files)
                if restored_back:
                    for row_idx, row in enumerate(rows):
                        if row["status"] in ("trashed", "deleted") and row.get("representative") in restored_back:
                            restored_rep = restored_back[row["representative"]]
                            journal.record(row_idx, representative=restored_rep, dst=restored_rep)
                remove_empty_group_dirs(rows)
            rows[0]["transaction"] = "finished"
            journal.commit()
            if return_details:
                return build_execution_result(
                    rows,
                    kind=kind,
                    cancelled=True,
                    rolled_back_ids=rolled_back_ids,
                    rollback_failed_ids=rollback_failed_ids,
                    unprocessed_ids=unprocessed_ids,
                )
            return [result_line(r) for r in rows]

        journal.close()
        finish_move(log, rows)
        if return_details:
            return build_execution_result(rows, kind=kind, cancelled=False)
        return [result_line(r) for r in rows]
    finally:
        journal.close()


def new_folder_rows(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("destination_mode")=="new":
            groups[Path(row["dst"]).parent].append(row)
    return groups


def remove_empty_group_dirs(rows):
    for row in rows:
        if not row.get("created_dir"):continue
        directory=Path(row["dst"]).parent
        try:
            if (directory.parent==Path(row["group_root"]) and row["created_dir"][1]
                    and file_identity(directory)==row["created_dir"]):
                directory.rmdir()
        except (OSError,RuntimeError):
            pass  # Retain populated, replaced, or unavailable folders.


def matching(path, row, uid=None, *, on_chunk=None):
    info=path.lstat()
    return (stat.S_ISREG(info.st_mode)
            and not getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (not uid or file_uid(path,info)==uid)
            and checksum(path, on_chunk)==row["sha"])


def reconcile(row):
    """Inspect only operations with a persisted intent and an unknown outcome."""
    src, dst = Path(row["src"]), Path(row["dst"])
    if row["status"]=="moving":
        try:
            arrived = os.path.lexists(dst) and (not os.path.lexists(src)
                      or file_uid(dst,dst.lstat())==row["uid"])
        except OSError:
            arrived = False
        if arrived:
            row.update(status="moved",reason="중단된 이동 · 현재 파일 확인 필요")
        else:
            row.update(status="skipped",reason="이동 중단 · 두 경로를 확인하세요.")
    elif row["status"]=="deleting":
        if not os.path.lexists(src):
            final = "trashed" if row.get("operation") == "trash" else "deleted"
            row.update(status=final, reason="중단된 중복 정리 · 확인 필요")
        else:
            row.update(status="skipped", reason="중복 정리 중단 · 원래 파일이 남아 있습니다.")
    elif row["status"]=="restoring":
        try:
            if not os.path.lexists(dst) and matching(src,row):
                row.update(status="undone",reason="")
                return
        except OSError:
            pass
        row.update(status="moved",reason="복원 중단 · 재시도 가능")
    elif row["status"]=="undo_reverting":
        try:
            if os.path.lexists(dst) and not os.path.lexists(src) and matching(dst,row):
                row.update(status="moved",dst_uid=file_uid(dst,dst.lstat()),reason="")
                return
            if os.path.lexists(dst) and matching(dst,row):
                row.update(status="moved",dst_uid=file_uid(dst,dst.lstat()),reason="되돌리기 취소 중단 · 두 경로를 확인하세요.")
                return
        except OSError:
            pass
        try:
            if not os.path.lexists(dst) and os.path.lexists(src) and matching(src,row):
                row.update(status="undone",reason="")
                return
        except OSError:
            pass
        row.update(status="moved",reason="되돌리기 취소 중단 · 현재 파일 확인 필요")


def pending(row):
    if row["status"] in ("moved","restoring","undo_reverting"):
        return True
    # Older versions persisted 'planned' just before moving a file.
    return (row["status"]=="planned" and row.get("destination_mode") not in ("trash","delete")
            and not os.path.lexists(row["src"]) and os.path.lexists(row["dst"]))


def restore_reason(row, *, check=None, on_chunk=None, verified=None, precomputed_sha=None, verify_bytes: bool = True):
    if check:
        check()
    if row["status"] == "trashed":
        return "휴지통에서 직접 복원하세요."
    if row["status"] == "deleted":
        return "영구 삭제되어 복원할 수 없습니다."
    try:
        src, dst = Path(row["src"]), Path(row["dst"])
        if row.get("operation")=="rename":
            from organizer.files.entry_names import ensure_available
            ensure_available(dst,src,row["uid"])
            return ""
        validate_destination(row, verified=verified)
        check_directory(dst.parent, verified)
        if os.path.lexists(src):
            raise OSError("원래 위치가 사용 중입니다.")
        if not os.path.lexists(dst):
            raise OSError("이동한 파일이 사라졌습니다.")
        if not verify_bytes:
            info = dst.lstat()
            meta_ok = (
                stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and (not row.get("dst_uid") or file_uid(dst, info) == row.get("dst_uid"))
                and ("size" not in row or info.st_size == int(row["size"]))
            )
            if not meta_ok:
                raise OSError("이동한 파일이 변경되었습니다.")
            if "mtime_ns" in row and info.st_mtime_ns != int(row["mtime_ns"]):
                if not matching(dst, row, row.get("dst_uid"), on_chunk=on_chunk):
                    raise OSError("이동한 파일이 변경되었습니다.")
        elif precomputed_sha is not None:
            info = dst.lstat()
            ok = (
                stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and (not row.get("dst_uid") or file_uid(dst, info) == row.get("dst_uid"))
                and precomputed_sha == row["sha"]
            )
            if not ok:
                raise OSError("이동한 파일이 변경되었습니다.")
        elif not matching(dst,row,row.get("dst_uid"), on_chunk=on_chunk):
            raise OSError("이동한 파일이 변경되었습니다.")
        return ""
    except InterruptedError:
        raise
    except (OSError,RuntimeError,ValueError) as error:
        return str(error)


def restore_row(log, rows, row, *, row_index=None, journal=None, verified=None, precomputed_sha=None, on_chunk=None):
    def persist(**updates):
        if journal is not None and row_index is not None:
            journal.record(row_index, **updates)
        else:
            row.update(updates)
            save(log, rows)

    if row["status"] in ("trashed","deleted"):
        persist(reason=restore_reason(row, verified=verified))
        return
    if row.get("operation")=="rename":
        from organizer.files.entry_names import apply
        if journal is not None:
            journal.commit()
        try:
            apply(log,row,True)
        except (OSError,ValueError) as error:
            if row["status"]!="rename_returning":
                row["reason"]=str(error)
                save(log,rows)
            else:
                raise
        return
    reason = restore_reason(row, verified=verified, precomputed_sha=precomputed_sha, on_chunk=on_chunk)
    if reason:
        persist(status="moved", reason=reason)
        return
    src, dst = Path(row["src"]), Path(row["dst"])
    dst_info = dst.lstat()
    dst_sig = (file_uid(dst, dst_info), dst_info.st_size, dst_info.st_mtime_ns)
    persist(status="restoring", reason="")
    try:
        src.parent.mkdir(parents=True,exist_ok=True)
        check_directory(src.parent, verified)
        if os.path.lexists(src):
            raise OSError("원래 위치가 사용 중입니다.")
        if not os.path.lexists(dst):
            raise OSError("이동한 파일이 사라졌습니다.")
        cur_info = dst.lstat()
        cur_sig = (file_uid(dst, cur_info), cur_info.st_size, cur_info.st_mtime_ns)
        if cur_sig != dst_sig:
            reason = restore_reason(row, verified=verified)
            if reason:
                raise OSError(reason)
        relocate(dst,src)
        persist(status="undone", reason="")
    except (OSError,RuntimeError) as error:
        reconcile(row)
        persist(status=row["status"], reason=str(error))


def finish_move(log,rows):
    for row in rows:
        reconcile(row)
        if row["status"]=="planned":
            row.update(status="skipped",reason="처리 전에 이동이 중단되었습니다.")
    for members in new_folder_rows(rows).values():
        moved = [r for r in members if r["status"]=="moved"]
        if 0 < len(moved) < MIN_UNIQUE:
            for row in reversed(moved):
                restore_row(log,rows,row)
                if row["status"]=="undone":
                    row["reason"]=minimum_reason(len(moved))+" · 원위치로 복원"
    remove_empty_group_dirs(rows)
    rows[0]["transaction"]="finished"
    save(log,rows)
    wal_path(log).unlink(missing_ok=True)


def result_line(row, undoing=False):
    state = row["status"]
    if state in ("trashed", "deleted"):
        if undoing:
            reason = row.get("reason") or restore_reason(row)
            return f"복원 불가   {row['src']} · {reason}"
        label = "휴지통 이동" if state == "trashed" else "영구 삭제"
        rep = row.get("representative") or row["dst"]
        reason = " · " + row["reason"] if row.get("reason") else ""
        return f"{label}   {row['src']} (대표: {rep}){reason}"
    if undoing or state=="undone":
        label = "복원 완료" if state=="undone" else "복원 보류"
        source,target = row["dst"],row["src"]
    else:
        label = "건너뜀"
        if state=="moved":
            label = "복원 확인 필요" if row.get("reason") else "이동 완료"
        source,target = row["src"],row["dst"]
    reason = " · "+row["reason"] if row.get("reason") else ""
    return f"{label}   {source} → {target}{reason}"


def read_history(path):
    rows=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows,list) or any(
            not isinstance(r,dict) or not all(isinstance(r.get(k),str) for k in ("status","src","dst","sha"))
            for r in rows):
        raise ValueError("이력 파일의 형식을 확인할 수 없습니다.")
    replay_wal(path, rows)
    return rows


def recover_locked(directory):
    for path in directory.glob("*.json"):
        has_wal = wal_path(path).is_file()
        try:
            rows=read_history(path)
        except (OSError,ValueError):
            continue
        if rows and rows[0]["status"] in ("renaming","rename_returning"):
            from organizer.files.entry_names import recover
            recover(path,rows[0])
            wal_path(path).unlink(missing_ok=True)
        elif rows and rows[0].get("transaction")=="moving":
            finish_move(path,rows)
        elif any(r["status"] in ("restoring","undo_reverting") for r in rows):
            for r in rows:
                reconcile(r)
            remove_empty_group_dirs(rows)
            save(path,rows)
            wal_path(path).unlink(missing_ok=True)
        elif has_wal:
            remove_empty_group_dirs(rows)
            save(path,rows)
            wal_path(path).unlink(missing_ok=True)


def recover_interrupted():
    if (HOME/"History").is_dir():
        with history_lock() as directory:
            recover_locked(directory)


def batches():
    recover_interrupted()
    for path in sorted((HOME/"History").glob("*.json"),reverse=True):
        try:
            rows=read_history(path)
        except (OSError,ValueError):
            rows=None
        yield path,rows


def history_batch(batch_id):
    for path,rows in batches():
        if path.stem==batch_id:
            if rows is None:
                raise ValueError("선택한 이력 파일을 읽을 수 없습니다.")
            return path,rows
    raise ValueError("선택한 정리 기록을 찾을 수 없습니다.")


def latest():
    return next(((p,rows) for p,rows in batches() if rows and any(map(pending,rows))), (None,[]))


def recent_history() -> list[HistoryEvent]:
    result=[]
    for path,rows in batches():
        readable=rows is not None
        rows=rows or []
        try:
            stamp=datetime.strptime(path.stem[:15],"%Y%m%d-%H%M%S")
        except ValueError:
            stamp=datetime.fromtimestamp(path.stat().st_mtime)
        result.append(HistoryEvent(id=path.stem,time=stamp.strftime("%Y.%m.%d %H:%M:%S"),readable=readable,
                                   operation=rows[0].get("operation","move") if rows else "move",
                                   moved=sum(pending(r) or r["status"]=="undone" for r in rows),
                                   undone=sum(r["status"]=="undone" for r in rows),
                                   pending=sum(pending(r) for r in rows),
                                   trashed=sum(r["status"]=="trashed" for r in rows),
                                   deleted=sum(r["status"]=="deleted" for r in rows),
                                   files=[Path(r["src"]).name for r in rows[:8]]))
    return result


def build_execution_result(
    rows,
    *,
    kind: str,
    cancelled: bool = False,
    blocked_rows=None,
    rolled_back_ids=None,
    rollback_failed_ids=None,
    unprocessed_ids=None,
    unprocessed_count: int = 0,
):
    undoing = kind == "undo"
    rolled_back_ids = rolled_back_ids or set()
    rollback_failed_ids = rollback_failed_ids or set()
    unprocessed_ids = unprocessed_ids or set()
    grouped = defaultdict(list)
    trashed_files = []
    deleted_files = []
    rolled_back_files = []
    issues = []
    moved = 0
    rollback_failed = 0
    not_attempted = int(unprocessed_count)

    for row in rows:
        rid = id(row)
        if rid in unprocessed_ids:
            not_attempted += 1
            continue
        if rid in rolled_back_ids:
            rolled_back_files.append(
                dict(
                    name=Path(row["src"]).name,
                    source=row["src"],
                    target=row["dst"],
                    reason=row.get("reason", ""),
                )
            )
            continue
        if rid in rollback_failed_ids:
            rollback_failed += 1
            issues.append(
                dict(
                    label="복구 실패",
                    name=Path(row["src"]).name,
                    source=row["src"],
                    target=row["dst"],
                    reason=row.get("reason", "") or "원래 위치로 복구하지 못했습니다.",
                )
            )
            continue
        state = row["status"]
        if undoing:
            if state == "undone":
                folder = str(Path(row["src"]).parent)
                grouped[folder].append(dict(name=Path(row["src"]).name, path=row["src"]))
                moved += 1
            else:
                label = "복원 불가" if state in ("trashed", "deleted") else "복원 보류"
                reason = row.get("reason") or (
                    restore_reason(row) if state in ("trashed", "deleted") else ""
                )
                issues.append(
                    dict(
                        label=label,
                        name=Path(row["src"]).name,
                        source=row["dst"],
                        target=row["src"],
                        reason=reason,
                    )
                )
        else:
            if state == "moved":
                folder = str(Path(row["dst"]).parent)
                grouped[folder].append(dict(name=Path(row["dst"]).name, path=row["dst"]))
                moved += 1
                if row.get("reason"):
                    issues.append(
                        dict(
                            label="복원 확인 필요",
                            name=Path(row["dst"]).name,
                            source=row["src"],
                            target=row["dst"],
                            reason=row["reason"],
                        )
                    )
            elif state == "trashed":
                rep = row.get("representative") or row["dst"]
                trashed_files.append(
                    dict(
                        name=Path(row["src"]).name,
                        source=row["src"],
                        representative=Path(rep).name,
                        representativePath=rep,
                    )
                )
            elif state == "deleted":
                rep = row.get("representative") or row["dst"]
                deleted_files.append(
                    dict(
                        name=Path(row["src"]).name,
                        source=row["src"],
                        representative=Path(rep).name,
                        representativePath=rep,
                    )
                )
            elif state == "undone":
                rolled_back_files.append(
                    dict(
                        name=Path(row["src"]).name,
                        source=row["src"],
                        target=row["dst"],
                        reason=row.get("reason", ""),
                    )
                )
            else:
                issues.append(
                    dict(
                        label="건너뜀",
                        name=Path(row["src"]).name,
                        source=row["src"],
                        target=row["dst"],
                        reason=row.get("reason", ""),
                    )
                )

    for b in blocked_rows or []:
        state = b.get("status", "")
        label = "복원 불가" if state in ("trashed", "deleted") else "복원 보류"
        issues.append(
            dict(
                label=label,
                name=Path(b["src"]).name,
                source=b.get("dst", b["src"]),
                target=b["src"],
                reason=b.get("reason", ""),
            )
        )

    groups = [
        dict(
            folder=folder,
            name=Path(folder).name or folder,
            parent=str(Path(folder).parent),
            files=[entry["name"] for entry in entries],
            paths=[entry["path"] for entry in entries],
        )
        for folder, entries in sorted(
            grouped.items(),
            key=lambda kv: (Path(kv[0]).name.casefold(), kv[0].casefold()),
        )
    ]
    lines = [result_line(r, undoing=undoing) for r in rows] + [
        result_line(b, undoing=True) for b in (blocked_rows or [])
    ]
    return dict(
        kind=kind,
        cancelled=bool(cancelled),
        lines=lines,
        summary=dict(
            moved=moved,
            folders=len(groups),
            trashed=len(trashed_files),
            deleted=len(deleted_files),
            rolledBack=len(rolled_back_files),
            rollbackFailed=rollback_failed,
            skipped=len(issues),
            notAttempted=not_attempted,
        ),
        groups=groups,
        trashedFiles=trashed_files,
        deletedFiles=deleted_files,
        rolledBackFiles=rolled_back_files,
        issues=issues,
    )


def undo(
    path,
    indices=None,
    *,
    is_cancelled=None,
    reporter=None,
    return_details=False,
    blocked_rows=None,
):
    def cancelled() -> bool:
        return bool(is_cancelled and is_cancelled())

    with history_lock() as directory:
        recover_locked(directory)
        rows = read_history(path)
        verified = set()
        report = []
        non_restorable = []
        eligible = []
        for i in reversed(range(len(rows))):
            row = rows[i]
            if indices is not None and i not in indices:
                continue
            if row["status"] in ("trashed", "deleted"):
                non_restorable.append(row)
                report.append(result_line(row, undoing=True))
                continue
            if not pending(row):
                continue
            eligible.append((i, row))

        works = [item_work(int(r.get("size", 0)), hash_reads=1, io_ops=1) for _, r in eligible]
        total_work = sum(works)
        total_files = len(eligible)
        if reporter and total_files:
            reporter.start("파일 원위치 복원 중", total_work, total_files, phase="execute", cancelable=True)

        restored_rows = []
        attempted_rows = []
        cancelled_flag = False
        done_work = 0
        break_idx = len(eligible)

        use_journal = any(r.get("operation") != "rename" for _, r in eligible)
        journal = BatchJournal(path, rows) if use_journal else None
        try:
            pre_hashes = {}
            use_parallel = total_files >= 8 and checksum is _DEFAULT_CHECKSUM
            if use_parallel:
                def check_cancel():
                    if cancelled():
                        raise InterruptedError("되돌리기 작업을 취소했습니다.")

                entries = [
                    (Path(r["dst"]), int(r.get("size", 0)), w)
                    for (_, r), w in zip(eligible, works)
                    if r.get("operation") != "rename" and os.path.lexists(r["dst"])
                ]
                try:
                    pre_hashes, _ = _parallel_hashes(
                        entries,
                        check=check_cancel,
                        on_progress=reporter.update if reporter else None,
                    )
                except InterruptedError:
                    cancelled_flag = True
                    break_idx = 0

            if not cancelled_flag:
                for idx, ((row_idx, row), work) in enumerate(zip(eligible, works)):
                    if cancelled():
                        cancelled_flag = True
                        break_idx = idx
                        break
                    chunk_cb = None
                    if not use_parallel and row.get("operation") != "rename" and int(row.get("size", 0)) > 1024 * 1024 and (is_cancelled or reporter):
                        read_bytes = 0

                        def on_chunk(size):
                            nonlocal read_bytes
                            if cancelled():
                                raise InterruptedError("되돌리기 작업을 취소했습니다.")
                            read_bytes += size
                            if reporter:
                                reporter.update(
                                    done_work + min(read_bytes, max(0, work - 1)),
                                    total_work,
                                    idx,
                                    total_files,
                                )

                        chunk_cb = on_chunk

                    try:
                        restore_row(
                            path,
                            rows,
                            row,
                            row_index=row_idx,
                            journal=journal,
                            verified=verified,
                            precomputed_sha=pre_hashes.get(Path(row["dst"])),
                            on_chunk=chunk_cb,
                        )
                    except InterruptedError:
                        cancelled_flag = True
                        break_idx = idx
                        break
                    attempted_rows.append(row)
                    if row["status"] == "undone" and row.get("operation", "move") != "rename":
                        restored_rows.append((row_idx, row))
                    report.append(result_line(row, undoing=True))
                    done_work += work
                    if reporter and not use_parallel:
                        reporter.update(done_work, total_work, idx + 1, total_files)
                if reporter and use_parallel and not cancelled_flag and total_files:
                    reporter.update(total_work, total_work, total_files, total_files, force=True)

            if cancelled_flag:
                unprocessed_rows = [r for _, r in eligible[break_idx:]]
                unprocessed_ids = {id(r) for r in unprocessed_rows}
                rolled_back_ids = set()
                rollback_failed_ids = set()
                if restored_rows:
                    rb_works = [item_work(int(r.get("size", 0)), hash_reads=1, io_ops=1) for _, r in restored_rows]
                    total_rb_work = sum(rb_works)
                    total_rb_files = len(restored_rows)
                    if reporter:
                        reporter.start(
                            f"되돌리기 취소됨 · 복원한 {total_rb_files}개 파일 원래 폴더로 되돌리는 중",
                            total_rb_work,
                            total_rb_files,
                            phase="rollback",
                            cancelable=False,
                        )
                    done_rb = 0
                    for idx, ((row_idx, row), work) in enumerate(zip(reversed(restored_rows), reversed(rb_works))):
                        src, dst = Path(row["src"]), Path(row["dst"])
                        try:
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            new_dir_id = file_identity(dst.parent, verified)
                            pre_updates = {"status": "undo_reverting", "reason": ""}
                            if row.get("destination_id"):
                                pre_updates["destination_id"] = new_dir_id
                            if row.get("created_dir"):
                                pre_updates["created_dir"] = new_dir_id
                            if os.path.lexists(dst):
                                raise OSError("원래 폴더 위치가 사용 중입니다.")
                            if not os.path.lexists(src) or not matching(src, row):
                                raise OSError("복원된 파일이 변경되었습니다.")
                            if journal is not None:
                                journal.record(row_idx, **pre_updates)
                            else:
                                row.update(pre_updates)
                                save(path, rows)
                            relocate(src, dst)
                            dst_uid = file_uid(dst, dst.lstat())
                            if journal is not None:
                                journal.record(row_idx, status="moved", dst_uid=dst_uid, reason="")
                            else:
                                row.update(status="moved", dst_uid=dst_uid, reason="")
                                save(path, rows)
                            rolled_back_ids.add(id(row))
                        except (OSError, RuntimeError) as error:
                            if row["status"] == "undo_reverting":
                                reconcile(row)
                            if row["status"] == "moved":
                                if journal is not None:
                                    journal.record(row_idx, status="moved", reason=row.get("reason", ""))
                                else:
                                    save(path, rows)
                                rolled_back_ids.add(id(row))
                            else:
                                reason_txt = f"취소 복구 실패 · {error}"
                                if journal is not None:
                                    journal.record(row_idx, status=row["status"], reason=reason_txt)
                                else:
                                    row["reason"] = reason_txt
                                    save(path, rows)
                                rollback_failed_ids.add(id(row))
                        done_rb += work
                        if reporter:
                            reporter.update(done_rb, total_rb_work, idx + 1, total_rb_files)
                remove_empty_group_dirs(rows)
                if journal is not None:
                    journal.commit()
                if return_details:
                    return build_execution_result(
                        attempted_rows + non_restorable + unprocessed_rows,
                        kind="undo",
                        cancelled=True,
                        blocked_rows=blocked_rows,
                        rolled_back_ids=rolled_back_ids,
                        rollback_failed_ids=rollback_failed_ids,
                        unprocessed_ids=unprocessed_ids,
                    )
                return [result_line(r, undoing=True) for r in attempted_rows + non_restorable]

            remove_empty_group_dirs(rows)
            if journal is not None:
                journal.commit()
            if return_details:
                return build_execution_result(
                    attempted_rows + non_restorable,
                    kind="undo",
                    cancelled=False,
                    blocked_rows=blocked_rows,
                )
            return report
        finally:
            if journal is not None:
                journal.close()
