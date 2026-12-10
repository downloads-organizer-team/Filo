"""Name patterns that link files even when their words differ.

* Framed lecture series: "[Lec01] Introduction.pdf" … "[Lec13] Fuzzing.pdf". Every
  number appears once, at least three distinct titles, numbers within one term.
* Week/period lecture notes: "1주 1차시내용.pdf", "1주 2차시내용.pdf", "2주 1차시내용.pdf".
* Versions of one document in one folder: "중간발표자료.pptx", "중간발표자료 (1).pptx",
  "졸업논문_v2.docx", "졸업논문_최종.docx". Placeholder names (무제, image) never count.
* App-stamped names (KakaoTalk_20261101_101010123.jpg, 스크린샷 2026-11-01 101010.png):
  only files saved within APP_BURST seconds of each other belong together; the app name
  alone says where a file came from, not what it is about.
* Space-separated task names: "인턴십 지원서", "인턴십 포트폴리오" share the task "인턴십";
  "시스템 보안 요약 정리" and "시스템보안.pdf" share "시스템보안". Everyday words
  (엄마, 학교, 회사 …) never name a task.
"""
from collections import defaultdict
from datetime import datetime
import re
import unicodedata

_CLOCK = r"[ _-]*(?:at\s*)?(?:(?P<ampm>오전|오후|am|pm)\s*)?(?P<h>\d{1,2})[.:_-]?(?P<mi>\d{2})[.:_-]?(?P<s>\d{2})(?:\s*(?P<ampm2>am|pm)\b)?"
_DATE = r"(?P<y>20\d{2})[-_.]?(?P<mo>\d{2})[-_.]?(?P<d>\d{2})"
APP_NAMES = (
    ("카카오톡", re.compile(r"^kakaotalk(?:_(?:photo|video|image))?_" + _DATE + _CLOCK)),
    ("스크린샷", re.compile(r"^(?:스크린샷|screenshot|screen shot|화면\s*캡처|캡처)[ _-]*" + _DATE + _CLOCK)),
    ("사진", re.compile(r"^(?:img|vid|pxl|mvimg|photo)[_ -]?" + _DATE + _CLOCK)),
    ("Zoom 녹화", re.compile(r"^gmt" + _DATE + r"-" + _CLOCK)),
)
APP_BURST = 120

FRAMED = re.compile(r"^[\[(]?\s*(lec|lecture|week|wk|ch|chap|chapter|ep|episode)[ _.-]*(\d{1,3})\s*[\])]?[ _.-]+(.*[^\W\d_].*)$", re.I)
FRAMED_MIN = 3
FRAMED_SPAN = 30
WEEK = re.compile(r"(?<!\d)(\d{1,2})\s*주\s*(?:차\s*)?(\d{1,2})\s*차시")

COPY = re.compile(r"(?:\s*\(\s*\d+\s*\)|\s*-\s*복사본(?:\s*\(\d+\))?|\s+copy(?:\s*\d+)?)\s*$", re.I)
VERSION_TAIL = re.compile(r"[ _-]*(?:v\d+|ver\s*\d*|rev\s*\d*|final|진짜\s*최종(?:본)?\d*|최종(?:본)?\d*|수정(?:본)?\d*|초안\d*)\s*$", re.I)
PLACEHOLDER = re.compile(r"(?:무제|제목\s*없음|새\s*(?:문서|폴더|파일)|untitled|image|img|screenshot|document|new|file|\d+)", re.I)

SPACE_TASK = re.compile(r"^([가-힣]{2,}[a-z0-9]*)\s+([가-힣a-z][^\s_]*)")
SPACE_GENERIC = set("""엄마 아빠 부모님 가족 동생 언니 오빠 누나 형 할머니 할아버지 친구 남친 여친 아내 남편 아이 아기
우리 내 나 저 개인 공용 기타 새 신규 오늘 내일 어제 이번 다음 지난 최근 올해 작년 내년 주말 아침 저녁
학교 학과 대학 대학교 회사 직장 집 본가 동네 병원 은행 학원 교회 회의 수업 업무 공부 생활 취미 쇼핑 구매 주문
사진 영상 동영상 음악 문서 파일 자료 메모 기록 정리 목록 리스트 계획 일정 서류 증명서 신청 안내 공지 무제 제목
팀 조 팀플 그룹 공동 최종본 버전 1차 2차 3차 상반기 하반기 1학기 2학기 학기 주간 월간 연간 분기""".split())
# Document roles: "인턴십 지원서" and "인턴십 포트폴리오" are two papers of one task.
DOC_ROLES = set("""과제 숙제 실습 강의 보고서 레포트 리포트 기말 중간 제출 제출물 프로젝트 발표 발표자료 제안서 회의록 견적서 예산
자료 요약 정리 결과 참고 안내 첨부 기록 노트 메모 실험 설명서 지원서 자기소개서 자소서 이력서 포트폴리오 계획서
신청서 동의서 확인서 증명서 명세서 계약서 영수증 초안 최종 수정 피드백 리뷰 질문 답안 해설 문제 풀이 정답""".split())


