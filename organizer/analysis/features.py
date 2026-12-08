import json
import os
import re
import unicodedata
from collections import defaultdict
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit
from organizer.models import DownloadContext
from organizer.analysis.scan_progress import tracked

LEXICON = json.loads(Path(__file__).with_name("terms.json").read_text(encoding="utf-8"))
ROLES = set("과제 실습 강의 보고서 기말 중간 제출물 프로젝트 발표 제안서 회의록 견적 예산 자료 요약 결과 참고 사진 안내 파일 첨부 정리 기록 노트 메모 실험 설명서 lab lecture report project assignment homework final notes note draft slides proposal budget".split())
GENERIC = set("개론 개요 기초 입문 분석 문서 수업 계획서 소개 강의소개 강의계획서 과목소개 공통 제목없음 scan img dsc untitled document screenshot data 파일 appendix appendix1 chap chapter ch week wk lec practice introduction syllabus orientation".split()) | ROLES
COMMON_PREFIXES={"다운로드","download","downloads","screenshot","스크린샷","image","이미지","제목 없음","attachment","kakaotalk"}
# A document type describes its purpose across many unrelated clients and projects.
DOCUMENT_TYPES={"영수증","청구서","견적서","발주서","납품서","인수증","계약서","명세서","신청서",
                "receipt","invoice","quotation","estimate","contract","statement","form","forms","application",
                "documents","minutes","memo"}
TASK_GENERIC=COMMON_PREFIXES|GENERIC|DOCUMENT_TYPES|{"여행","travel","trip","vacation","holiday","업무","작업","받은 파일",
    "항공권","숙소","예약","숙소예약","일정","일정표","itinerary","booking","reservation","ticket","hotel",
    "무제","제목없음","제목","없음","붙임","별첨","양식","제출","작성자","사본","강의자료","작성","제출자"}
ALIASES = {"춘계축제":"봄축제","봄축전":"봄축제","dataanalytics":"데이터분석","springfestival":"봄축제","와이어샤크":"wireshark","packet":"패킷","network":"네트워크","networking":"네트워크","nutrition":"영양학","protein":"단백질","carbohydrate":"탄수화물"}
VERSION = re.compile(r"\(\s*\d+\s*\)|진짜\s*최종(?:본)?\d*|최종(?:본)?\d*|수정(?:본)?\d*|(?<![a-z])(?:final|copy|version|ver|rev|v)\s*\d*(?![a-z])",re.I)
KAKAO_AUTO_PREFIX = re.compile(r"^kakaotalk[_ -](?:19|20)\d{6}[_ -]?\d{5,9}(?:[_ -]\d{1,3})?(?=$|[_ -])", re.I)
PHOTO_EXTS = {"jpg", "jpeg", "png", "heic", "heif"}

def is_kakao_photo(file):
    return file.ext in PHOTO_EXTS and bool(KAKAO_AUTO_PREFIX.match(file.path.stem))

def is_opaque_kakao_photo(file):
    return is_kakao_photo(file) and not file.tokens
TASK_SEPARATOR = re.compile(r"\s*_+\s*|\s+[-–—]\s+")
PREFIX = re.compile(r"^\s*(\d{1,3}(?:[-.]\d{1,2})?)(?=[\s_.-]|$)")
SERIES = re.compile(r"(?:(\d{1,3})\s*(주차|회차|강(?!의)|장(?![가-힣]))|(챕터)[ _.-]*(\d{1,3})|(?<![a-z0-9])(week|wk|w|lecture|lec|chapter|chap|ch|practice|episode|ep)[ _.-]*(\d{1,3}))(?!\d)")
BARE_SERIES = re.compile(r"^\s*(\d{1,2})([\s_.-]+)(.+)$")
YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")
ROLE_NUM = re.compile(r"^([가-힣a-z]+)\d+$")
ATOMS = re.compile(r"[a-z]+[0-9]*|[가-힣]+[a-z0-9]*|[0-9]+|[^\W_]+",re.I)
TERMS = {w for ws in LEXICON.values() for w in ws}
SPLIT = re.compile("("+"|".join(map(re.escape,sorted({w for w in TERMS|ROLES|GENERIC if re.fullmatch("[가-힣]+",w) and len(w)>=2},key=lambda w:(-len(w),w))))+")")

