"""Content identity and the minimum size of a proposed new folder."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import os
import re
import stat
from threading import Lock

from organizer.files.scanner import file_uid


MIN_UNIQUE = 3
COPY_MARKER = re.compile(r"(?:\s*\(\d+\)|\s*-\s*(?:복사본|copy)(?:\s*\(\d+\))?)$", re.I)
QUICK_FINGERPRINT_THRESHOLD = 256 * 1024
QUICK_SAMPLE_BYTES = 64 * 1024


def minimum_reason(count):
    return f"새 폴더에는 고유 파일 {MIN_UNIQUE}개가 필요합니다. 현재 이동 가능 {count}개"


def check_source(file):
    info = file.path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or file_uid(file.path, info) != file.uid
            or (info.st_size, info.st_mtime_ns) != (file.size, file.mtime_ns)):
        raise OSError("분석 후 파일이 바뀌었습니다.")


def checksum(path, on_chunk=None):
    with open(path, "rb") as stream:
        if on_chunk is None:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        digest = hashlib.sha256()
        block = bytearray(1024 * 1024)
        view = memoryview(block)
        while size := stream.readinto(block):
            digest.update(view[:size])
            on_chunk(size)
        return digest.hexdigest()


_DEFAULT_CHECKSUM = checksum


def quick_fingerprint(path, size):
    """Hash the first and last 64 KiB to eliminate non-matching same-size files cheaply."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        digest.update(stream.read(QUICK_SAMPLE_BYTES))
        if size > QUICK_SAMPLE_BYTES:
            stream.seek(max(0, size - QUICK_SAMPLE_BYTES))
            digest.update(stream.read(QUICK_SAMPLE_BYTES))
    return digest.digest()


def identify_files(files, stop, progress=None):
    sizes = Counter(f.size for f in files)
    representatives = {}
    # Files with unique sizes only need metadata validation. Equal sizes need content hashing.
    total = sum(max(1, size) * count if count > 1 else 1 for size, count in sizes.items())
    done = 0
    done_lock = Lock()

    def advance(delta):
        nonlocal done
        if not delta:
            return
        with done_lock:
            done = min(total, done + delta)
            if progress:
                progress(done, total)

    if progress:
        progress(0, total)

    # Prefer unnumbered/non-copy originals, then older modified time, shorter name, and path.
    def order(f):
        return (
            bool(COPY_MARKER.search(f.path.stem)),
            f.modified,
            len(f.name),
            str(f.path).casefold(),
            str(f.path),
        )

    ordered = sorted(files, key=order)
    same_size_groups = defaultdict(list)

    for f in ordered:
        stop()
        if sizes[f.size] == 1:
            try:
                check_source(f)
                if f.offline:
                    raise OSError("오프라인 파일")
            except OSError as error:
                f.hold_reason = "내용 확인 보류 · " + str(error)
            advance(1)
            continue
        work = max(1, f.size)
        try:
            check_source(f)
            if f.offline:
                raise OSError("오프라인 파일")
            same_size_groups[f.size].append(f)
        except OSError as error:
            f.hold_reason = "내용 확인 보류 · " + str(error)
            advance(work)

    # Pre-filter large same-size groups by 64 KiB head+tail fingerprint before full SHA-256.
    to_hash = []
    use_prefilter = checksum is _DEFAULT_CHECKSUM
    large_candidates = []
    for size, group in same_size_groups.items():
        if len(group) < 2:
            advance(sum(max(1, f.size) for f in group))
            continue
        if use_prefilter and size > QUICK_FINGERPRINT_THRESHOLD:
            large_candidates.extend(group)
        else:
            to_hash.extend(group)

    if large_candidates:
        fp_buckets = defaultdict(list)

        def _fp_one(f):
            stop()
            fp = quick_fingerprint(f.path, f.size)
            check_source(f)
            return fp

        if len(large_candidates) >= 4:
            workers = min(4, os.cpu_count() or 2)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {pool.submit(_fp_one, f): f for f in large_candidates}
                for fut in as_completed(future_map):
                    f = future_map[fut]
                    try:
                        fp = fut.result()
                        fp_buckets[(f.size, fp)].append(f)
                    except InterruptedError:
                        for pending_f in future_map:
                            pending_f.cancel()
                        raise
                    except OSError as error:
                        f.hold_reason = "내용 확인 보류 · " + str(error)
                        advance(max(1, f.size))
        else:
            for f in large_candidates:
                try:
                    fp = _fp_one(f)
                    fp_buckets[(f.size, fp)].append(f)
                except InterruptedError:
                    raise
                except OSError as error:
                    f.hold_reason = "내용 확인 보류 · " + str(error)
                    advance(max(1, f.size))

        for bucket in fp_buckets.values():
            if len(bucket) < 2:
                advance(sum(max(1, f.size) for f in bucket))
            else:
                to_hash.extend(bucket)

    def _hash_one(f):
        stop()
        work = max(1, f.size)
        reported = 0

        def on_chunk(chunk_size):
            nonlocal reported
            stop()
            step = min(chunk_size, max(0, (work - 1) - reported))
            if step > 0:
                reported += step
                advance(step)

        try:
            f.digest = checksum(f.path, on_chunk) if progress and work > 1024 * 1024 else checksum(f.path)
            check_source(f)
        except InterruptedError:
            raise
        except OSError as error:
            f.digest = ""
            f.hold_reason = "내용 확인 보류 · " + str(error)
        finally:
            remaining = work - reported
            if remaining > 0:
                advance(remaining)

    total_hash_bytes = sum(f.size for f in to_hash)
    if len(to_hash) >= 4 and total_hash_bytes >= 2 * 1024 * 1024 and checksum is _DEFAULT_CHECKSUM:
        workers = min(4, os.cpu_count() or 2)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_hash_one, f) for f in to_hash]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except InterruptedError:
                    for pending_f in futures:
                        pending_f.cancel()
                    raise
    else:
        for f in to_hash:
            _hash_one(f)

    # Assign representatives strictly in deterministic order(f) sequence.
    for f in ordered:
        if f.digest and not f.hold_reason:
            rep = representatives.setdefault((f.size, f.digest), f)
            if rep is not f:
                f.duplicate_of = rep
                f.hold_reason = "동일 내용의 사본 · 대표 파일 " + str(rep.path)

    if progress and done < total:
        progress(total, total)


def eligible_groups(study, plan):
    reasons = {item.file: item.skip for item in plan}
    # Multiple logical groups can share one physical destination in the review tree.
    active_folders = {item.target.parent for item in plan if item.mode=="existing" and not item.skip}
    kept = []
    for group in study.groups:
        if group.destination in active_folders or any(not reasons[f] for f in group.members):
            kept.append(group)
            continue
        for f in group.members:
            f.group = None
            f.state = "미분류"
            f.note = reasons[f]
    study.groups = kept
