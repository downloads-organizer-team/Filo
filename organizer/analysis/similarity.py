from collections import Counter, defaultdict
from math import log, sqrt
import os
from datetime import datetime
from urllib.parse import urlsplit
from organizer.analysis.features import LEXICON, ALIASES, TASK_GENERIC, TASK_SEPARATOR, VERSION, clean, tokenize, task_name, task_prefixes, numbered_series
from organizer.analysis.profiles import profile_for
from organizer.analysis.url_origin import GENERIC_LANDING_PATHS, UrlIndex, parse_url_origin
from organizer.models import Vector
from organizer.analysis.topics import TAG, activities, activity_relation, bilingual_topics, display, opaque_format
import re

KO_PARTICLES = ("의", "은", "는", "이", "가", "을", "를", "과", "와", "에")
GENERIC_TOPIC_BLOCK = TASK_GENERIC | {
    "setup", "installer", "install", "x64", "x86", "win64", "win32", "arm64", "amd64", "amd",
    "학기", "학년도", "테스트", "test", "명단", "고사", "중간고사", "기말고사",
    "예상문제", "모듈", "유형", "coding", "solve", "result", "backup",
}

NEIGHBORS={}
for context,words in LEXICON.items():
    for word in words:
        NEIGHBORS.setdefault(ALIASES.get(word,word),set()).add(context)

def unit(values):
    length=sqrt(sum(x*x for x in values.values()))
    return {k:v/length for k,v in values.items()} if length else {}

def vector(tokens,idf):
    counts=Counter(w for w in tokens if w not in TASK_GENERIC)
    literal={w:(1+log(n))*idf.get(w,1.5) for w,n in counts.items()}
    context:dict[str,float]={}
    for w in counts:
        for link in NEIGHBORS.get(w,()):context[link]=context.get(link,0)+1+log(counts[w])
    grams=frozenset(w[k:k+2] for w in counts for k in range(len(w)-1))
    return Vector(unit(literal),unit(context),grams)

def dot(a,b):
    if not a or not b:return 0.0
    if len(a)>len(b):a,b=b,a
    total=0.0
    b_get=b.get
    for k,v in a.items():
        bv=b_get(k)
        if bv:total+=v*bv
    return 1.0 if total>1.0 else total

def channels(a,b):
    lex=dot(a.literal,b.literal)
    sem=dot(a.context,b.context)
    ag,bg=a.grams,b.grams
    char=(2*len(ag & bg)/(len(ag)+len(bg))) if ag and bg else 0.0
    return lex,sem,char

def fuse(lex,sem,char):
    # Alternative evidence channels saturate instead of counting synonyms twice.
    return 1-(1-.92*lex)*(1-.88*sqrt(sem))*(1-.43*char**2)

def source_page_key(url):
    """Keep query identifiers and reject bare generic landing pages without container IDs."""
    if not url:return None
    try:
        page=urlsplit(url)
        if page.scheme in ("http","https") and page.hostname and not page.username:
            norm_path = page.path.rstrip("/")
            if not norm_path and not page.query:
                return None
            if norm_path.casefold() in GENERIC_LANDING_PATHS and not page.query:
                return None
            return page.netloc.casefold(), norm_path, page.query
    except ValueError:
        pass

def same_source_page(a,b):
    x,y=source_page_key(a.download.source_page),source_page_key(b.download.source_page)
    return bool(x and x==y)

def task_conflict(s,i,j):
    relation=activity_relation(s.activities[i],s.activities[j])
    if relation:
        return relation < 0
    x,y=s.task_prefixes[i],s.task_prefixes[j]
    a,b=s.files[i],s.files[j]
    if not (x and y):
        return False
    if a.year and b.year and a.year!=b.year:
        return True
    if x==y:
        return False
    # If one prefix appears inside the other file's tokens (e.g. RDS_도구_적합표 vs 도구_적합표_AWS),
    # they are sub-facets of the same project rather than competing projects.
    if x in b.tokens or y in a.tokens:
        return False
    return True

def _timing_score(a, b, dl_a, dl_b, is_bulk):
    """5-level temporal proximity score (<=3m, <=15m, <=3h, <=24h, >24h)."""
    ts_a = dl_a or a.modified or a.created
    ts_b = dl_b or b.modified or b.created
    if not ts_a or not ts_b:
        return 0.0, None
    dt = abs(ts_a - ts_b)
    if dt <= 180:
        val = 1.0
    elif dt <= 900:
        val = 0.75
    elif dt <= 10800:
        val = 0.45
    elif dt <= 86400:
        val = 0.20
    else:
        val = 0.0
    if is_bulk:
        val = min(val, 0.20)
    return val, dt