def clean(text):
    text=unicodedata.normalize("NFKC",text).casefold()
    return re.sub(r"spring[ _-]+festival","springfestival",re.sub(r"data[ _-]+analytics","dataanalytics",text))

def tokenize(text):
    result=[]
    for word in ATOMS.findall(clean(text)):
        if word in ALIASES:word=ALIASES[word]
        # Keep identifiers such as 프로젝트A and 과제01 intact.
        chunks = SPLIT.split(word) if re.fullmatch("[가-힣]+",word) else [word]
        for part in chunks:
            if len(part)<2 or part.isdecimal() or re.fullmatch(r"(img|dsc|scan|untitled|무제)\d+",part):continue
            m = ROLE_NUM.match(part)
            if m and m[1] in (ROLES | GENERIC):
                part = m[1]
            result.append(ALIASES.get(part,part))
    return result

def filename(f):
    text=clean(f.path.stem);f.ext=f.path.suffix.lower().lstrip(".")
    # KakaoTalk's generated date/time and optional image number identify neither
    # a chat room nor a topic. Keep only a meaningful suffix if one was supplied.
    if match := KAKAO_AUTO_PREFIX.match(text):
        text=text[match.end():].strip(" _-")
        if re.fullmatch(r"(?:(?:복사본|copy)(?:\s*\(\d+\))?[ _-]*)+", text):
            text=""
    f.versions=tuple(m.group().strip() for m in VERSION.finditer(text))
    text=VERSION.sub(" ",text)
    f.numbers=tuple(re.findall(r"\d+(?:-\d+)?",text))
    yr=YEAR.search(text);f.year=int(yr[1]) if yr else None
    f.academic_year=None
    s=SERIES.search(text);pre=PREFIX.match(text)
    if s:
        tag=s[2] or s[3] or s[5];f.sequence=s[0];f.number=int(s[1] or s[4] or s[6])
        f.pattern="주차" if tag in {"주차","week","wk","w"} else "강의" if tag in {"강","lecture","lec"} else "회차"
        text=text[:s.start()]+" "+text[s.end():]
    elif pre:
        f.sequence=pre[1];f.pattern="순번";f.number=int(re.split(r"[.-]",pre[1])[0]);text=text[pre.end():]
    else:
        tail=re.search(r"(?:[\s_.-]|(?P<stem>[a-z가-힣]{2,}))(\d{1,3})$",text.strip())
        if tail and tail["stem"] not in {"과제","프로젝트","팀","team","prj","project","img","dsc","scan"}:
            f.sequence=tail[2];f.number=int(tail[2]);f.pattern="순번"
            text=text[:tail.start(2)]
    text=YEAR.sub(" ",text)
    words=tokenize(text)
    f.tokens=tuple(dict.fromkeys(words))
    f.normalized=" ".join(words)
    roles=[x for x in words if x in ROLES]
    if s and s[5]=="practice":roles.append("실습")
    if any(v.startswith("final") for v in f.versions):roles.append("final")
    f.roles=tuple(dict.fromkeys(roles))

def task_name(stem):
    if KAKAO_AUTO_PREFIX.match(clean(stem)):
        return "",""
    parts=TASK_SEPARATOR.split(VERSION.sub("",clean(stem)),maxsplit=1)
    if len(parts)!=2:return "",""
    head,tail=(p.strip() for p in parts)
    # A role suffix can vary while the identifying place or project stays intact.
    name=re.sub(r"\s*여행$","",head).strip() if head.endswith("여행") else head
    words=set(tokenize(name))-TASK_GENERIC
    if (len(name)>=2 and head not in TASK_GENERIC and words and not SERIES.search(head) and not head[:1].isdigit()
            and any(c.isalpha() for c in tail) and re.fullmatch(r"[\w -]+",head)):
        return name,tail
    return "",""

