"""Complete-link agglomeration with a reciprocal nearest-neighbour chain + rare-topic sibling merge."""
from collections import Counter
from organizer.analysis.profiles import profile_for
from organizer.analysis.readers import SESSION_LABEL
from organizer.analysis.similarity import GENERIC_TOPIC_BLOCK, task_conflict
from organizer.analysis.topics import activity_relation


def _is_rare_project_token(study, token, rare_cap):
    if token in GENERIC_TOPIC_BLOCK or token.isdecimal() or SESSION_LABEL.fullmatch(token):
        return False
    has_ko = any('\uac00' <= ch <= '\ud7a3' for ch in token)
    if (has_ko and len(token) < 2) or (not has_ko and len(token) < 3):
        return False
    return 2 <= study.token_df.get(token, 0) <= rare_cap


def _signature_rare_tokens(study, cluster, rare_cap):
    counts = Counter(w for i in cluster for w in study.vectors[i].literal)
    need = max(2, int(0.80 * len(cluster) + 0.9999))
    return {w for w, c in counts.items() if c >= need and _is_rare_project_token(study, w, rare_cap)}


def _cluster_years(study, cluster):
    return {study.files[i].year for i in cluster if study.files[i].year}


def _compatible_merge(study, c1, c2, rules):
    y1, y2 = _cluster_years(study, c1), _cluster_years(study, c2)
    if len(y1) == 1 and len(y2) == 1 and y1 != y2:
        return False
    for i in c1:
        for j in c2:
            if not rules.allowed(i, j):
                return False
            if activity_relation(study.activities[i], study.activities[j]) < 0:
                return False
            if task_conflict(study, i, j):
                return False
    return True


def _mean_cross_sim(study, c1, c2):
    total = sum(study.matrix[i][j] for i in c1 for j in c2)
    return total / (len(c1) * len(c2))


def merge_sibling_clusters(study, clusters, rules):
    """Merge fragmented sibling clusters sharing a rare project token, then pull matching singletons."""
    if not clusters:
        return clusters
    rare_cap = min(40, max(2, int(0.15 * len(study.files))))
    merge_floor = max(34, round(100 * (profile_for(study.min_confidence).cutoff - 0.12)))
    working = [list(c) for c in clusters]

    while True:
        sigs = [_signature_rare_tokens(study, c, rare_cap) for c in working]
        best_pair = None
        best_score = merge_floor - 1e-9
        for a in range(len(working)):
            if not sigs[a]:
                continue
            for b in range(a + 1, len(working)):
                if not sigs[b] or sigs[a].isdisjoint(sigs[b]):
                    continue
                if not _compatible_merge(study, working[a], working[b], rules):
                    continue
                score = _mean_cross_sim(study, working[a], working[b])
                if score > best_score:
                    best_score = score
                    best_pair = (a, b)
        if best_pair is None:
            break
        a, b = best_pair
        working[a].extend(working[b])
        working.pop(b)

    # Pull orphan singleton files that share a cluster's rare signature token and match unambiguously.
    assigned = {i for c in working for i in c}
    sigs = [_signature_rare_tokens(study, c, rare_cap) for c in working]
    for f in study.files:
        k = f.index
        if k in assigned or f.hold_reason or k in rules.fixed or k in rules.hold:
            continue
        f_tokens = set(study.vectors[k].literal.keys())
        if not f_tokens:
            continue
        matches = []
        for idx, c in enumerate(working):
            if len(c) < 2 or not sigs[idx] or sigs[idx].isdisjoint(f_tokens):
                continue
            if not _compatible_merge(study, [k], c, rules):
                continue
            score = _mean_cross_sim(study, [k], c)
            if score >= merge_floor:
                matches.append((score, idx))
        if len(matches) == 1:
            working[matches[0][1]].append(k)
            assigned.add(k)

    return [sorted(c) for c in working]


def supported_pair(study,i,j):
    url_sim = study.url_index.relation(i, j)[0] if study.url_index else 0.0
    same_session = (study.session_ids and study.session_ids[i] is not None
                    and study.session_ids[i] == study.session_ids[j])
    return (activity_relation(study.activities[i],study.activities[j])==1
            or study.opaque_formats[i] and study.opaque_formats[j]
            or study.task_prefixes[i] and study.task_prefixes[i]==study.task_prefixes[j]
            or (study.series_ids[i] is not None and study.series_ids[i]==study.series_ids[j])
            or same_session
            or url_sim >= 0.45
            or (study.source_pages[i] and study.source_pages[i]==study.source_pages[j])
            or not study.vectors[i].literal.keys().isdisjoint(study.vectors[j].literal)
            or _extra_pair(study,i,j))

def _extra_pair(study,i,j):
    """Photos taken together, screenshot text naming a file, or names with the same meaning."""
    events=getattr(study,"photo_events",None)
    if events and events[i] is not None and events[i]==events[j]:return True
    from organizer.analysis import signals
    if signals.relation(study,i,j):return True
    if (i,j) in getattr(study,"meanings",{}) or (j,i) in getattr(study,"meanings",{}):return True
    from organizer.analysis.ocr import link
    return link(study,i,j)>0

def agglomerate(study,rules,stop,status=lambda text:None,progress=None):
    cutoff=round(100*profile_for(study.min_confidence).cutoff)
    units=[remaining for unit in rules.units.values() if (remaining:=[i for i in unit if i not in rules.hold])]
    count=len(units)
    status("군집 간 거리 계산 중")
    pairs=count*(count-1)//2
    if progress:
        progress(0,pairs)
    # A forbidden edge stays zero under the minimum update for complete linkage.
    dist=[bytearray(count) for _ in units]
    for i,members in enumerate(units):
        stop()
        for j in range(i):
            score=min((study.matrix[a][b] if rules.allowed(a,b) else 0)
                      for a in members for b in units[j])
            dist[i][j]=dist[j][i]=score
        if progress:
            progress(i*(i+1)//2,pairs)
    active=set(range(count));chain=[];result=[]
    status("계층 군집화 중")
    if progress:
        progress(0,count)
    while active:
        stop()
        if not chain:chain.append(min(active))
        a=chain[-1];previous=chain[-2] if len(chain)>1 else None
        candidates=(b for b in active if b!=a)
        b=max(candidates,key=lambda k:(dist[a][k],k==previous,-k),default=None)
        if b is None or dist[a][b]<cutoff:
            result.append(units[a]);active.remove(a);chain.pop()
        elif b==previous:
            del chain[-2:]
            active.remove(a);units[b].extend(units[a])
            for k in active:
                if k!=b:dist[b][k]=dist[k][b]=min(dist[a][k],dist[b][k])
        else:
            chain.append(b)
            continue
        if progress:
            progress(count-len(active),count)
    raw = [sorted(u) for u in result if len(u)>2 or any(i in rules.fixed for i in u)
           or (len(u)==2 and (any(i in rules.separate for i in u) or supported_pair(study,*u)))]
    return merge_sibling_clusters(study, raw, rules)