def compare(s,i,j,details=False):
    a,b=s.files[i],s.files[j]
    profile=s.profile or profile_for(s.min_confidence)
    va,vb=s.vectors[i],s.vectors[j]
    lex,sem,char=channels(va,vb)
    base=fuse(lex,sem,char) if (lex or sem or char) else 0.0
    seq=bool(a.pattern and a.pattern==b.pattern and abs(a.number-b.number)<=2)
    same_dir=bool(s.parents[i] and s.parents[i]==s.parents[j])
    downloaded=s.download_times[i],s.download_times[j]
    ts_a = s.effective_ts[i] if s.effective_ts else (downloaded[0] or a.modified or a.created)
    ts_b = s.effective_ts[j] if s.effective_ts else (downloaded[1] or b.modified or b.created)
    if ts_a and ts_b:
        dt = abs(ts_a - ts_b)
        timing = 1.0 if dt <= 180 else (0.75 if dt <= 900 else (0.45 if dt <= 10800 else (0.20 if dt <= 86400 else 0.0)))
        if i in s.bulk_noise or j in s.bulk_noise:
            if timing > 0.20: timing = 0.20
        if s.flat_folder and s.flat_folder[i] and timing > 0.50:
            timing = 0.50
    else:
        dt = None
        timing = 0.0
    host=bool(a.host and a.host==b.host)
    if s.url_index is not None:
        origins = s.url_index.origins
        oi, oj = origins[i], origins[j]
        if oi is None or oj is None:
            url_sim, host_conflict, page_conflict = 0.0, False, False
        elif oi is oj:
            url_sim = s.url_index._exact_spec[i] if oi.exact_key is not None else 0.10
            host_conflict, page_conflict = False, False
        elif oi.host != oj.host:
            url_sim, host_conflict, page_conflict = 0.0, bool(oi.host and oj.host), False
        else:
            url_sim, host_conflict, page_conflict = s.url_index.relation(i, j)
    else:
        sp_match = bool(s.source_pages[i] and s.source_pages[i]==s.source_pages[j])
        url_sim, host_conflict, page_conflict = (1.0 if sp_match else 0.0), bool(a.host and b.host and a.host!=b.host), False
    source_page=bool(url_sim >= 0.40)
    task=bool(s.task_prefixes[i] and s.task_prefixes[i]==s.task_prefixes[j])
    variant=task and s.task_heads[i]!=s.task_heads[j]
    if variant and not (same_dir or timing >= 0.20 or source_page):task=False
    if task:base+=(1-base)*(.68 if variant else .55)
    version=bool((a.versions or b.versions) and a.normalized==b.normalized and s.vectors[i].literal)
    if lex >= min(0.18, profile.rare_lex):
        n_files = max(1, len(s.files))
        shared_literal = va.literal.keys() & vb.literal.keys()
        has_rare_topic = any(
            w not in GENERIC_TOPIC_BLOCK
            and 2 <= s.token_df.get(w, 0)
            and (
                (lex >= profile.rare_lex and (s.token_df.get(w, 0) / n_files) <= 0.15)
                or (lex >= 0.18 and (s.token_df.get(w, 0) / n_files) <= 0.05)
            )
            for w in shared_literal
        )
        if has_rare_topic and (a.path.parent == b.path.parent or same_dir or source_page or timing >= 0.20 or seq or a.ext == b.ext):
            base = max(base, 0.54 + 0.30 * lex)
    raw_context=(.06*seq + .045*same_dir + .08*timing + .02*host
                 + .015*bool(host and a.download.directory and a.download.directory==b.download.directory)
                 + .02*bool(s.role_sets[i]&s.role_sets[j]) + .12*version + .16*url_sim)
    context=min(0.65, raw_context * profile.context_mult)
    different_edition = a.year and b.year and a.year!=b.year and a.normalized==b.normalized
    if different_edition:base*=.55
    score=base+(1-base)*context
    if url_sim >= 0.40:
        if lex > 0 or char >= 0.35 or task or version:
            score = max(score, base + (1 - base) * (0.48 * url_sim))
        elif (url_sim >= 0.50 and not s.vectors[i].literal and not s.vectors[j].literal
              and dt is not None and dt <= 600):
            score = max(score, 0.78)
    same_session = bool(
        s.session_ids and s.session_ids[i] is not None and s.session_ids[i] == s.session_ids[j]
        and not host_conflict and not page_conflict
    )
    if same_session and profile.session_floor > 0:
        floor = profile.session_url_floor if url_sim >= 0.35 else profile.session_floor
        score = max(score, floor)
    if s.bilingual_topics[i] and s.bilingual_topics[i]==s.bilingual_topics[j] and not (a.year and b.year and a.year!=b.year):
        score=max(score,.92)
    activity=activity_relation(s.activities[i],s.activities[j])
    series=s.series_ids[i] is not None and s.series_ids[i]==s.series_ids[j]
    if series:
        score=max(score,.93)
    if activity==1:
        score=max(score,.96)
    batch=False
    if s.opaque_formats[i] or s.opaque_formats[j]:
        close_downloads=all(t is not None for t in downloaded) and abs(downloaded[0]-downloaded[1])<=300
        same_origin_creation=(downloaded==(None,None) and host and a.created and b.created
                              and abs(a.created-b.created)<=120)
        batch=bool(s.opaque_formats[i] and s.opaque_formats[i][1]>=16 and s.opaque_formats[i]==s.opaque_formats[j]
                   and a.ext==b.ext and a.path.parent==b.path.parent and (close_downloads or same_origin_creation))
        score=.82 if batch else 0.
    # Camera photos taken together: an outing, a meeting, a whiteboard (photos.py).
    events=getattr(s,"photo_events",None)
    photo=bool(events) and events[i] is not None and events[i]==events[j]
    if photo:score=max(score,.85)
    # Text read inside a screenshot names the same work as another file (ocr.py).
    from organizer.analysis.ocr import link as ocr_link
    seen=ocr_link(s,i,j)
    if seen:score=max(score,min(.85,.55+.35*seen))
    # Names with no shared word but the same meaning, e.g. 암호학 / cryptography (semantic.py).
    meaning=getattr(s,"meanings",{}).get((i,j) if i>j else (j,i),0.)
    if meaning:
        from organizer.analysis.semantic import THRESHOLD
        score=max(score,min(.80,.62+(meaning-THRESHOLD)))
    from organizer.analysis import signals
    score=signals.adjust(s,i,j,score)
    if activity<0 or task_conflict(s,i,j):score=min(score,.45)
    if details:return dict(literal=lex,semantic=sem,string=char,context=context,sequence=seq,series=series,folder=same_dir,time=timing,source=host,source_page=source_page,url_sim=url_sim,session=same_session,version=version,course=0,task=task,activity=activity==1,batch=batch,photo=photo,ocr=round(seen,3),meaning=round(meaning,3),pattern=signals.relation(s,i,j))
    return round(100*score)

