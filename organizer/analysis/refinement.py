import os
from organizer.analysis.candidates import cohesion
from organizer.analysis.features import is_opaque_kakao_photo
from organizer.analysis.confidence import rank
from organizer.analysis.matrix import update
from organizer.analysis.profiles import profile_for
from organizer.analysis.readers import read,SUPPORTED
from organizer.analysis.similarity import content_vector, task_conflict
from organizer.analysis.topics import activity_relation
from organizer.analysis.scan_progress import tracked

def refine(study,rules,stop,status=lambda text:None,progress=None):
    if not study.deep or not study.groups or not study.medium:return
    status("문서 일부 확인 중")
    for i in tracked(sorted(study.medium),progress):
        stop();f=study.files[i]
        if f.ext not in SUPPORTED:
            f.excerpt_status="본문 미지원 형식";continue
        study.attempted.add(i)
        text,f.excerpt_status=read(f)
        if text:
            study.tried+=1
            v=content_vector(study,text)
            if v.literal or v.context:study.extras[i]=v
    if study.extras:
        status("문서 유사도 갱신 중")
        update(study,stop,progress)
    # Freeze confident anchors. Competing ambiguous files cannot promote one another.
    plans=[]
    status("문서 확인 결과 반영 중")
    for i in tracked(study.medium,progress):
        stop();f=study.files[i];r=rank(study,f,study.groups,rules)
        f.confidence=r.confidence;f.evidence=r.describe()
        if i in study.extras and r.qualifies(study.min_confidence):plans.append((r.confidence,i,r.group))
    for conf,i,g in sorted(plans,key=lambda row:(-row[0],row[1])):
        if any(not rules.allowed(i,m.index) for m in g.members):continue
        f=study.files[i];f.group=g;f.state="2차 추천";f.note="문서 일부를 반영한 뒤 이 묶음과의 관련도가 높아졌습니다."
        g.members.append(f);study.rescued+=1


def absorb_companions(study, rules):
    """Absorb unclassified companion files saved strictly within an anchor group's active download window."""
    profile = study.profile or profile_for(study.min_confidence)
    pad = profile.companion_pad
    if pad <= 0 or not study.groups:
        return

    # Build time windows for anchor groups (>= 3 members, same parent folder).
    windows = []
    for g in study.groups:
        if len(g.members) < 3 or g.title_kind in {"duplicate", "category", "extension"}:
            continue
        parents = {os.path.normcase(os.path.abspath(m.path.parent)) for m in g.members}
        if len(parents) != 1:
            continue
        p_key = next(iter(parents))
        if any(study.opaque_formats[m.index] for m in g.members):
            continue
        stamps = [study.download_times[m.index] or m.modified or m.created for m in g.members]
        stamps = [t for t in stamps if t]
        if len(stamps) < 3:
            continue
        # Only absorb companions in folders with real multi-hour history (not 1-second fixtures).
        if study.folder_spans.get(p_key, 0.0) < 3600:
            continue
        if all(m.index in study.bulk_noise for m in g.members):
            continue
        t_min, t_max = min(stamps), max(stamps)
        # Only absorb into real multi-second acquisition sessions (1s .. series_gap), not identical-timestamp zip extracts or year-long folders.
        if t_max - t_min < 1.0 or t_max - t_min > max(profile.series_gap, 14400):
            continue
        if any(m.index in rules.fixed for m in g.members):
            continue
        windows.append((g, p_key, t_min, t_max))

    if not windows:
        return

    for f in study.files:
        if (f.group is not None or f.hold_reason or study.opaque_formats[f.index] or is_opaque_kakao_photo(f)
                or f.index in (rules.fixed | rules.hold | study.bulk_noise)):
            continue
        ts = study.download_times[f.index] or f.modified or f.created
        if not ts:
            continue
        p_key = os.path.normcase(os.path.abspath(f.path.parent))
        matches = []
        for g, gp, t_min, t_max in windows:
            if gp != p_key or not (t_min - pad <= ts <= t_max + pad):
                continue
            if any(not rules.allowed(f.index, m.index) for m in g.members):
                continue
            if any(task_conflict(study, f.index, m.index) or activity_relation(study.activities[f.index], study.activities[m.index]) < 0
                   for m in g.members):
                continue
            if study.url_index is not None:
                if any(study.url_index.relation(f.index, m.index)[1] or study.url_index.relation(f.index, m.index)[2]
                       for m in g.members):
                    continue
            matches.append(g)
        if len(matches) == 1:
            g = matches[0]
            f.group = g
            f.state = "1차 추천"
            f.note = "같은 시간대 작업 묶음과 함께 저장된 동반 파일입니다."
            g.members.append(f)


def summarize(study):
    for g in study.groups:
        g.cohesion=0 if (g.title_kind in {"duplicate","category","extension"} or not study.matrix) else cohesion(study.matrix,g.members)
        scores=[f.confidence for f in g.members if f.confidence is not None]
        g.confidence=sum(scores)/len(scores) if scores else None
