from collections import Counter
import re
from uuid import uuid5, NAMESPACE_URL
from organizer.analysis.features import LEXICON, SERIES, VERSION, clean
from organizer.models import Group
from organizer.analysis.readers import SESSION_LABEL


def _series_prefix_title(members):
    prefixes = []
    for f in members:
        stem = VERSION.sub(" ", f.path.stem)
        m = SERIES.search(clean(stem))
        if not m:
            return ""
        pre = stem[:m.start()].strip(" _-.[]()")
        if not pre:
            return ""
        prefixes.append(pre)
    if prefixes and len({p.casefold() for p in prefixes}) == 1:
        return prefixes[0]
    return ""

def _representative(study,members):
    if not getattr(study,"semantic_vectors",None):return None
    from organizer.analysis.semantic import representative
    return representative(study,members)

def assign_title(study,group,rules,read_covers=False):
    if group.gid in rules.names:
        group.title,group.title_note=rules.names[group.gid],"사용자가 지정한 그룹 이름"
        group.title_kind="manual"
        return
    if group.title_kind=="header" and group.title:
        return
    events=getattr(study,"photo_events",None)
    if events and events[group.members[0].index] is not None and len({events[f.index] for f in group.members})==1:
        if not set.intersection(*(set(study.vectors[f.index].literal) for f in group.members)):
            from organizer.analysis.photos import title as photo_title
            group.title,group.title_note=photo_title(group.members)
            group.title_kind="photos"
            return
    from organizer.analysis import signals
    found=signals.title(study,group)
    if found:
        group.title,group.title_note,group.title_kind=found
        return
    activities=[study.activities[f.index] for f in group.members]
    named_activity=all(activities) and len({a.title.casefold() for a in activities})==1
    if named_activity:
        activity=activities[0]
        editions={a.edition for a in activities if a.edition}
        suffix=" "+next(iter(editions))+"기" if activity.kind=="프로그램" and len(editions)==1 else ""
        group.title=activity.title+suffix
        group.title_kind="activity"
        group.title_note=f"파일명에 공통으로 적힌 {activity.kind} · {group.title}"
        return
    if all(study.opaque_formats[f.index] for f in group.members) and all(
            study.primary[a.index][b.index]>=82 for i,a in enumerate(group.members) for b in group.members[:i]):
        from datetime import datetime
        recorded=all(study.download_times[f.index] is not None for f in group.members)
        stamp=datetime.fromtimestamp(min(study.download_times[f.index] if recorded else f.created for f in group.members))
        group.title=stamp.strftime("%Y-%m-%d %H시 %M분 다운로드")
        group.title_kind="batch"
        group.title_note=("형식이 같은 긴 식별자 · 기록된 다운로드 시각 차이 5분 이내" if recorded
                          else "형식이 같은 긴 식별자 · 같은 다운로드 사이트와 2분 이내의 파일 생성 시각")
        return
    vectors=[study.vectors[f.index] for f in group.members]
    literal=Counter(k for vec in vectors for k in vec.literal if not SESSION_LABEL.fullmatch(k))
    shared=[k for k,n in literal.items() if n==len(vectors)]
    series_prefix=_series_prefix_title(group.members)
    if series_prefix:
        group.title=series_prefix
        group.title_kind="filename"
        group.title_note="파일명 회차 앞에 반복된 이름 · "+group.title
        return
    series={study.series_ids[f.index] for f in group.members}
    if len(series)==1 and None not in series:
        if shared:
            from organizer.analysis.topics import common_phrase
            phrase=common_phrase(group.members,shared)
            group.title=phrase or min(shared,key=lambda k:(-study.idf.get(k,0),k))
            group.title_kind="topic"
            group.title_note="연속된 순번과 공통 주제 · "+group.title
            return
        numbers=sorted({f.number for f in group.members if f.number is not None})
        pat=group.members[0].pattern
        label="주차" if pat=="주차" else "회차" if pat in {"회차","강의"} else "연번"
        span=f" ({numbers[0]}–{numbers[-1]})" if len(numbers)>=2 else ""
        group.title=f"{label} 자료{span}" if label=="연번" else f"{label}별 자료 ({numbers[0]}–{numbers[-1]}{label})"
        group.title_kind="series"
        group.title_note="파일명에서 순번이 이어지고 자료 구성이 반복됩니다."
        return
    phrases={study.bilingual_topics[f.index] for f in group.members}
    if len(phrases)==1 and all(phrases):
        group.title=next(iter(phrases))
        group.title_note="파일명에 반복된 한영 병기와 공통 주제 · "+group.title
        return
    context=Counter(k for vec in vectors for k in vec.context)
    group.title_note="파일명에서 추정한 작업 · 그룹 이름을 확인하세요"
    if shared:
        from organizer.analysis.topics import common_phrase
        phrase=common_phrase(group.members,shared)
        group.title=phrase or min(shared,key=lambda k:(-study.idf.get(k,0),k))
        group.title_note="모든 파일 이름에 공통으로 나타난 주제 · "+group.title
    elif context:
        group.title=max(context,key=lambda k:(context[k],len(LEXICON[k])))
    elif (picked:=_representative(study,group.members)):
        group.title=picked
        group.title_kind="meaning"
        group.title_note="PC 안 AI가 고른 대표 주제 · 그룹 이름을 확인하세요"
    else:
        topics=[]
        for token,_ in literal.most_common(2):
            spelling=next((m.group() for f in group.members
                           if (m:=re.search(re.escape(token),f.path.stem,re.I))),token)
            topics.append(spelling)
        if not topics and all(study.source_pages[f.index] for f in group.members) and len({study.source_pages[f.index] for f in group.members})==1:
            host=group.members[0].host
            group.title=f"{host} 첨부 자료" if host else "출처별 자료"
            group.title_note="같은 출처 페이지에서 함께 받은 파일"
        elif study.session_ids and len({study.session_ids[f.index] for f in group.members if study.session_ids[f.index] is not None})==1 and all(study.session_ids[f.index] is not None for f in group.members):
            from datetime import datetime
            host=next((f.host for f in group.members if f.host),"")
            ts=min((f.created or f.modified for f in group.members if (f.created or f.modified)),default=0)
            date_tag=datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""
            if topics:
                group.title=" · ".join(topics)
            elif host:
                group.title=f"{host} 작업 묶음"
            elif date_tag:
                group.title=f"{date_tag} 작업 묶음"
            else:
                group.title="연속 작업 묶음"
            group.title_note="같은 시간대에 연속으로 저장된 작업 묶음"
        else:
            group.title=" · ".join(topics) or "이름 미정"
            group.title_note="임시 이름 · 그룹 이름을 직접 정할 수 있어요"

def make(study,clusters,constraints):
    groups=[]
    for ids in clusters:
        members=[study.files[i] for i in ids]
        pinned=next((constraints.pinned[constraints.component[i]] for i in ids if constraints.component[i] in constraints.pinned),None)
        gid=pinned or str(uuid5(NAMESPACE_URL,"moa/"+"|".join(sorted(f.uid for f in members))))
        groups.append(Group(gid,"",members))
    return groups

def cohesion(matrix,members):
    n=len(members)
    if n<2:return 0.
    return sum(matrix[a.index][b.index] for i,a in enumerate(members) for b in members[:i])/(100*n*(n-1)/2)
