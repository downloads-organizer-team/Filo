"""Classify first, then name groups using optional, bounded course-cover evidence."""
from pathlib import Path
from collections import defaultdict
from uuid import uuid5, NAMESPACE_URL
from time import perf_counter
from organizer.models import Study, Group
from organizer.files.scanner import scan, check_directory
from organizer.analysis.features import extract
from organizer.analysis.similarity import prepare
from organizer.analysis.matrix import build
from organizer.analysis.clustering import agglomerate
from organizer.analysis.candidates import make,assign_title
from organizer.analysis.confidence import detect
from organizer.analysis.refinement import refine, absorb_companions, summarize
from organizer.analysis.cover_series import group_by_cover_header
from organizer.analysis.constraints import Constraints
from organizer.analysis.eligibility import identify_files, eligible_groups
from organizer.analysis.existing_folders import recommend
from organizer.analysis.universal import assign_universal
from organizer.files.storage import folder_name, plan_group_folders
from organizer.analysis.scan_progress import tracked
from organizer.files import feedback

def discover_relations(root,recursive=False,deep=True,stop=lambda:None,status=lambda text:None,*,course_covers=None,roots=None,min_confidence=.7,progress=None,
                       semantic=False,photos=True,ocr=False,content_names=True,name_model=False):
    start=perf_counter()
    s=Study(Path(root).absolute(),deep)
    s.min_confidence=min_confidence
    s.roots=[Path(p).absolute() for p in roots] if roots is not None else [s.root]
    status("파일 수집 중");scan(s,recursive,stop,progress)
    status("고유 파일과 사본 확인 중");identify_files(s.files,stop,progress)
    status("파일명과 메타데이터 분석 중");extract(s.files,stop,progress)
    if photos:
        from organizer.analysis import photos as camera
        status("사진 촬영 기록 확인 중")
        for f in tracked(s.files,progress):
            stop();camera.read(f)
    if ocr:
        from organizer.analysis import ocr as reader
        reader.recognize(s,stop,status,progress)
    status("파일 비교 준비 중")
    saved=feedback.load(s.files);s.revision=saved.revision
    rules=Constraints(s.files,saved);s.rules=rules
    rules.hold.update(f.index for f in s.files if f.hold_reason)
    prepare(s)
    from organizer.analysis import signals
    signals.prepare(s)
    if photos:
        s.photo_events=camera.events(s.files)
    if any(f.ocr_text for f in s.files):
        from organizer.analysis import ocr as reader
        s.ocr_vectors,s.ocr_full=reader.vectors(s)
        reader.prune(s)
    s.meanings={}
    if semantic:
        from organizer.analysis import semantic as meaning
        try:
            s.semantic_vectors=meaning.vectors(s,stop,status)
            s.meanings=meaning.strong_pairs(s.semantic_vectors,meaning.topics(s))
        except Exception as error:
            s.semantic_note=f"PC 안 AI 모델을 쓰지 못했습니다 ({type(error).__name__})."
    build(s,stop,status,progress)
    provisional=make(s,agglomerate(s,rules,stop,status,progress),rules)
    status("후보 묶음 비교 중")
    s.groups=detect(s,provisional,rules,progress)
    refine(s,rules,stop,status,progress);absorb_companions(s,rules);group_by_cover_header(s,rules,stop,status);summarize(s)
    status("그룹 이름 정하는 중")
    for group in tracked(s.groups,progress):
        stop()
        assign_title(s,group,saved,False)
        if group.title_kind in {"activity","batch","series","photos"}:
            for file in group.members:
                if file.state=="1차 추천":file.note=group.title_note
    if content_names:
        from organizer.analysis import content_names as namer
        namer.name_groups(s,stop,status,use_model=semantic,polish=name_model)
    s.groups.sort(key=lambda g:(g.title,g.gid))
    s.ms=round((perf_counter()-start)*1000)
    return s


def _attach_duplicates(study):
    if not study.dedupe:
        return
    dups=[f for f in study.files if f.duplicate_of is not None]
    if not dups:
        return
    action_label="휴지통으로 이동" if study.dedupe_method=="trash" else "영구 삭제"
    gid=str(uuid5(NAMESPACE_URL,"duplicate/"+str(study.root)))
    group=Group(gid,"중복 사본",dups,title_kind="duplicate",
                title_note=f"해시 일치 중복 파일 · {action_label}")
    for f in dups:
        f.group=group
        f.state="중복 사본"
        f.note="대표 파일 · "+str(f.duplicate_of.path)
    study.groups.append(group)