def task_prefixes(files):
    """Recognize a repeated task name before a delimiter across distinct deliverables."""
    prefixes=[]
    tails={}
    for f in files:
        prefix,tail=task_name(f.path.stem)
        if prefix:tails.setdefault(prefix,set()).add(tail)
        prefixes.append(prefix)
    return [p if p and len(tails[p])>=2 else "" for p in prefixes]


def _split_time_sessions(items, gap):
    """Split (file, payload) entries into contiguous time sessions with max step `gap` seconds."""
    dated = []
    undated = []
    for f, payload in items:
        ts = f.modified or f.created
        if ts:
            dated.append((ts, f, payload))
        else:
            undated.append((f, payload))
    sessions = []
    if dated:
        dated.sort(key=lambda row: (row[0], row[1].index))
        cur = [(dated[0][1], dated[0][2])]
        prev_ts = dated[0][0]
        for ts, f, payload in dated[1:]:
            if ts - prev_ts > gap:
                sessions.append(cur)
                cur = [(f, payload)]
            else:
                cur.append((f, payload))
            prev_ts = ts
        sessions.append(cur)
    if undated:
        sessions.append(undated)
    return sessions


def _mark_explicit_slots(slots, named, has_origin, result):
    if any(len({title for title, _ in rows}) != 1 for rows in slots.values()):
        return False
    supported = sorted(n for n, rows in slots.items() if named or has_origin or len({f.ext for _, f in rows}) >= 2)
    found = False
    for _, run in groupby(enumerate(supported), key=lambda pair: pair[1] - pair[0]):
        numbers = [number for _, number in run]
        if len(numbers) < 3:
            continue
        formats = [{f.ext for _, f in slots[n]} for n in numbers]
        if not named and not has_origin and len(set.intersection(*formats)) < 2:
            continue
        if len({slots[n][0][0] for n in numbers}) < 3:
            continue
        members = [f for n in numbers for _, f in slots[n]]
        series_id = min(f.index for f in members)
        for f in members:
            if result[f.index] is None:
                result[f.index] = series_id
        found = True
    return found