def _stem(f):
    return unicodedata.normalize("NFKC", f.path.stem).casefold().strip()


def app_stamp(stem):
    """(app label, timestamp) for names such as kakaotalk_20261101_101010123."""
    for label, pattern in APP_NAMES:
        m = pattern.match(stem)
        if not m:
            continue
        hour = int(m["h"])
        meridiem = m["ampm"] or m["ampm2"]
        if meridiem in ("오후", "pm") and hour < 12:
            hour += 12
        elif meridiem in ("오전", "am") and hour == 12:
            hour = 0
        try:
            return label, datetime(int(m["y"]), int(m["mo"]), int(m["d"]), hour, int(m["mi"]), int(m["s"])).timestamp()
        except (ValueError, OverflowError, OSError):
            return label, None
    return "", None


def family_key(stem):
    previous = None
    while previous != stem:
        previous = stem
        stem = VERSION_TAIL.sub("", COPY.sub("", stem)).strip(" _-.")
    return stem


def _runs(numbered, title_of):
    """Valid series: each number once, ≥3 numbers within FRAMED_SPAN, ≥3 distinct titles."""
    if any(len(v) != 1 for v in numbered.values()):
        return False
    numbers = sorted(numbered)
    return (len(numbers) >= FRAMED_MIN and numbers[-1] - numbers[0] <= FRAMED_SPAN
            and len({title_of(v[0]) for v in numbered.values()}) >= FRAMED_MIN)


def prepare(study):
    files = study.files
    n = len(files)
    study.sig_series = [None] * n
    study.sig_series_kind = {}
    study.sig_family = [None] * n
    study.sig_app = [("", None)] * n
    study.sig_burst = [None] * n
    study.sig_tasks = [frozenset()] * n
    study.sig_solo = [""] * n
    live = [f for f in files if not f.hold_reason]

    framed = defaultdict(lambda: defaultdict(list))
    weekly = defaultdict(lambda: defaultdict(list))
    families = defaultdict(list)
    for f in live:
        stem = _stem(f)
        m = FRAMED.match(stem)
        if m:
            framed[f.path.parent, m[1]][int(m[2])].append((m[3].strip(), f))
        w = WEEK.search(stem)
        if w:
            rest = WEEK.sub(" ", stem)
            rest = re.sub(r"[\W_]+", "", rest)
            weekly[f.path.parent, rest][(int(w[1]), int(w[2]))].append((f"{w[1]}-{w[2]}", f))
        key = family_key(stem)
        if key and key != stem and not PLACEHOLDER.fullmatch(key) and any(c.isalpha() for c in key):
            families[f.path.parent, key, f.ext].append(f)
        elif key and not PLACEHOLDER.fullmatch(key):
            families[f.path.parent, key, f.ext].append(f)
        study.sig_app[f.index] = app_stamp(stem)

    for (_, tag), numbered in framed.items():
        if _runs(numbered, lambda row: row[0]):
            members = [f for rows in numbered.values() for _, f in rows]
            sid = ("framed", min(f.index for f in members))
            for f in members:
                study.sig_series[f.index] = sid
            weeks = tag.startswith(("week", "wk"))
            study.sig_series_kind[sid] = ("주차" if weeks else "회차", sorted(numbered))
    for (_, rest), numbered in weekly.items():
        if len(numbered) >= FRAMED_MIN and all(len(v) == 1 for v in numbered.values()):
            members = [f for rows in numbered.values() for _, f in rows]
            sid = ("week", min(f.index for f in members))
            for f in members:
                study.sig_series[f.index] = sid
            study.sig_series_kind[sid] = ("주차", sorted({week for week, _ in numbered}))

    for (_, key, _), members in families.items():
        if len(members) >= 2 and any(family_key(_stem(f)) != _stem(f) for f in members):
            fid = min(f.index for f in members)
            for f in members:
                study.sig_family[f.index] = fid

    by_app = defaultdict(list)
    for f in live:
        app, stamp = study.sig_app[f.index]
        if app and stamp is not None:
            by_app[app].append((stamp, f))
    for rows in by_app.values():
        rows.sort(key=lambda r: r[0])
        run = []
        for stamp, f in rows + [(None, None)]:
            if run and (stamp is None or stamp - run[-1][0] > APP_BURST):
                if len(run) >= 2:
                    bid = min(g.index for _, g in run)
                    for _, g in run:
                        study.sig_burst[g.index] = bid
                run = []
            if f is not None:
                run.append((stamp, f))

    # Task names: a spaced head followed by a document role, or the first two words joined.
    for f in live:
        if study.sig_app[f.index][0]:
            continue
        stem = re.sub(r"[_]+", " ", family_key(_stem(f)))
        keys = set()
        m = SPACE_TASK.match(stem)
        # The first word must name the task itself: "프로젝트 보고서" and "프로젝트 회의록" share only a
        # document kind (프로젝트, 과제, 중간, 기말, 발표, 최종 ...), not a task.
        if m and m[1] not in SPACE_GENERIC and m[1] not in DOC_ROLES:
            second = re.sub(r"\d+$", "", m[2])
            if second in DOC_ROLES:
                keys.add(m[1])
            elif re.fullmatch(r"[가-힣]{2,}", second) and second not in SPACE_GENERIC:
                keys.add(m[1] + second)
        study.sig_tasks[f.index] = frozenset(keys)
        # "시스템보안.pdf" written as one word can join "시스템 보안 …" written apart.
        solo = re.sub(r"\d+$", "", stem)
        if re.fullmatch(r"[가-힣]{4,}", solo) and solo not in SPACE_GENERIC and solo not in DOC_ROLES:
            study.sig_solo[f.index] = solo