def _normalize_particles(files):
    vocab = {w for f in files for w in f.tokens if len(w) >= 2}
    for f in files:
        if not f.tokens:
            continue
        updated = []
        changed = False
        for w in f.tokens:
            if len(w) >= 3 and re.fullmatch("[가-힣]+", w) and w.endswith(KO_PARTICLES) and w[:-1] in vocab:
                updated.append(w[:-1])
                changed = True
            else:
                updated.append(w)
        if changed:
            f.tokens = tuple(dict.fromkeys(updated))
            f.normalized = " ".join(f.tokens)

def _compute_sessions(study):
    """Detect focused download bursts (same parent, compatible origin, no bulk-copy noise)."""
    n = len(study.files)
    session_ids = [None] * n
    profile = study.profile
    if not profile or profile.session_floor <= 0:
        return session_ids

    by_bucket = defaultdict(list)
    for f in study.files:
        if f.hold_reason or f.index in study.bulk_noise:
            continue
        ts = study.download_times[f.index] or f.modified or f.created
        if not ts:
            continue
        p_key = os.path.normcase(os.path.abspath(f.path.parent))
        # Only activate timestamp-burst sessions in folders with real multi-hour history (not 1-second fixtures).
        if study.folder_spans.get(p_key, 0.0) < 3600:
            continue
        by_bucket[(p_key, f.host or "")].append((ts, f))

    for (_, _), entries in by_bucket.items():
        if len(entries) < 3:
            continue
        entries.sort(key=lambda row: (row[0], row[1].index))
        runs = []
        cur = [entries[0]]
        for ts, f in entries[1:]:
            prev_ts, prev_f = cur[-1]
            page_conflict = study.url_index.relation(prev_f.index, f.index)[2] if study.url_index else False
            if ts - prev_ts > profile.burst_gap or page_conflict:
                runs.append(cur)
                cur = [(ts, f)]
            else:
                cur.append((ts, f))
        runs.append(cur)
        for run in runs:
            if len(run) < 3:
                continue
            members = [f for _, f in run]
            # Skip single-second bulk fixture bursts when all files lack verified host.
            if not members[0].host and (run[-1][0] - run[0][0] < 1.0):
                continue
            sid = min(f.index for f in members)
            for f in members:
                session_ids[f.index] = sid
    return session_ids


