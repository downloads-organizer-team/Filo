from dataclasses import dataclass
from organizer.analysis.candidates import cohesion
from organizer.analysis.profiles import profile_for
from organizer.models import Group
from organizer.analysis.scan_progress import tracked

@dataclass
class Ranking:
    group:Group|None=None
    affinity:float=0
    margin:float=0
    neighbor:float=0
    cohesion:float=0
    confidence:float=0
    def qualifies(self,minimum):
        p=profile_for(minimum)
        runner=self.affinity-self.margin
        required_gap=p.competitive_gap if runner>=.60 else p.gap
        return (self.group is not None and self.affinity>=p.affinity_floor
                and self.margin>=required_gap and self.confidence>=p.effective_min_conf)
    def describe(self):
        return f"가장 가까운 묶음 {self.affinity:.2f} · 차점과 차이 {self.margin:.2f} · 가까운 이웃 {self.neighbor:.2f} · 묶음 내부 {self.cohesion:.2f}"

def affinity_floor(minimum):
    return profile_for(minimum).affinity_floor

def rank(study,f,groups,rules,*,skip_small_competitors=False):
    candidates=[]
    for g in groups:
        others=[m for m in g.members if m is not f]
        if not others or any(not rules.allowed(f.index,m.index) for m in others):continue
        vals=[study.matrix[f.index][m.index]/100 for m in others]
        neighbors=sorted(vals,reverse=True)[:3]
        nearest=sum(neighbors)/len(neighbors)
        average=sum(vals)/len(vals)
        candidates.append((.65*average+.35*nearest,nearest,g))
    if not candidates:return Ranking()
    candidates.sort(key=lambda x:-x[0])
    best,nearest,g=candidates[0]
    best_viable=skip_small_competitors and (len(g.members)>=3 or any(m.index in rules.fixed for m in g.members))
    runner=0
    for score,_,cg in candidates[1:]:
        if best_viable and len(cg.members)<3 and not any(m.index in rules.fixed for m in cg.members):
            continue
        runner=score
        break
    margin=best-runner
    core=g.cohesion if len(g.members)>1 else nearest
    conf=.44*best+.20*nearest+.18*core+.18*min(1,margin/.30)
    return Ranking(g,best,margin,nearest,core,conf)

def detect(study,groups,rules,progress=None):
    from organizer.analysis.readers import SUPPORTED
    for g in groups:g.cohesion=cohesion(study.matrix,g.members)
    owners={m.index:g for g in groups for m in g.members}
    anchors=[m for g in groups for m in g.members]
    for f in tracked(study.files,progress):
        if f.hold_reason:
            f.note=f.hold_reason
            continue
        if f.index in rules.fixed:
            f.group=owners.get(f.index)
            f.state="직접 지정";f.first_band="확정";f.confidence=None
            f.note="저장한 소속 또는 같은 그룹 관계를 적용했습니다." if f.group else "사용자가 미분류로 확정했습니다."
            f.evidence="직접 지정한 소속은 추천 신뢰도 계산에서 제외합니다."
            continue
        r=rank(study,f,groups,rules,skip_small_competitors=True);f.confidence=r.confidence;f.evidence=r.describe()
        if r.qualifies(study.min_confidence) and r.group is not None and owners.get(f.index) is r.group:
            f.group=r.group;f.first_band="높음";f.state="1차 추천";f.note="이름과 이웃 파일의 관계가 같은 묶음을 지지합니다."
            if any(m is not f and study.source_pages[f.index] and study.source_pages[f.index]==study.source_pages[m.index] for m in f.group.members):
                f.note="같은 출처 페이지에서 받은 파일들과 관련성이 높습니다."
        elif groups and ((r.neighbor>=.50 if study.vectors[f.index].literal else r.affinity>=.23) or (not study.vectors[f.index].literal and f.ext in SUPPORTED and
                any(m is not f and rules.allowed(f.index,m.index) and
                    ((f.path.parent==m.path.parent and f.modified and m.modified and abs(f.modified-m.modified)<=172800) or
                     (f.download.directory and f.host==m.host and f.download.directory==m.download.directory))
                    for m in anchors))):
            f.first_band="중간";study.medium.add(f.index);f.note="묶음 간 차이가 작거나 파일명에 작업 단서가 부족합니다."
        else:f.note="관계를 뒷받침하는 단서가 부족합니다."
    for g in groups:
        g.members=[f for f in g.members if f.group is g]
        if len(g.members)==1 and g.members[0].index not in rules.fixed|rules.separate:
            f=g.members.pop();f.group=None;f.state="미분류";f.first_band="중간";study.medium.add(f.index)
        g.cohesion=cohesion(study.matrix,g.members)
    return [g for g in groups if g.members]