def extension_study(root,roots,folder_mode,stop,status,progress=None,*,dedupe=False,dedupe_method="trash"):
    start=perf_counter()
    s=Study(Path(root).absolute(),False)
    s.roots=[Path(p).absolute() for p in roots] if roots else [s.root]
    s.folder_mode=folder_mode
    s.group_by="extension"
    s.dedupe=bool(dedupe)
    s.dedupe_method=dedupe_method
    status("파일 수집 중");scan(s,False,stop,progress)
    status("고유 파일과 사본 확인 중");identify_files(s.files,stop,progress)
    status("확장자 확인 중")
    saved=feedback.load(s.files)
    s.revision=saved.revision
    s.rules=Constraints(s.files,saved)
    buckets=defaultdict(list)
    for f in tracked(s.files,progress):
        f.ext=f.path.suffix[1:].lower()
        if f.hold_reason or not f.ext or f.index in s.rules.hold:
            f.note=f.hold_reason or ("사용자가 미분류로 지정" if f.ext else "확장자 없음")
            continue
        buckets[f.ext].append(f)
    status("확장자별로 묶는 중")
    for ext,members in tracked(sorted(buckets.items()),progress):
        stop()
        gid=str(uuid5(NAMESPACE_URL,"extension/"+str(s.root)+"/"+ext))
        title=folder_name(saved.names.get(gid,ext.upper()))
        g=Group(gid,title,members,title_kind="extension",title_note="확장자 · "+ext.upper())
        if folder_mode=="reuse":
            for parent in s.roots:
                try:
                    g.destination=check_directory(parent/title)
                    break
                except OSError:
                    continue
        for f in members:
            f.group=g;f.state="확장자 분류";f.note=g.title_note
        s.groups.append(g)
    _attach_duplicates(s)
    status("이동 경로 확인 중")
    plan = plan_group_folders(s,mode=folder_mode,progress=progress)
    eligible_groups(s,plan)
    s.last_plan = [item for item in plan if item.file.group is not None]
    s.groups.sort(key=lambda g:(0 if g.title_kind=="duplicate" else 1,g.title,g.gid))
    s.ms=round((perf_counter()-start)*1000)
    return s


def analyze(root,recursive=False,deep=True,stop=lambda:None,status=lambda text:None,*,course_covers=None,
            roots=None,min_confidence=.7,folder_mode="new",group_by="related",progress=None,
            dedupe=False,dedupe_method="trash",universal=False,
            semantic=False,photos=True,ocr=False,content_names=True,name_model=False):
    if dedupe_method not in ("trash","delete"):
        raise ValueError("중복 파일 처리 방식은 휴지통 이동 또는 영구 삭제 중에서 선택하세요.")
    if group_by=="extension":
        return extension_study(root,roots,folder_mode,stop,status,progress,
                               dedupe=dedupe,dedupe_method=dedupe_method)
    study = discover_relations(root,recursive,deep,stop,status,course_covers=course_covers,
                               roots=roots,min_confidence=min_confidence,progress=progress,
                               semantic=semantic,photos=photos,ocr=ocr,content_names=content_names,name_model=name_model)
    study.folder_mode = folder_mode
    study.dedupe = bool(dedupe)
    study.dedupe_method = dedupe_method
    study.universal = bool(universal)
    if folder_mode == "reuse":
        recommend(study,stop,status,progress)
    if study.universal:
        eligible_groups(study,plan_group_folders(study,mode=folder_mode))
        assign_universal(study,stop,status)
    _attach_duplicates(study)
    status("이동 경로 확인 중")
    plan = plan_group_folders(study,mode=folder_mode,progress=progress)
    eligible_groups(study,plan)
    study.last_plan = [item for item in plan if item.file.group is not None]
    summarize(study)
    study.groups.sort(key=lambda g:(0 if g.title_kind=="duplicate" else (2 if g.title_kind=="category" else 1),g.title,g.gid))
    return study
