"""Folder names from what the files say, for groups whose names say nothing.

A group found through its download page, a batch of screenshots or a set of
attachments called "신청서.hwp", "안내문.pdf", "동의서.hwp" has no shared word to
name it. This module reads the opening text of each member (the same bounded
readers used elsewhere, plus OCR text of images), collects phrases that recur
across the files, and picks the one that represents the group:

1. Phrases (one to four words within one line) are counted by how many files
   contain them. Only phrases found in the most files are kept.
2. With the on-device embedding model, the phrase closest in meaning to the
   files' text wins (the KeyBERT idea). Without it, the most specific phrase wins.
3. Optionally, a small generative model rewrites the phrase into a natural folder
   name. Its answer is used only if every word in it appears in the files.

Nothing is invented: the name is always made of words found in the files.
"""
import re
import unicodedata
from collections import Counter

from organizer.analysis.semantic import KO_ROLES, EN_ROLES

MAX_FILES = 12
MAX_CHARS = 28
JOSA = ("에서는", "으로는", "에게서", "에서", "으로", "에게", "께서", "부터", "까지", "처럼", "보다",
        "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과", "도", "만")
NOISE = frozenset("""파일 페이지 page 제목 내용 목차 번호 일자 날짜 시간 작성 작성자 담당 담당자 연락처 전화 이메일 email
주소 홈페이지 www http https com kr co ac 문의 참고 기타 별지 붙임 별첨 첨부 서식 양식 확인 아래 다음 위 해당
및 또는 그리고 등 수 것 년 월 일 시 분 학년도 학기 학년 년도 회 차 호 제 총 각 the and for with of to in on a an
is are be this that from by at as or not your our you we it 파일명 다운로드 download 홈 공유 보기 편집 검색 닫기 취소
설정 로그인 메뉴 이전 저장 열기 목록""".split())
LEADING = re.compile(r"^(?:20\d\d\s*(?:년|학년도)?|\d+\s*(?:학기|학년|차|회|월|일))$")
DATEISH = re.compile(r"^\d+[./-]\d+(?:[./-]\d+)?$")


def words(line):
    found = []
    for word in re.findall(r"[가-힣]+(?:\d+[가-힣]*)?|\d+[가-힣]+|[A-Za-z][A-Za-z0-9+#&-]*|\d+", line):
        if re.fullmatch(r"[가-힣]+", word) and len(word) >= 3:
            for ending in JOSA:
                if word.endswith(ending) and len(word) - len(ending) >= 2:
                    word = word[:-len(ending)]
                    break
        found.append(word)
    return found


def content_word(word):
    lower = word.casefold()
    return (len(word) >= 2 and not word.isdecimal() and lower not in NOISE and not LEADING.fullmatch(word)
            and not DATEISH.fullmatch(word) and any(c.isalpha() for c in word))


def phrases(text):
    """Every 1–4 word phrase within a line that starts and ends with a content word."""
    found = set()
    for line in text.splitlines():
        line = unicodedata.normalize("NFKC", line)
        row = words(line)
        for size in range(1, 5):
            for start in range(len(row) - size + 1):
                part = row[start:start + size]
                if content_word(part[0]) and content_word(part[-1]):
                    phrase = " ".join(part)
                    if len(phrase) <= MAX_CHARS:
                        found.add(phrase)
    return found


def specific(phrase):
    parts = phrase.split()
    roles = KO_ROLES | EN_ROLES
    topical = [w for w in parts if content_word(w) and w.casefold() not in roles]
    return topical


def text_of(f):
    if f.content_text is None:
        text = f.ocr_text or ""
        if not text:
            from organizer.analysis.readers import read
            try:
                text, _ = read(f)
            except Exception:
                text = ""
        f.content_text = (text or "")[:2400]
    return f.content_text


def candidates(texts):
    counts = Counter()
    for text in texts:
        counts.update(phrases(text))
    if not counts:
        return [], 0
    usable = {p: n for p, n in counts.items() if specific(p)}
    if not usable:
        return [], 0
    top = max(usable.values())
    return [p for p, n in usable.items() if n == top], top


def choose(pool, texts, embed=None):
    if not pool:
        return ""
    if embed is not None:
        try:
            np = embed.np
            docs = embed([t[:400].replace("\n", " ") for t in texts])
            centre = docs.mean(0)
            centre = centre / np.linalg.norm(centre)
            ordered = sorted(pool)[:200]
            scores = embed(ordered) @ centre
            best = max(range(len(ordered)), key=lambda k: (round(float(scores[k]), 3), len(specific(ordered[k]))))
            return ordered[best]
        except Exception:
            pass
    return max(pool, key=lambda p: (len(specific(p)), len(p.split()), -len(p), p))


def tidy(phrase):
    parts = phrase.split()
    while parts and LEADING.fullmatch(parts[0]):
        parts.pop(0)
    name = " ".join(parts)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name).strip(" .")
    return name[:40]


GENERIC_TITLES = ("연번 자료", "회차별 자료", "주차별 자료", "주차별 강의 자료", "이름 미정", "연속 작업 묶음", "출처별 자료")


def weak(group):
    """Names that only say when, where from or in what order files arrived, or nothing at all."""
    title, note = group.title or "", group.title_note or ""
    return (group.title_kind in {"batch", "app", "meaning"}
            or title.startswith(GENERIC_TITLES)
            or title.endswith((" 작업 묶음", " 첨부 자료"))
            or note.startswith("임시 이름")
            or note in ("같은 시간대에 연속으로 저장된 작업 묶음", "같은 출처 페이지에서 함께 받은 파일")
            or (group.title_kind == "session" and "확인하세요" in note))


def name_group(study, group, embed=None, polish=None):
    members = sorted(group.members, key=lambda f: (-len(f.ocr_text), f.name))[:MAX_FILES]
    texts = [t for t in (text_of(f) for f in members) if t and sum(c.isalpha() for c in t) >= 6]
    if len(texts) < 2:
        return False
    pool, found_in = candidates(texts)
    phrase = tidy(choose(pool, texts, embed)) if found_in >= 2 else ""
    if not phrase or not specific(phrase):
        # No phrase recurs across the files: only a model reading them can name the group.
        written = polish("", texts) if polish is not None else ""
        if not written:
            return False
        group.basis = group.title_kind
        group.title = written
        group.title_kind = "content"
        group.title_note = "작은 생성형 모델이 파일 내용을 읽고 지은 이름 · 모든 단어가 파일에 있음 · 그룹 이름을 확인하세요"
        return True
    note = f"파일 내용에서 찾은 공통 표현 ({found_in}개 파일) · {phrase}"
    if polish is not None:
        better = polish(phrase, texts)
        if better and better != phrase:
            note = f"파일 내용을 읽은 작은 생성형 모델이 지은 이름 · 공통 표현 {phrase} → {better}"
            phrase = better
    group.basis = group.title_kind
    group.title = phrase
    group.title_kind = "content"
    group.title_note = note + " · 그룹 이름을 확인하세요"
    return True


def name_groups(study, stop=lambda: None, status=lambda text: None, *, use_model=False, polish=False):
    targets = [g for g in study.groups if weak(g)]
    if not targets:
        return 0
    status("파일 내용으로 묶음 이름 찾는 중")
    embed = None
    if use_model:
        try:
            from organizer.analysis.semantic import Embedder
            embed = Embedder.get()
        except Exception:
            embed = None
    writer = None
    if polish:
        from organizer.analysis import namer
        writer = namer.polisher()
    named = 0
    for group in targets:
        stop()
        named += name_group(study, group, embed, writer)
    return named