def numbered_series(files, source_pages=None, series_gap=14400, bulk_noise=None, folder_spans=None):
    """Find runs with an unambiguous episode title — both explicit markers and bare 1, 2, 3..n prefixes."""
    bulk_noise = bulk_noise or set()
    folder_spans = folder_spans or {}
    buckets = defaultdict(lambda: defaultdict(list))
    for f in files:
        if f.hold_reason or not f.ext or f.number is None:
            continue
        stem = VERSION.sub(" ", clean(f.path.stem))
        marker = SERIES.search(stem)
        if not marker:
            continue
        prefix = stem[:marker.start()].strip(" ._-")
        title = re.sub(r"[\W_]+", "", stem[marker.end():])
        if not title or not any(c.isalpha() for c in title):
            continue
        tag = marker[2] or marker[3] or marker[5]
        named = bool(set(tokenize(prefix)) - TASK_GENERIC)
        sp = source_pages[f.index] if source_pages else None
        origin = sp if (not named and sp) else None
        buckets[f.path.parent, prefix, tag, origin][f.number].append((title, f))

    result = [None] * len(files)
    for (_, prefix, _, origin), slots in buckets.items():
        named = bool(set(tokenize(prefix)) - TASK_GENERIC)
        if not _mark_explicit_slots(slots, named, bool(origin), result):
            # If slot collisions came from different dates, split by time session and retry each session.
            if not named and any(len({title for title, _ in rows}) != 1 for rows in slots.values()):
                flat = [(f, (num, title)) for num, rows in slots.items() for title, f in rows]
                for session in _split_time_sessions(flat, series_gap):
                    if len(session) < 3:
                        continue
                    sub_slots = defaultdict(list)
                    for f, (num, title) in session:
                        sub_slots[num].append((title, f))
                    _mark_explicit_slots(sub_slots, False, bool(origin), result)

    # Bare leading-number series (e.g., "01_...", "1. ...", "1 ... n")
    # Partition by time session FIRST so older files with the same number (e.g. 03_old.pdf) never collide.
    bare_raw = defaultdict(list)
    for f in files:
        if f.hold_reason or not f.ext or result[f.index] is not None:
            continue
        stem = VERSION.sub(" ", clean(f.path.stem)).strip()
        m = BARE_SERIES.match(stem)
        if not m:
            continue
        raw_num, sep, rest = m[1], m[2], m[3].strip()
        num = int(raw_num)
        title = re.sub(r"[\W_]+", "", rest)
        if not title or not any(c.isalpha() for c in title):
            continue
        delim = "_" if "_" in sep else "." if "." in sep else "-" if "-" in sep else " "
        padded = len(raw_num) >= 2 and raw_num.startswith("0")
        bare_raw[(f.path.parent, delim, padded, f.ext)].append((f, (num, title)))

    for (parent, _, _, _), entries in bare_raw.items():
        if len(entries) < 3:
            continue
        p_key = os.path.normcase(os.path.abspath(parent))
        span = folder_spans.get(p_key, 0.0)
        for session in _split_time_sessions(entries, series_gap):
            if len(session) < 3:
                continue
            slots = defaultdict(list)
            for f, (num, title) in session:
                slots[num].append((title, f))
            clean_slots = {n: rows for n, rows in slots.items() if len({t for t, _ in rows}) == 1}
            if len(clean_slots) < 3:
                continue
            ordered = sorted(clean_slots)
            runs = []
            cur = [ordered[0]]
            for n in ordered[1:]:
                if n - cur[-1] <= 2:
                    cur.append(n)
                else:
                    runs.append(cur)
                    cur = [n]
            runs.append(cur)
            for numbers in runs:
                if len(numbers) < 3:
                    continue
                members = [f for n in numbers for _, f in clean_slots[n]]
                if len({clean_slots[n][0][0] for n in numbers}) < 3:
                    continue
                # Reject mixed different hosts inside a bare numbered series.
                hosts = {f.host for f in members if f.host}
                if len(hosts) > 1:
                    continue
                sps = {source_pages[f.index] for f in members if source_pages and source_pages[f.index]}
                has_same_page = len(sps) == 1 and all(source_pages and source_pages[f.index] for f in members)
                stamps = [f.modified or f.created for f in members if (f.modified or f.created)]
                not_bulk = not all(f.index in bulk_noise for f in members)
                tight_session = (
                    len(stamps) == len(members)
                    and not_bulk
                    and ((max(stamps) - min(stamps) <= 600) or (span >= 3600 and max(stamps) - min(stamps) <= max(series_gap * 2, 14400)))
                )
                common_tokens = set.intersection(*(set(f.tokens) - TASK_GENERIC for f in members))
                if not (has_same_page or tight_session or common_tokens):
                    continue
                series_id = min(f.index for f in members)
                for f in members:
                    if result[f.index] is None:
                        result[f.index] = series_id
    return result

def zone_transfer(path):
    if os.name!="nt":return {}
    try:
        with open(str(path)+":Zone.Identifier","rb") as stream:data=stream.read(32768)
        enc="utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig"
        return dict(line.split("=",1) for line in data.decode(enc,errors="replace").splitlines() if "=" in line)
    except (OSError,ValueError):return {}


def download_context(f):
    if f.offline:return
    values=zone_transfer(f.path)
    if not values:return
    try:
        for field in ("HostUrl","ReferrerUrl"):
            url=values.get(field,"");uri=urlsplit(url)
            if uri.scheme in ("http","https") and uri.hostname:
                chunks=uri.path.strip("/").split("/")
                f.download=DownloadContext(url,uri.hostname.casefold(),directory="/".join(chunks[:-1]) if len(chunks)>2 else "",
                                           source_page=values.get("ReferrerUrl",""))
                return
    except (OSError,ValueError):pass

def extract(files,stop,progress=None):
    for f in tracked(files,progress):
        stop();filename(f);download_context(f)