def relation(study, i, j):
    """Name to the strongest signal linking two files, or ''."""
    if not hasattr(study, "sig_series"):
        return ""
    if study.sig_series[i] is not None and study.sig_series[i] == study.sig_series[j]:
        return "series"
    if study.sig_family[i] is not None and study.sig_family[i] == study.sig_family[j]:
        return "family"
    if study.sig_burst[i] is not None and study.sig_burst[i] == study.sig_burst[j]:
        return "burst"
    if study.sig_tasks[i] & study.sig_tasks[j]:
        return "task"
    if study.sig_solo[i] in study.sig_tasks[j] or study.sig_solo[j] in study.sig_tasks[i]:
        return "task"
    return ""


SCORES = {"series": .93, "family": .95, "burst": .82, "task": .80}


def adjust(study, i, j, score):
    if not hasattr(study, "sig_series"):
        return score
    found = relation(study, i, j)
    if found:
        return max(score, SCORES[found])
    app_i, app_j = study.sig_app[i][0], study.sig_app[j][0]
    if app_i and app_i == app_j:
        # The same app on different days: unrelated saves.
        return min(score, .40)
    return score


def _spelled(members, key):
    for f in members:
        stem = unicodedata.normalize("NFKC", f.path.stem)
        if key in stem.casefold():
            start = stem.casefold().index(key)
            return stem[start:start + len(key)]
        spaced = re.search(r"\s*".join(map(re.escape, key)), stem, re.I)
        if spaced:
            return spaced.group()
    return key


def title(study, group):
    """(title, note, kind) for a group held together by one of these signals, or None."""
    if not hasattr(study, "sig_series"):
        return None
    members = group.members
    idx = [f.index for f in members]
    series = {study.sig_series[i] for i in idx}
    if len(series) == 1 and None not in series:
        label, numbers = study.sig_series_kind[next(iter(series))]
        name = "주차별 강의 자료" if label == "주차" else "회차별 자료"
        return (f"{name} ({numbers[0]}–{numbers[-1]}{'주' if label == '주차' else '회차'})",
                "파일명에서 회차 표기가 이어집니다 · 그룹 이름을 확인하세요", "series")
    family = {study.sig_family[i] for i in idx}
    if len(family) == 1 and None not in family:
        key = family_key(_stem(members[0]))
        return _spelled(members, key), "같은 문서의 여러 버전 · " + key, "versions"
    burst = {study.sig_burst[i] for i in idx}
    if len(burst) == 1 and None not in burst:
        app, stamp = study.sig_app[idx[0]]
        first = min(study.sig_app[i][1] for i in idx)
        return (f"{app} {datetime.fromtimestamp(first):%Y-%m-%d %H시 %M분}",
                "앱이 붙인 파일명의 시각이 2분 이내로 이어집니다", "app")
    # Names that already share a word are named by the main engine.
    if set.intersection(*(set(study.vectors[i].literal) for i in idx)):
        return None
    shared = frozenset.intersection(*((study.sig_tasks[i] | {study.sig_solo[i]}) - {""} for i in idx))
    if shared:
        key = max(shared, key=len)
        return _spelled(members, key), "파일명 앞에 공통으로 적힌 작업명 · " + key, "task"
    return None