def prepare(study):
    _normalize_particles(study.files)
    study.profile=profile_for(study.min_confidence)
    study.url_index=UrlIndex(study.files)
    study.source_pages=[source_page_key(f.download.source_page) for f in study.files]
    study.download_times=[]
    for f in study.files:
        try:
            timestamp=datetime.fromisoformat(f.download.downloaded_at)
            study.download_times.append(timestamp.timestamp() if timestamp.tzinfo else None)
        except (ValueError,OverflowError,OSError):
            study.download_times.append(None)
    # Compute 1-minute bucket counts (bulk-copy noise >= 40) and folder time spans.
    minute_buckets = defaultdict(list)
    folder_ts = defaultdict(list)
    for f in study.files:
        ts = study.download_times[f.index] or f.modified or f.created
        if not ts:
            continue
        p_key = os.path.normcase(os.path.abspath(f.path.parent))
        folder_ts[p_key].append(ts)
        minute_buckets[(p_key, int(ts // 60))].append(f.index)
    study.bulk_noise = {idx for idxs in minute_buckets.values() if len(idxs) >= 40 for idx in idxs}
    study.folder_spans = {p: (max(ts_list) - min(ts_list)) if len(ts_list) >= 2 else 0.0 for p, ts_list in folder_ts.items()}
    study.flat_folder = [study.folder_spans.get(os.path.normcase(os.path.abspath(f.path.parent)), 0.0) < 60 for f in study.files]
    study.effective_ts = [study.download_times[f.index] or f.modified or f.created or 0.0 for f in study.files]
    study.series_ids=numbered_series(study.files, study.source_pages,
                                     series_gap=study.profile.series_gap,
                                     bulk_noise=study.bulk_noise,
                                     folder_spans=study.folder_spans)
    study.session_ids=_compute_sessions(study)
    study.activities=activities(study.files)
    study.bilingual_topics=bilingual_topics(study.files)
    study.opaque_formats=[opaque_format(f.path.stem) for f in study.files]
    authors=set()
    for f in study.files:
        authors.update(re.findall(r"(?:작성자|제출자|담당자|\d+반)[ _:.-]*([가-힣]{2,4})(?![가-힣])", f.path.stem))
        authors.update(re.findall(r"(?:^|[_ (.-])([가-힣]{2,4})\s*\(\d{4,10}\)",f.path.stem))
        authors.update(re.findall(r"(?:^|[_ -])\d{6,10}[_ -]+([가-힣]{2,4})$",f.path.stem))
    study.task_prefixes=task_prefixes(study.files)
    study.task_prefixes=["" if p in authors else p for p in study.task_prefixes]
    study.task_heads=[TASK_SEPARATOR.split(VERSION.sub("",clean(f.path.stem)),maxsplit=1)[0].strip() for f in study.files]
    study.parents=[os.path.normcase(os.path.abspath(f.path.parent)) if clean(f.path.parent.name) not in
                   TASK_GENERIC|{"공용","inbox"} else "" for f in study.files]
    study.role_sets=[frozenset(f.roles) for f in study.files]
    df=Counter(w for f in study.files for w in set(f.tokens))
    study.token_df=dict(df)
    study.idf={w:1+log((len(study.files)+1)/(n+1)) for w,n in df.items()}
    study.vectors=[]
    for f,fmt in zip(study.files,study.opaque_formats):
        stem=display(f.path.stem)
        labels={tag.casefold() for tag in TAG.findall(stem)}
        if labels:
            labels.difference_update(tokenize(TAG.sub(" ",stem)))
        study.vectors.append(vector(() if fmt else (w for w in f.tokens if w not in authors and w not in labels),
                                    study.idf))
    known={p for p in study.task_prefixes if p}
    for i,f in enumerate(study.files):
        parent,_=task_name(f.path.parent.name+"_file")
        if not study.vectors[i].literal and parent in known:study.task_prefixes[i]=parent

def content_vector(study,text):
    words=tokenize(text)
    vocab=set(study.idf)|set(NEIGHBORS)
    return vector((w for w in words if w in vocab),study.idf)

def refined(study,i,j):
    base=study.primary[i][j]/100
    if (activity_relation(study.activities[i],study.activities[j])<0
            or study.opaque_formats[i] or study.opaque_formats[j] or task_conflict(study,i,j)):
        return study.primary[i][j]
    values=[]
    for changed,other in ((i,j),(j,i)):
        # A descriptive filename needs its own link to this topic. A word in
        # a long excerpt is enough to complement a blank title, not replace one.
        if changed in study.extras and (not study.vectors[changed].literal or base>=.50):
            values.append(fuse(*channels(study.extras[changed],study.vectors[other])))
    if i in study.extras and j in study.extras and base>=.50:
        values.append(fuse(*channels(study.extras[i],study.extras[j])))
    evidence=max(values,default=0)
    return round(100*(base+(1-base)*.91*evidence))
