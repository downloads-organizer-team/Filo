"""Text inside screenshots and captured documents, read on this computer.

Windows 10/11 ship an OCR engine (Windows.Media.Ocr); with the Korean language pack it
reads Korean and English. Where it is unavailable, an installed Tesseract is used.
Nothing is uploaded. Camera photos are left to their capture record (photos.py):
OCR is for images whose name says nothing, such as "스크린샷 2026-11-01 101010.png"
or "image (3).png". Results are cached per file version, so a second scan is fast.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

OCR_EXT = {"png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp"}
MAX_IMAGES = 200          # per scan; newest first
MIN_SIZE = 2 * 1024
MAX_SIZE = 25 * 1024 * 1024
BATCH = 25
TEXT_LIMIT = 2000
MIN_TEXT = 6              # fewer letters than this is not a reading
SCRIPT = Path(__file__).with_name("ocr_windows.ps1")
PLACEHOLDER = re.compile(r"(?:무제|제목\s*없음|새\s*(?:문서|폴더|파일)|untitled|image|img|screenshot|스크린샷|캡처|document|file|new|\d+)", re.I)
OCR_UI = frozenset("""파일 홈 공유 보기 편집 도움말 검색 확인 취소 닫기 설정 로그인 로그아웃 메뉴 다음 이전 페이지 메일 전체 선택
삭제 저장 열기 새로고침 목록 바로가기 file edit view help search ok cancel close menu home page login logout settings
next previous back save open delete share select all tools window""".split())
SCREENSHOT = re.compile(r"^(?:screenshot|screen shot|스크린샷|화면 캡처|캡처|kakaotalk)", re.I)
TESSERACT_PATHS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")
NO_WINDOW = 0x08000000


def tesseract():
    found = shutil.which("tesseract")
    if found:
        return found
    return next((p for p in TESSERACT_PATHS if os.path.isfile(p)), None)


def windows_engine():
    return os.name == "nt" and SCRIPT.is_file() and shutil.which("powershell.exe") is not None


def status():
    """(ready, message) for the settings screen."""
    if windows_engine():
        return True, "Windows에 내장된 글자 인식(OCR)으로 스크린샷·캡처 이미지의 글자를 PC 안에서 읽습니다. 한국어 언어 팩이 있으면 한글도 읽습니다."
    if tesseract():
        return True, "설치된 Tesseract로 스크린샷·캡처 이미지의 글자를 PC 안에서 읽습니다."
    return False, "글자 인식(OCR)을 쓸 수 있는 엔진이 없습니다. Windows 10/11 또는 Tesseract가 필요합니다."


def wanted(f, study=None):
    """Screenshots and saved images whose name tells nothing; not camera photos."""
    if f.ext not in OCR_EXT or f.offline or not (MIN_SIZE <= f.size <= MAX_SIZE) or f.hold_reason:
        return False
    if getattr(f, "taken", None) is not None and getattr(f, "camera", ""):
        return False
    if SCREENSHOT.match(f.path.stem):
        return True
    stem = re.sub(r"[\s_()\[\]-]+", " ", f.path.stem).strip()
    words = [w for w in stem.split() if not PLACEHOLDER.fullmatch(w)]
    return not f.tokens or not words


def _key(f):
    return f"{f.uid}|{f.size}|{f.mtime_ns}"


def _cache_path():
    from organizer.files import storage
    return storage.HOME / "ocr-cache.json"


def load_cache():
    try:
        value = json.loads(_cache_path().read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(cache):
    from organizer.files import storage
    try:
        storage.HOME.mkdir(parents=True, exist_ok=True)
        # Keep the cache bounded: the most recent 4,000 readings.
        storage.save(_cache_path(), dict(list(cache.items())[-4000:]))
    except OSError:
        pass


def latin_fixes(text):
    """The Korean recognizer reads an English "r" as "「" when no English one is installed."""
    return re.sub(r"(?<=[A-Za-z/])「|「(?=[A-Za-z])", "r", text)


def clean(text):
    text = latin_fixes(text or "")
    text = "\n".join(" ".join(line.split()) for line in (text or "").splitlines() if line.strip())
    return text[:TEXT_LIMIT] if sum(c.isalpha() for c in text) >= MIN_TEXT else ""


def run_windows(paths, timeout):
    with tempfile.TemporaryDirectory(prefix="filo-ocr-") as folder:
        source, target = Path(folder, "in.json"), Path(folder, "out.json")
        source.write_text(json.dumps([str(p) for p in paths], ensure_ascii=False), encoding="utf-8")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", str(SCRIPT), str(source), str(target)],
                       timeout=timeout, capture_output=True, creationflags=NO_WINDOW if os.name == "nt" else 0)
        value = json.loads(target.read_text(encoding="utf-8-sig"))
    if value.get("error"):
        raise RuntimeError(value["error"])
    results = value.get("results") or {}
    return {str(p): results.get(str(p)) for p in paths}


def run_tesseract(paths, timeout):
    exe = tesseract()
    languages = "kor+eng"
    try:
        listed = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=20,
                                creationflags=NO_WINDOW if os.name == "nt" else 0).stdout
        if "kor" not in listed.split():
            languages = "eng"
    except (OSError, subprocess.SubprocessError):
        pass
    results = {}
    for path in paths:
        try:
            done = subprocess.run([exe, str(path), "stdout", "-l", languages], capture_output=True,
                                  timeout=timeout, creationflags=NO_WINDOW if os.name == "nt" else 0)
            results[str(path)] = done.stdout.decode("utf-8", errors="replace") if done.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            results[str(path)] = None
    return results


def engine():
    if windows_engine():
        return run_windows
    if tesseract():
        return run_tesseract
    return None


def recognize(study, stop=lambda: None, status=lambda text: None, progress=None):
    """Fill f.ocr_text for the images worth reading. Returns the number read."""
    chosen = sorted((f for f in study.files if wanted(f, study)), key=lambda f: -f.modified)[:MAX_IMAGES]
    if not chosen:
        return 0
    cache = load_cache()
    missing = [f for f in chosen if _key(f) not in cache]
    run = engine() if missing else None
    if missing and run is None:
        study.ocr_note = "글자 인식 엔진이 없어 이미지 글자를 읽지 못했습니다."
    elif missing:
        status(f"이미지 속 글자 읽는 중 ({len(missing)}개)")
        for start in range(0, len(missing), BATCH):
            stop()
            part = missing[start:start + BATCH]
            try:
                found = run([f.path for f in part], timeout=30 + 6 * len(part))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                study.ocr_note = f"글자 인식을 마치지 못했습니다 ({type(error).__name__})."
                break
            for f in part:
                text = found.get(str(f.path))
                if text is not None:
                    cache[_key(f)] = clean(text)
            if progress:
                progress(min(start + BATCH, len(missing)), len(missing))
        save_cache(cache)
    count = 0
    for f in chosen:
        f.ocr_text = cache.get(_key(f), "") or ""
        count += bool(f.ocr_text)
    study.ocr_read = count
    return count


LINK_TEXT = 600   # the title area of a slide or page; a whole page mentions too much


def prune(study):
    """Text that points at several unrelated works names none of them."""
    for x, seen in enumerate(study.ocr_vectors):
        if seen is None:
            continue
        topics = set()
        for y, other in enumerate(study.vectors):
            if y == x or not other.literal:
                continue
            shared = frozenset(t for t in set(seen.literal) & set(other.literal) if t not in OCR_UI and len(t) >= 2)
            if shared and sum(other.literal[t] ** 2 for t in shared) >= .6:
                topics.add(shared)
        # {운영체제} and {운영체제, 과제3} are one topic; keep only the widest sets.
        distinct = [a for a in topics if not any(a < b for b in topics)]
        if len(distinct) > 2:
            study.ocr_vectors[x] = None


def link(s, i, j):
    """0..1: how strongly text read in one image names the other file."""
    from organizer.analysis.similarity import dot
    linked = getattr(s, "ocr_vectors", None)
    if not linked:
        return 0.
    strength = 0.
    for x, y in ((i, j), (j, i)):
        seen, name = linked[x], s.vectors[y].literal
        if seen is None or not name:
            continue
        shared = {t for t in set(seen.literal) & set(name) if t not in OCR_UI and len(t) >= 2}
        if shared:
            coverage = sum(name[t] ** 2 for t in shared)
            if coverage >= .6:
                strength = max(strength, coverage)
    full = getattr(s, "ocr_full", None)
    if full and full[i] is not None and full[j] is not None:
        shared = {t for t in set(full[i].literal) & set(full[j].literal) if t not in OCR_UI and len(t) >= 2}
        together = dot(full[i].literal, full[j].literal)
        if len(shared) >= 4 and together >= .5:
            strength = max(strength, together)
    return min(1., strength)


def vectors(study):
    """Per file: the OCR words that also name other files, as a comparable vector."""
    from organizer.analysis.similarity import content_vector, vector
    from organizer.analysis.features import tokenize
    linked, full = [], []
    for f in study.files:
        if f.ocr_text:
            linked.append(content_vector(study, f.ocr_text[:LINK_TEXT]))
            full.append(vector(tokenize(f.ocr_text), study.idf))
        else:
            linked.append(None)
            full.append(None)
    return linked, full
