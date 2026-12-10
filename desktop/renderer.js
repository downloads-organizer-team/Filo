"use strict";
const $=selector=>document.querySelector(selector);
const esc=value=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon=name=>'<i aria-hidden="true" class="ph ph-'+name+'"></i>';
const btn=(action,label,glyph="",primary=false)=>'<button class="btn'+(primary?" primary":"")+'" data-action="'+action+'">'+(glyph?icon(glyph):"")+esc(label)+'</button>';
const ib=(action,glyph,label,disabled=false)=>'<button class="icon-btn" data-action="'+action+'" aria-label="'+esc(label)+'" title="'+esc(label)+'" '+(disabled?"disabled":"")+'>'+icon(glyph)+'</button>';
const titles={search:"파일 검색",review:"파일 정리"};
let data=null,groups=new Map(),files=new Map(),view="search",scope=null,query="",groupQuery="",tierFilter="all";
let selected=new Set(),busy=false,activeTask=null,taskTimer=null,taskSeq=0,toastTimer,dialogAction=null;
let currentRules=null,rulesDirty=false,rulesConfirmClear=false;
let options={recursive:false,deep:true,covers:false,roots:[],folderMode:"reuse",minConfidence:0.7,dedupe:true,dedupeMethod:"trash",universal:false};
// Photos, file-content names, name patterns and HWP text always run. Only these two stay optional (off by default).
const AI_OPTIONS=[["semantic","뜻이 같은 파일명 연결 (PC 안 AI 팩)"],
  ["ocr","스크린샷·캡처 이미지 속 글자 읽기 (OCR)"]];
let aiPackBusy=false;
function aiRow(k,t){
  const ready=sourceDraft[k+"Ready"],note=sourceDraft[k+"Note"]||"";
  const pack=k==="semantic"&&!ready&&sourceDraft.semanticPackSize;
  const tag=ready?"label":"div";  // a <label> would forward clicks on its text to the pack button
  return '<'+tag+' class="setting'+(ready?"":" disabled")+'" id="row-'+k+'"><span><strong>'+esc(t)+'</strong><small id="note-'+k+'">'+esc(note)+'</small>'+
    (pack?'<span class="pack-action">'+btn("installAiPack","AI 팩 받기 ("+sourceDraft.semanticPackSize+")","download-simple")+'</span>':"")+
    '</span><input type="checkbox" class="toggle" id="opt-'+k+'" '+(sourceDraft[k]&&ready?"checked":"")+(ready?"":" disabled")+'></'+tag+'>';
}
async function installAiPack(){
  if(aiPackBusy||!sourceDraft)return;
  aiPackBusy=true;
  const button=$('[data-action="installAiPack"]');if(button)button.disabled=true;
  $("#note-semantic").textContent="AI 팩 받는 중…";
  try{
    const fresh=await call("installAiPack");
    Object.assign(sourceDraft,{semantic:true,semanticReady:fresh.semanticReady,semanticNote:fresh.semanticNote,semanticPackSize:fresh.semanticPackSize});
    $("#row-semantic").outerHTML=aiRow("semantic",AI_OPTIONS[0][1]);
    toast(fresh.semanticReady?"AI 팩을 설치했습니다.":"AI 팩을 설치했지만 아직 쓸 수 없습니다.");
  }catch(e){
    $("#note-semantic").textContent=e.message;if(button)button.disabled=false;
  }finally{aiPackBusy=false;}
}
let sourceDraft=null,searchVersion=0,liveVersion=0,searchTimer,retryOnReturn=false;
let activeId=null,detailInfo=null,detailVersion=0,detailOpen=false,detailTab="evidence",relatedRows=null,relatedBusy=false,relatedError="";
const compactDetails=window.matchMedia("(max-width:1199px)");
const expanded = new Set();
let reviewIcons={},folderEditor=null,pickedKey="",renameTimer,doubleClickMs=500;
let shownSearchRows=[],searchBackend="",searchTotal=0,searchNote="",searchBanner="";
let inspectedSearch=null,renameCandidate="";
const modifiedDate=new Intl.DateTimeFormat("ko-KR",{dateStyle:"medium",timeStyle:"short"});
let folderBranches = new Map(), originalLayout = new Map(), layout = new Map(), layoutKey = "", layoutReady = false;
function bytes(n){if(n<1024)return n+" B";if(n<1048576)return Math.round(n/1024)+" KB";return (n/1048576).toFixed(1)+" MB";}
function fileBadge(ext){
  const kind=ext==="pdf"?"pdf":/^(pptx?|zip|7z|rar)$/.test(ext)?"slides":/^(xlsx?|csv|tsv)$/.test(ext)?"sheet":/^(docx?|hwp[x]?|md|txt)$/.test(ext)?"word":"";
  return '<span class="doctype '+kind+'" aria-hidden="true">'+esc((ext||"FILE").toUpperCase().slice(0,4))+'</span>';
}

function toast(text){clearTimeout(toastTimer);$("#toast").textContent=text;$("#toast").hidden=false;toastTimer=setTimeout(()=>$("#toast").hidden=true,3200);}
function formatRemaining(seconds){
  const s=Math.max(1,Math.round(seconds));
  const m=Math.floor(s/60),rem=s%60;
  return "예상 약 "+(m?m+"분 ":"")+rem+"초 남음";
}
function renderTaskTime(){
  if(!activeTask)return;
  const el=$("#scan-elapsed");
  if(activeTask.mode==="scan"){
    const seconds=Math.floor((performance.now()-activeTask.started)/1000);
    const minutes=Math.floor(seconds/60);
    el.textContent=(minutes?minutes+"분 ":"")+(seconds%60)+"초 경과";
    return;
  }
  if(activeTask.percent>=100||activeTask.etaSeconds===0){
    el.textContent="마무리 중…";
  }else if(Number.isFinite(activeTask.etaSeconds)){
    const elapsed=(performance.now()-activeTask.etaUpdatedAt)/1000;
    const live=Math.max(1,Math.round(activeTask.etaSeconds-elapsed));
    el.textContent=formatRemaining(live);
  }else{
    el.textContent="남은 시간 계산 중…";
  }
}
function status(message, scanning=false){
  const label=typeof message==="string"?message:(message?.label||"");
  $("#status").hidden=!label;
  if($("#status-label").textContent!==label)$("#status-label").textContent=label;
  $(".scan-meter").hidden=!scanning;
  $("#scan-elapsed").hidden=!scanning;
  $('#status [data-action="cancel"]').hidden=!scanning;
  if(!scanning)return;
  const bar=$("#scan-progress"),value=$("#scan-value");
  if(Number.isInteger(message?.percent)){
    bar.value=message.percent;
    value.textContent=message.percent+"%";
  }else{
    bar.removeAttribute("value");
    value.textContent=Number.isInteger(message?.files)?message.files.toLocaleString("ko-KR")+"개":"";
  }
}
function beginTask(mode, initialLabel, phase=mode==="scan"?"scan":"check"){
  clearInterval(taskTimer);
  const taskId="t"+(++taskSeq)+"-"+Date.now().toString(36);
  activeTask={taskId,mode,phase,cancelable:true,cancelling:false,started:performance.now(),etaSeconds:null,etaUpdatedAt:performance.now(),percent:null};
  $("#status").classList.remove("status-rollback");
  status(initialLabel,true);
  const cancelBtn=$('#status [data-action="cancel"]');
  cancelBtn.disabled=false;
  cancelBtn.textContent=mode==="scan"?"분석 취소":"작업 취소하기";
  renderTaskTime();
  taskTimer=setInterval(renderTaskTime,1000);
  return activeTask;
}
function updateTaskProgress(event){
  if(!activeTask||!event)return;
  const prevPhase=activeTask.phase;
  if(event.phase)activeTask.phase=event.phase;
  if(typeof event.cancelable==="boolean")activeTask.cancelable=event.cancelable;
  const isRollback=activeTask.phase==="rollback";
  $("#status").classList.toggle("status-rollback",isRollback);
  if(!activeTask.cancelling||isRollback){
    let text=event.label||"";
    if(Number.isInteger(event.filesTotal)&&event.filesTotal>0&&Number.isInteger(event.filesDone)){
      text+=" ("+event.filesDone.toLocaleString("ko-KR")+" / "+event.filesTotal.toLocaleString("ko-KR")+")";
    }
    if(text&&$("#status-label").textContent!==text)$("#status-label").textContent=text;
  }
  const bar=$("#scan-progress"),value=$("#scan-value");
  if(Number.isInteger(event.percent)){
    activeTask.percent=event.percent;
    bar.value=event.percent;
    value.textContent=event.percent+"%";
  }else{
    activeTask.percent=null;
    bar.removeAttribute("value");
    value.textContent=Number.isInteger(event.files)?event.files.toLocaleString("ko-KR")+"개":"";
  }
  const cancelBtn=$('#status [data-action="cancel"]');
  if(isRollback){
    cancelBtn.disabled=true;
    cancelBtn.textContent="원위치 복구 중";
  }else if(activeTask.cancelling){
    cancelBtn.disabled=true;
    cancelBtn.textContent="취소 중…";
  }else{
    cancelBtn.disabled=!activeTask.cancelable;
    cancelBtn.textContent=activeTask.mode==="scan"?"분석 취소":"작업 취소하기";
  }
  if(activeTask.mode!=="scan"){
    if(event.phase&&event.phase!==prevPhase&&!Number.isFinite(event.etaSeconds)){
      activeTask.etaSeconds=null;
    }
    if(Number.isFinite(event.etaSeconds)){
      activeTask.etaSeconds=event.etaSeconds;
      activeTask.etaUpdatedAt=performance.now();
    }
    renderTaskTime();
  }
}
function requestCancel(){
  if(activeTask&&activeTask.mode!=="scan"&&activeTask.cancelable&&!activeTask.cancelling){
    activeTask.cancelling=true;
    const cancelBtn=$('#status [data-action="cancel"]');
    cancelBtn.disabled=true;
    cancelBtn.textContent="취소 중…";
    $("#status-label").textContent=activeTask.phase==="check"
      ?"작업 취소 중…"
      :(activeTask.mode==="undo"?"되돌리기 취소 요청됨 · 확인 중…":"작업 취소 요청됨 · 원위치 복구 준비 중…");
  }
  window.desktop.cancel(activeTask?.taskId||"");
}
function endTask(message=""){
  clearInterval(taskTimer);
  taskTimer=null;
  activeTask=null;
  $("#status").classList.remove("status-rollback");
  const cancelBtn=$('#status [data-action="cancel"]');
  if(cancelBtn){cancelBtn.disabled=false;cancelBtn.textContent="분석 취소";}
  status(message,false);
}
function setBusy(value){
  busy=value;
  document.querySelectorAll('[data-action="scan"],[data-action="undo"],[data-action="sources"],[data-action="history"]').forEach(b=>b.disabled=value);
  updateReviewBar();
  document.querySelectorAll("[data-folder-check],[data-check],#all-check").forEach(box=>box.disabled=value);
  document.querySelectorAll('[data-file-edit],[data-action="groupRename"],[data-action="groupMenu"]').forEach(b=>b.disabled=value||(!b.matches('[data-action="groupRename"]')&&!editableIds().length));
}
async function call(action,args={}){
  const r=await window.desktop.call(action,{generation:data?.generation,...args});
  if(!r.ok){const e=new Error(r.error||"작업을 완료하지 못했습니다.");e.code=r.code;throw e;}return r.value;
}
function showDialog(title,description,body,footer="",action=null,wide=false){
  const d=$("#dialog");dialogAction=action;d.classList.toggle("wide",wide);
  $("#dialog-frame").innerHTML='<div class="dhead"><div><h2>'+esc(title)+'</h2>'+(description?'<p class="muted">'+esc(description)+'</p>':"")+'</div>'+ib("close","x","닫기")+'</div><div class="dbody">'+body+'</div><div class="dfoot">'+(footer||btn("close","닫기"))+'</div>';
  d.setAttribute("aria-label",title);if(!d.open)d.showModal();
}
function flushRulesChange(){
  if(!rulesDirty)return;
  rulesDirty=false;
  if(data&&!busy)scan(options,false).then(()=>toast("변경한 분류 규칙을 반영했습니다.")).catch(errorDialog);
}
function close(){searchVersion++;if($("#dialog").open)$("#dialog").close();dialogAction=null;currentRules=null;rulesConfirmClear=false;flushRulesChange();}
function errorDialog(e){showDialog("작업을 확인해 주세요","",'<p class="muted">'+esc(e.message||String(e))+'</p>');}
function setScope(id){
  if(!data)return sourcesDialog();
  const target=id==="all"?null:id;
  const branch=target?(folderBranches.get(target)||target):null;
  if(view==="review"&&branch&&expanded.has(branch)){
    expanded.delete(branch);
    if(scope===target)scope=null;
    render();
    return;
  }
  view="review";scope=target;query="";
  if(branch)expanded.add(branch);
  render();
  if(branch)document.querySelector('[data-tree="'+CSS.escape(branch)+'"]')?.scrollIntoView({block:"nearest"});
}
function fileTier(f){
  const id=folderBranches.get(f.group)||"hold",g=groups.get(id);
  const destination=layout.get(f.id)||originalLayout.get(f.id);
  return !g?"hold":g.kind==="duplicate"?"duplicate":g.kind==="category"?"category":destination?.mode==="existing"?"reuse":"task";
}
function syncSearchBanner(){
  const bar=$("#search-banner");
  if(!bar)return;
  bar.hidden=!searchBanner;
  if(searchBanner)$("#search-banner-text").textContent=searchBanner;
}
function clearReviewState(notice=""){
  data=null;groups=new Map();files=new Map();selected=new Set();expanded.clear();
  folderBranches=new Map();originalLayout=new Map();layout=new Map();layoutKey="";layoutReady=false;
  scope=null;query="";groupQuery="";tierFilter="all";reviewIcons={};
  activeId=null;detailInfo=null;detailVersion++;detailOpen=false;relatedRows=null;relatedBusy=false;relatedError="";
  searchBanner=notice;
  view="search";
  render();
}
function visibleFiles(){
  const q=query.trim().toLocaleLowerCase();
  return (data?.files||[]).filter(f=>(!q||f.name.toLocaleLowerCase().includes(q))&&(tierFilter==="all"||fileTier(f)===tierFilter));
}
async function scan(newOptions=options,openReview=true){
  if(busy)return;
  setBusy(true);beginTask("scan","선택한 폴더 분석 중");
  let errorMessage="";
  try {
    data=await call("scan",{...options,...newOptions});options={...options,...data.options,roots:data.roots||data.options?.roots||options.roots};
    groups=new Map(data.groups.map(g=>[g.id,g]));files=new Map(data.files.map(f=>[f.id,f]));
    if(scope && scope!=="hold"&&!groups.has(scope))scope=null;
    if(openReview&&view==="search")view="review";
    originalLayout=new Map(data.layout.map(row=>[row.id,row]));
    folderBranches=new Map();
    const destinations=new Map();
    for(const row of data.layout){
      const gid=files.get(row.id).group;
      if(row.mode==="trash"||row.mode==="delete"){
        folderBranches.set(gid,gid);
        continue;
      }
      const path=parentPath(row.target).toLowerCase();
      if(!destinations.has(path))destinations.set(path,gid);
      folderBranches.set(gid,destinations.get(path));
    }
    selected=new Set(data.layout.filter(row=>!row.skip).map(row=>row.id));
    layout=new Map(originalLayout);
    layoutReady=true;
    const initIds=data.files.filter(f=>f.group&&selected.has(f.id)).map(f=>f.id);
    layoutKey=data.generation+"/"+initIds.join(",");
    tierFilter="all";
    searchBanner="";
    reviewIcons={};
    const scanned=data;
    call("reviewIcons").then(icons=>{
      if(data!==scanned)return;
      reviewIcons=icons;
      for(const slot of document.querySelectorAll("[data-review-ext]")){
        if(icons[slot.dataset.reviewExt])slot.outerHTML=reviewIcon(slot.dataset.reviewExt);
      }
    }).catch(()=>{});
    expanded.clear();scope=null;
    activeId=null;detailInfo=null;detailVersion++;detailOpen=false;render();
  } catch(e){errorMessage=e.message;if(!data)$("#content").innerHTML='<div class="panel empty">분석 폴더를 확인하거나 다른 폴더를 추가한 뒤 다시 분석하세요.</div>'; }
  finally{endTask(errorMessage);setBusy(false);renderSources();}
}
const confidencePresets=[
  ["0.9","엄격하게","shield-check","소속이 뚜렷한 파일을 추천합니다."],
  ["0.7","균형","scales","여러 단서가 같은 작업을 가리키면 추천합니다."],
  ["0.5","폭넓게","intersect","일부 단서가 겹치는 후보까지 검토합니다."]
];
function nearestPreset(value){
  return confidencePresets.reduce((best,p)=>Math.abs(value-p[0])<Math.abs(value-best[0])-1e-9?p:best,confidencePresets[1]);
}
function segments(name,title,choices,current){
  return '<fieldset class="setup-section choices" id="'+name+'"><legend>'+title+'</legend><div class="segments">'+
    choices.map(([v,label,glyph])=>'<label><input type="radio" name="'+name+'" value="'+v+'" '+(v===current?"checked":"")+'><span>'+
      icon(glyph)+label+'</span></label>').join("")+'</div></fieldset>';
}
function settingsDialog(){
  showDialog("설정","",
    segments("ui-size","화면 및 글자 크기",[["small","작게","text-aa"],["medium","보통","text-aa"],["large","크게","text-aa"]],appearance.size)+
    segments("theme","테마",[["system","시스템","desktop"],["light","라이트","sun"],["dark","다크","moon"]],appearance.theme)+
    '<div class="tools">'+btn("sources","분석 설정","sliders-horizontal")+btn("rules","저장된 분류 규칙","list-checks")+'</div>');
  const change=()=>appearance.set($('[name="theme"]:checked').value,$('[name="ui-size"]:checked').value);
  $("#theme").onchange=change;$("#ui-size").onchange=change;
}
function renderRulesDialog(rules){
  currentRules=rules;
  const sections=[];
  const makeSection=(title,count,rowsHtml)=>'<section class="rules-section"><div class="rules-section-head"><h3>'+esc(title)+'</h3><span class="rules-count">'+count+'건</span></div><ul class="rules-list">'+rowsHtml+'</ul></section>';
  if(rules.placements.length){
    sections.push(makeSection("직접 지정한 파일 소속",rules.placements.length,rules.placements.map((r,i)=>{
      const badge=r.gid===null?'<span class="rule-pill muted">미분류 고정</span>':'<span class="rule-pill">'+esc(r.groupTitle)+'</span>';
      const meta=[!r.active&&data?"다른 폴더 또는 삭제됨":"",r.path].filter(Boolean).join(" · ");
      return '<li class="rule-row"><div class="rule-body"><strong title="'+esc(r.path||r.name)+'">'+esc(r.name)+'</strong>'+badge+(meta?'<small title="'+esc(r.path)+'">'+esc(meta)+'</small>':"")+'</div><button class="btn" data-rule-kind="placement" data-rule-index="'+i+'">해제</button></li>';
    }).join("")));
  }
  if(rules.relations.length){
    sections.push(makeSection("파일 간 관계 규칙",rules.relations.length,rules.relations.map((r,i)=>{
      const badge=r.kind==="must"?'<span class="rule-pill">같은 그룹</span>':'<span class="rule-pill warning">다른 그룹</span>';
      const pairLabel=r.nameA+" ↔ "+r.nameB;
      const meta=!r.active&&data?"현재 목록에 없는 파일 포함":"";
      return '<li class="rule-row"><div class="rule-body"><strong title="'+esc(pairLabel)+'">'+esc(pairLabel)+'</strong>'+badge+(meta?'<small>'+esc(meta)+'</small>':"")+'</div><button class="btn" data-rule-kind="relation" data-rule-index="'+i+'">해제</button></li>';
    }).join("")));
  }
  if(rules.groupNames.length||rules.courseTitles.length){
    const nameRows=[
      ...rules.groupNames.map((g,i)=>{
        const meta=[g.memberCount?"소속 지정 "+g.memberCount+"건 함께 해제":"",!g.active&&data?"현재 목록에 없음":""].filter(Boolean).join(" · ");
        return '<li class="rule-row"><div class="rule-body"><strong title="'+esc(g.title)+'">'+esc(g.title)+'</strong><span class="rule-pill">묶음 이름</span>'+(meta?'<small>'+esc(meta)+'</small>':"")+'</div><button class="btn" data-rule-kind="group" data-rule-index="'+i+'">해제</button></li>';
      }),
      ...rules.courseTitles.map((c,i)=>'<li class="rule-row"><div class="rule-body"><strong title="'+esc(c.title)+'">'+esc(c.title)+'</strong><span class="rule-pill">과목명</span><small title="'+esc(c.scope)+'">'+esc(c.scope)+'</small></div><button class="btn" data-rule-kind="courseTitle" data-rule-index="'+i+'">해제</button></li>')
    ];
    sections.push(makeSection("지정한 묶음 이름",nameRows.length,nameRows.join("")));
  }
  const description=rules.total
    ?"저장된 분류 규칙 "+rules.total+"건"+(data?" · 창을 닫으면 현재 분석 목록에 반영됩니다.":"")
    :"저장된 수동 분류 규칙이 없습니다.";
  const body=sections.length?sections.join(""):'<p class="empty">저장된 분류 규칙이 없습니다. 파일 정리 화면에서 지정한 묶음·관계·폴더 이름이 여기에 표시됩니다.</p>';
  const footer=!rules.total
    ?btn("close","닫기")
    :rulesConfirmClear
      ?'<span class="rules-confirm-note">저장된 모든 규칙을 삭제합니다.</span>'+btn("clearRulesCancel","취소")+btn("clearRulesConfirm","모두 삭제","trash",true)
      :btn("clearRulesAsk","전체 초기화","trash")+btn("close","닫기","",true);
  showDialog("저장된 분류 규칙",description,body,footer,null,true);
}
async function rulesDialog(){
  const version=++searchVersion;
  rulesConfirmClear=false;
  showDialog("저장된 분류 규칙","","<p class='muted' role='status'>저장된 규칙을 불러오는 중…</p>",btn("close","닫기"),null,true);
  const rules=await call("listRules");
  if(version!==searchVersion)return;
  renderRulesDialog(rules);
}
async function deleteRuleItem(kind,index,button){
  if(!currentRules)return;
  const payload={kind};
  if(kind==="placement"){const item=currentRules.placements[index];if(!item)return;payload.uid=item.uid;}
  else if(kind==="relation"){const item=currentRules.relations[index];if(!item)return;payload.a=item.a;payload.b=item.b;}
  else if(kind==="group"){const item=currentRules.groupNames[index];if(!item)return;payload.gid=item.gid;}
  else if(kind==="courseTitle"){const item=currentRules.courseTitles[index];if(!item)return;payload.scope=item.scope;}
  else return;
  if(button)button.disabled=true;
  const result=await call("deleteRule",payload);
  if(result.deleted){rulesDirty=true;toast("분류 규칙을 해제했습니다.");}
  rulesConfirmClear=false;
  renderRulesDialog(result.rules);
}
async function clearAllRules(){
  const result=await call("clearRules");
  if(result.cleared){rulesDirty=true;toast("분류 규칙 "+result.cleared+"건을 초기화했습니다.");}
  rulesConfirmClear=false;
  renderRulesDialog(result.rules);
}
function renderSources(){
  const roots=data?.roots||[];
  $("#root-path summary").textContent=roots.length?"선택한 경로 · "+roots[0]+(roots.length>1?" 외 "+(roots.length-1)+"개":""):"";
  $("#root-path ul").innerHTML=roots.map(p=>"<li>"+esc(p)+"</li>").join("");
  if(!sourceDraft||!$("#source-roots"))return;
  $("#source-roots").innerHTML=sourceDraft.roots.map((p,i)=>'<div class="source-root"><span>'+icon("folder-open")+esc(p)+'</span><button class="btn" data-remove-root="'+i+'" aria-label="'+esc(p)+' 제외">제외</button></div>').join("")||'<p class="muted">정리할 폴더를 추가하세요.</p>';
  $("#new-folder-parent").textContent=sourceDraft.roots.length?"새 묶음의 기본 상위 폴더 · "+sourceDraft.roots[0]:"";
  $('[data-action="submitDialog"]').disabled=!sourceDraft.roots.length;
}
async function sourcesDialog(){
  const saved=await call("options");
  sourceDraft={...saved,roots:[...saved.roots]};
  const dedupeCurrent=sourceDraft.dedupe===false?"off":(sourceDraft.dedupeMethod==="delete"?"delete":"trash");
  const isExt=sourceDraft.groupBy==="extension";
  showDialog("파일 정리하기","선택한 폴더 바로 아래의 파일을 관련 작업별로 정리합니다.",
    '<div class="setup-section"><div class="setup-head"><h3>정리할 위치</h3>'+btn("addSource","폴더 추가","folder-simple-plus")+'</div><div id="source-roots"></div><p class="muted source-note" id="new-folder-parent"></p></div>'+
    segments("min-confidence","추천 범위",confidencePresets,nearestPreset(sourceDraft.minConfidence)[0])+
    '<p class="muted choice-note" id="min-description"></p>'+
    segments("folder-mode","정리할 폴더",[["reuse","기존 폴더 활용","folder-open"],["new","새 폴더로만 정리","folder-simple-plus"]],sourceDraft.folderMode)+
    '<p class="muted choice-note" id="folder-help"></p>'+
    segments("dedupe-mode","중복 파일 정리",[["off","안 함","minus-circle"],["trash","휴지통 이동","trash"],["delete","영구 삭제","warning"]],dedupeCurrent)+
    '<p class="muted choice-note" id="dedupe-help"></p>'+
    '<details class="setup-section" id="extra-options"'+(isExt?" open":"")+'><summary>추가 옵션</summary>'+
      '<div class="extra-card" id="extra-card">'+
        '<label class="setting"><span><strong>확장자별로만 정리</strong><small id="extension-help"></small></span><input type="checkbox" class="toggle" id="opt-extension" '+(isExt?"checked":"")+'></label>'+
        '<label class="setting" id="wrap-universal"><span><strong>남은 파일을 종류별로 정리</strong><small>작업 묶음에 들어가지 않은 파일을 문서·이미지·압축 등으로 분류합니다.</small></span><input type="checkbox" class="toggle" id="opt-universal" '+(sourceDraft.universal===true?"checked":"")+'></label>'+
        '<label class="setting" id="wrap-deep"><span><strong>애매한 파일의 본문 일부 확인</strong><small>파일명만으로 애매한 문서의 첫 페이지와 제목 일부를 참고합니다.</small></span><input type="checkbox" class="toggle" id="opt-deep" '+(sourceDraft.deep!==false?"checked":"")+'></label>'+
        '<div id="wrap-ai">'+AI_OPTIONS.map(([k,t])=>aiRow(k,t)).join("")+'</div>'+
      '</div>'+
    '</details>',
    btn("close","취소")+btn("submitDialog","분석 시작","arrow-right",true),()=>{
      const dedupeChoice=$('[name="dedupe-mode"]:checked').value;
      const byExtension=$("#opt-extension").checked;
      const draft={...sourceDraft,groupBy:byExtension?"extension":"related",folderMode:$('[name="folder-mode"]:checked').value,
        minConfidence:Number($('[name="min-confidence"]:checked').value),deep:byExtension?false:$("#opt-deep").checked,covers:false,
        universal:byExtension?false:$("#opt-universal").checked,dedupe:dedupeChoice!=="off",dedupeMethod:dedupeChoice==="delete"?"delete":"trash"};
      for(const [k] of AI_OPTIONS){const box=$("#opt-"+k);draft[k]=box.disabled?sourceDraft[k]:box.checked;}
      close();return scan(draft);
    });
  function describe(){
    const byExtension=$("#opt-extension").checked;
    $("#min-confidence").hidden=byExtension;
    $("#min-description").hidden=byExtension;
    $("#wrap-universal").hidden=byExtension;
    $("#wrap-deep").hidden=byExtension;
    $("#wrap-ai").hidden=byExtension;
    $("#extra-card").classList.toggle("ext-only",byExtension);
    $("#min-description").textContent=nearestPreset(Number($('[name="min-confidence"]:checked').value))[3];
    $("#extension-help").textContent=byExtension
      ?"다른 분석 없이 PDF, HWP, ZIP처럼 같은 확장자의 파일만 한 폴더에 모읍니다."
      :"켜면 작업별 분석을 끄고 확장자별로만 분류합니다.";
    $("#folder-help").textContent=$('[name="folder-mode"]:checked').value==="reuse"
      ?"이름이나 안에 있는 파일이 잘 맞으면 기존 폴더에 추가합니다.":"선택한 파일끼리 새 폴더를 만듭니다.";
    const dm=$('[name="dedupe-mode"]:checked').value;
    $("#dedupe-help").textContent=dm==="off"?"내용이 같은 사본을 원래 위치에 그대로 둡니다.":dm==="delete"
      ?"SHA-256이 같은 사본을 대표 1개만 남기고 영구 삭제합니다. 되돌릴 수 없습니다.":"SHA-256이 같은 사본을 대표 1개만 남기고 Windows 휴지통으로 보냅니다.";
  }
  for(const id of ["#opt-extension","#min-confidence","#folder-mode","#dedupe-mode"])$(id).onchange=describe;
  describe();renderSources();
}
async function addSource(){
  const chosen=await call("chooseFolder");
  if(chosen&&sourceDraft&&!sourceDraft.roots.some(p=>p.toLowerCase()===chosen.toLowerCase())){
    sourceDraft.roots.push(chosen);renderSources();
  }
}
function parentPath(path){const i=Math.max(path.lastIndexOf("\\"),path.lastIndexOf("/"));return i===2&&path[1]===":"?path.slice(0,3):i===0?"/":path.slice(0,i);}
async function showFileIcons(version){
  const icons=await call("searchIcons");
  if(version!==liveVersion)return;
  for(const slot of document.querySelectorAll("[data-file-icon]")){
    const src=icons[slot.dataset.fileIcon];
    if(!src)continue;
    const img=new Image();img.alt="";img.className="shell-icon";img.src=src;
    slot.replaceWith(img);
  }
}
function inspectSearch(row){
  if(row && inspectedSearch?.id===row.id && inspectedSearch.path===row.path)return;
  inspectedSearch=row && {id:row.id,path:row.path};
  $("#search-selection").hidden=!row;
  if(!row)return;
  const selection=inspectedSearch;
  $("#selected-path").textContent="경로  "+row.path;
  $("#selected-modified").textContent="수정한 날짜 확인 중…";
  call("searchModified",{id:row.id}).catch(()=>null).then(value=>{
    if(inspectedSearch===selection)$("#selected-modified").textContent="수정한 날짜  "+(Number.isFinite(value)?modifiedDate.format(value):"확인할 수 없음");
  });
}
function paintSearchRows(updateRows=true){
  const shown=shownSearchRows.length.toLocaleString("ko-KR");
  const count=searchTotal!==shownSearchRows.length?"색인 "+searchTotal.toLocaleString("ko-KR")+"건 · "+shown+"개 표시":"전체 "+shown+"개";
  $("#search-meta").textContent=searchNote?searchBackend+"에서 "+shown+"개 표시 · "+searchNote:searchBackend+" · "+count;
  $("#search-empty").hidden=shownSearchRows.length>0;
  $("#search-empty").textContent=searchNote?"먼저 확인한 폴더에 일치하는 이름이 없습니다. 전체 검색 결과는 준비되는 대로 표시합니다.":"일치하는 파일이나 폴더가 없습니다.";
  if(!updateRows)return;
  const focusId=document.activeElement?.closest("[data-open-result]")?.dataset.openResult;
  $("#search-rows").innerHTML=shownSearchRows.map(r=>{
    const glyph=r.isFolder?'<i class="result-folder" aria-hidden="true"></i>':
      '<i class="ph ph-file shell-icon" data-file-icon="'+esc(r.id)+'" aria-hidden="true"></i>';
    return '<tr data-search-id="'+esc(r.id)+'"><td><button class="search-name" data-entry="search" data-id="'+esc(r.id)+'" data-open-result="'+esc(r.id)+'" aria-label="'+esc(r.name)+(r.isFolder?' 폴더 열기':' 파일 열기')+'">'+
      glyph+'<span class="entry-text" title="'+esc(r.name)+'">'+esc(r.name)+'</span></button></td><td><div class="search-path"><span title="'+esc(r.path)+'">'+esc(r.path)+'</span>'+
      '<button class="icon-btn" data-copy-path="'+esc(r.path)+'" title="경로 복사" aria-label="'+esc(r.name)+' 경로 복사">'+icon("copy")+'</button></div></td></tr>';
  }).join("");
  markSelection();
  inspectSearch(shownSearchRows.find(r=>r.id===inspectedSearch?.id));
  if(focusId)document.querySelector('[data-open-result="'+CSS.escape(focusId)+'"]')?.focus({preventScroll:true});
}
function liveSearch(){
  inspectSearch(null);renameCandidate="";
  if(pickedKey.startsWith("search/"))pickedKey="";
  shownSearchRows=[];searchBackend="";searchNote="";clearTimeout(renameTimer);
  clearTimeout(searchTimer);
  retryOnReturn=false;
  const version=++liveVersion,query=$("#external-query").value.trim();
  window.desktop.cancelSearch();
  const empty=$("#search-empty"),meta=$("#search-meta");
  $("#search-rows").replaceChildren();empty.hidden=false;
  meta.textContent="파일·폴더 이름 검색";
  empty.textContent=query?"검색 중…":"이름을 입력하면 파일과 폴더가 여기에 표시됩니다.";
  if(!query)return;
  let retryDelay=250;
  function retry(){
    searchTimer=setTimeout(run,retryDelay);
    retryDelay=Math.min(retryDelay*2,2000);
  }
  async function run(){
    if(version!==liveVersion)return;
    if(view!=="search"){retryOnReturn=true;return;}
    if(folderEditor){retry();return;}
    try{
      const result=await call("search",{query});
      if(version!==liveVersion)return;
      if(folderEditor){retry();return;}
      const changed=result.results.length!==shownSearchRows.length || result.results.some((row,i)=>{
        const old=shownSearchRows[i];
        return row.id!==old.id||row.path!==old.path||row.isFolder!==old.isFolder;
      });
      searchBackend=result.backend;
      searchNote=result.partial?result.note:"";
      searchTotal=result.total;
      shownSearchRows=result.results;
      paintSearchRows(changed);
      if(changed&&result.results.some(r=>!r.isFolder))showFileIcons(version).catch(()=>{});
      if(result.partial)retry();
    }catch(e){
      if(version!==liveVersion)return;
      empty.textContent=e.message;
      if(e.code==="everythingUnavailable"){
        meta.textContent="검색 준비 중 · 자동 재시도";
        retry();
      }
    }
  }
  searchTimer=setTimeout(run,60);
}
function nav(){
  $("#rail-count").textContent=data?.groups.length??0;
  const q=groupQuery.trim().toLocaleLowerCase(),shown=(data?.groups||[]).filter(g=>!q||g.title.toLocaleLowerCase().includes(q));
  $("#group-nav").innerHTML='<button class="rail-group '+(!scope&&view==="review"?"current":"")+'" data-scope="all">'+icon("stack")+'<span>전체 파일</span><small>'+(data?.files.length??0)+'</small></button>'+
    '<button class="rail-group '+(scope==="hold"&&view==="review"?"current":"")+'" data-scope="hold">'+icon("tray")+'<span>미분류</span><small>'+(data?.files.filter(f=>!f.group).length??0)+'</small></button><div class="group-divider"></div>'+
    shown.map(g=>'<button title="'+esc(g.title)+'" class="rail-group '+(scope===g.id&&view==="review"?"current":"")+'" aria-current="'+(scope===g.id&&view==="review"?"true":"false")+'" data-scope="'+esc(g.id)+'" data-palette="'+(data.groups.indexOf(g)%6)+'"><span class="dot"></span><span>'+esc(g.title)+'</span><small>'+g.count+'</small></button>').join("")+
    (q&&!shown.length?'<p class="rail-empty">일치하는 묶음이 없습니다.</p>':"");
  document.querySelectorAll("[data-view]").forEach(b=>b.classList.toggle("active",b.dataset.view===view));
}
function render(){
  nav();$("#crumb").textContent=titles[view];
  $("#headline").textContent=titles[view];renderSources();updateReviewBar();
  document.body.classList.toggle("extension-review",options.groupBy==="extension");
  const searching=view==="search";
  $("#search-home").hidden=!searching;$("#content").hidden=searching;
  $(".review-bar").hidden=view!=="review";$("#root-path").hidden=searching||!data;
  $('[data-action="scan"]').hidden=searching||!data;
  $("#setup-label").textContent=searching?"파일 정리하기":"정리할 폴더 변경";
  document.querySelectorAll('.rail-section,.group-search,#group-nav').forEach(el=>el.hidden=searching);
  if(searching){syncSearchBanner();if(!$("#dialog")?.open)$("#external-query").focus();if(retryOnReturn)liveSearch();return;}
  if(!data)return;
  if(view==="review")review();
}
function editableIds(){
  const ids=visibleFiles().filter(f=>selected.has(f.id)).map(f=>f.id);
  return ids.length?ids:activeId!==null?[activeId]:[];
}
function moveCandidates(){
  return visibleFiles().filter(f=>f.group&&selected.has(f.id));
}
function updateReviewBar(){
  const candidates=moveCandidates();
  const ready=layoutReady;
  const current=layout;
  const eligible=candidates.filter(f=>current.has(f.id)&&!current.get(f.id).skip);
  const trashCount=eligible.filter(f=>current.get(f.id).mode==="trash").length;
  const deleteCount=eligible.filter(f=>current.get(f.id).mode==="delete").length;
  const moveCount=eligible.length-trashCount-deleteCount;
  $("#move-selected").disabled=busy||!ready||!candidates.length;
  const folders=new Set(candidates.map(f=>folderBranches.get(f.group)));
  $("#review-count").textContent="폴더 "+folders.size+"개 · 파일 "+candidates.length+"개 선택";
  const blocked=candidates.length-eligible.length;
  if(!ready){
    $("#review-hint").textContent="이동 경로 확인 중…";
  }else if(!eligible.length){
    $("#review-hint").textContent=blocked?eligible.length+"개 이동 가능 · "+blocked+"개 보류":"이동할 폴더나 파일을 선택하세요.";
  }else{
    const parts=[];
    if(moveCount)parts.push("이동 "+moveCount+"개");
    if(trashCount)parts.push("휴지통 이동 "+trashCount+"개");
    if(deleteCount)parts.push("영구 삭제 "+deleteCount+"개");
    if(blocked)parts.push(blocked+"개 보류");
    $("#review-hint").textContent=(trashCount||deleteCount)?parts.join(" · "):blocked?eligible.length+"개 이동 가능 · "+blocked+"개 보류":"선택한 파일을 이동할 수 있습니다.";
  }
}
function review(){
  const tierButtons=[["all","전체"],["duplicate","중복"],["reuse","기존 폴더"],["task","작업"],["category","종류"],["hold","미분류"]];
  $("#content").innerHTML='<div class="review-workspace"><section class="file-pane" aria-label="정리 트리"><div class="file-pane-head"><label class="search">'+icon("magnifying-glass")+'<input id="search" type="search" placeholder="파일명 필터" aria-label="현재 목록에서 파일명 필터"><kbd>Ctrl K</kbd></label></div>'+
    '<div class="tier-filters" role="group" aria-label="정리 계층 필터">'+tierButtons.map(([k,l])=>'<button class="tier-chip'+(tierFilter===k?" active":"")+'" data-tier-filter="'+k+'" aria-pressed="'+(tierFilter===k)+'">'+l+'</button>').join("")+'</div>'+
    '<div class="selection-bar"><label><input id="all-check" type="checkbox"> 표시 파일 전체 선택</label><div class="selection-actions"><button class="btn" data-file-edit="assign">다른 묶음</button><button class="btn" data-file-edit="unclassify">미분류로</button><button class="btn" data-file-edit="create">새 묶음</button>'+ib("groupMenu","dots-three","선택 파일 추가 편집")+'</div></div>'+
    '<div class="folder-tree" id="folder-tree"></div></section><button id="detail-scrim" data-action="closeDetail" aria-label="파일 목록으로 돌아가기" hidden></button><aside id="file-inspector" class="file-inspector" aria-label="파일 근거" tabindex="-1"><div class="inspector-heading"><h2>파일 근거</h2>'+btn("closeDetail","닫기","x")+'</div><div id="inspector-body" class="inspector-body"></div></aside></div>';
  $("#search").value=query;
  $("#search").oninput=e=>{query=e.target.value;rows();};
  rows();syncInspector();
  if(detailOpen&&activeId!==null)detail(activeId).catch(errorDialog);
}
function reviewIcon(ext){
  const src=Object.hasOwn(reviewIcons,ext)&&reviewIcons[ext];
  if(src)return '<img class="shell-icon" alt="" src="'+esc(src)+'">';
  return '<i class="ph ph-file shell-icon" data-review-ext="'+esc(ext)+'" aria-hidden="true"></i>';
}
function fileBranch(f){
  const move=layout.get(f.id)||originalLayout.get(f.id);
  const isDup=move&&(move.mode==="trash"||move.mode==="delete");
  const reason=!move?f.note:!selected.has(f.id)?"선택 제외":move.skip;
  const destination=move?move.target:"원래 위치 유지";
  const repName=destination.split(/[\\/]/).pop()||destination;
  const targetText=reason||(isDup?"대표: "+repName:parentPath(destination));
  return '<div class="branch-file"><input type="checkbox" data-check="'+f.id+'" aria-label="'+esc(f.name)+' 선택" '+(selected.has(f.id)?"checked":"")+'>'+
    '<button class="search-name" data-entry="file" data-id="'+f.id+'" aria-label="'+esc(f.name)+' 파일 열기">'+reviewIcon(f.ext)+'<span class="entry-text" title="'+esc(f.name)+'">'+esc(f.name)+'</span></button>'+
    '<span class="review-path" title="'+esc(f.path)+'">'+esc(parentPath(f.path))+'</span>'+
    '<span class="review-path'+(reason?' hold-reason':'')+'" title="'+esc([isDup?"대표 파일: "+destination:destination,reason].filter(Boolean).join("\n"))+'">'+
    esc(targetText)+'</span><button class="entry-info" data-file="'+f.id+'" title="경로와 추천 근거" aria-label="'+esc(f.name)+' 정보">'+icon("info")+'</button></div>';
}
function branchReason(contributing){
  const clues=[
    ["보관 파일명","폴더 안의 파일과 이름이 비슷함"],
    ["폴더명","파일명과 폴더명이 비슷함"],
    ["다운로드 출처","같은 페이지에서 다운로드"]
  ];
  for(const [key,text] of clues){
    if(contributing.every(group=>group.folderEvidence.includes(key)))return text;
  }
  if(contributing.every(group=>group.folderEvidence.length)){
    const labels=clues.map(([key])=>key).filter(key=>contributing.some(group=>group.folderEvidence.includes(key)));
    if(labels.length)return "파일에 따라 "+labels.join(" 또는 ")+" 일치";
  }
  const reasons=new Set(contributing.map(group=>group.reason||group.note));
  return reasons.size===1?contributing[0].reason||contributing[0].note:"파일별 추천 근거는 각 행의 정보 버튼에서 확인";
}
function paintTree(){
  if(!$("#folder-tree")||folderEditor)return;
  const focusedFolder=document.activeElement?.matches(".folder-tree summary")?document.activeElement.parentElement.dataset.tree:null;
  const focused=document.activeElement?.dataset;
  const visible=visibleFiles(), branches=new Map();
  for(const f of visible){
    const id=folderBranches.get(f.group)||"hold";
    if(!branches.has(id))branches.set(id,[]);
    branches.get(id).push(f);
  }
  const tree=$("#folder-tree");
  const position=tree.scrollTop;
  tree.replaceChildren();
  for(const id of new Set([...groups.keys()].map(gid=>folderBranches.get(gid)).concat("hold"))){
    const members=branches.get(id);
    if(!members)continue;
    const g=groups.get(id), node=document.createElement("details");
    const isDup=g?.kind==="duplicate";
    const isCat=g?.kind==="category";
    const plannedMember=members.find(f=>layout.has(f.id));
    const destination=plannedMember?layout.get(plannedMember.id):originalLayout.get(members[0].id);
    const branchTier=!g?"hold":isDup?"duplicate":isCat?"category":destination?.mode==="existing"?"reuse":"task";
    if(tierFilter!=="all"&&branchTier!==tierFilter)continue;
    node.dataset.tree=id;node.open=expanded.has(id);
    const folderPath=isDup?"":destination?parentPath(destination.target):"";
    const count=members.filter(f=>layout.has(f.id)&&selected.has(f.id)&&!layout.get(f.id).skip).length;
    const folderTitle=isDup?g.title:destination?folderPath.split(/[\\/]/).pop()||folderPath:"미분류";
    const baseKind=!g?"원래 위치 유지":destination?.mode==="existing"?"기존 폴더":"새 폴더";
    const kind=isDup?'<span class="tier-badge tier-duplicate">중복</span>':isCat?'<span class="tier-badge tier-category">종류</span> '+baseKind:baseKind;
    const kindOfEntry=destination?.mode==="existing"?"folder":"proposal";
    const nameControl=isDup?'<strong>'+esc(folderTitle)+'</strong>':g?'<button class="entry-title" data-entry="'+kindOfEntry+'" data-id="'+esc(id)+'"><strong class="entry-text">'+esc(folderTitle)+'</strong></button>':'<strong>미분류</strong>';
    const checkbox=g?'<input type="checkbox" data-folder-check="'+esc(id)+'" aria-label="'+esc(folderTitle)+' 폴더 선택">':"";
    const dupAction=destination?.mode==="delete"?"영구 삭제":"휴지통으로 이동";
    const location=isDup?'<span class="folder-location">'+esc(dupAction)+'</span>':g?'<span class="folder-location">'+esc(folderPath)+'</span>':"";
    const leadIcon=isDup?icon("copy"):g?'<i class="result-folder" aria-hidden="true"></i>':icon("tray");
    const countLabel=isDup?(layoutReady?"정리 "+count+" / "+members.length:"확인 중"):(g?(layoutReady?"이동 "+count+" / "+members.length:"확인 중"):members.length+"개");
    node.innerHTML='<summary><span class="disclosure-hit" aria-hidden="true"></span>'+checkbox+leadIcon+
      nameControl+'<small>'+kind+'</small>'+location+'<b>'+countLabel+'</b></summary><div class="tree-children"></div>';
    if(g){
      node.querySelector("summary").title=isDup?dupAction:folderPath;
      const box=node.querySelector("[data-folder-check]");
      const selectedCount=members.filter(f=>selected.has(f.id)).length;
      box.checked=selectedCount===members.length;
      box.indeterminate=selectedCount>0&&selectedCount<members.length;
      box.disabled=busy;
      box.onchange=()=>{
        for(const f of members){if(box.checked)selected.add(f.id);else selected.delete(f.id);}
        rows();
      };
    }
    const paint=()=>{
      const body=node.lastElementChild;
      if(!node.open||body.childElementCount)return;
      const contributing=g?[...new Set(members.map(f=>groups.get(f.group)))]:[];
      const notes=g?'<div class="branch-note">'+esc(branchReason(contributing))+'</div>':"";
      body.innerHTML=notes+'<div class="branch-head"><span></span><span>이름</span><span>원래 폴더</span><span>이동할 폴더 · 상태</span></div>'+members.map(fileBranch).join("");
    };
    node.ontoggle=()=>{if(!node.isConnected)return;if(node.open)expanded.add(id);else expanded.delete(id);paint();markSelection();};
    paint();tree.append(node);
  }
  if(!visible.length)tree.textContent="표시할 파일이 없습니다.";
  tree.scrollTop=position;
  markSelection();
  const checked=visible.filter(f=>selected.has(f.id)).length;
  $("#all-check").checked=visible.length>0&&checked===visible.length;
  $("#all-check").indeterminate=checked>0&&checked<visible.length;
  document.querySelectorAll('[data-file-edit],[data-action="groupMenu"]').forEach(b=>b.disabled=busy||!editableIds().length);
  if(focused?.check!==undefined)$('[data-check="'+focused.check+'"]')?.focus({preventScroll:true});
  if(focused?.folderCheck)$('[data-folder-check="'+CSS.escape(focused.folderCheck)+'"]')?.focus({preventScroll:true});
  if(focusedFolder)$('[data-tree="'+CSS.escape(focusedFolder)+'"] summary')?.focus({preventScroll:true});
  updateReviewBar();
}
function entryKey(button){
  const {entry,id}=button.dataset;
  return [entry,entry==="search"?"":data?.generation,id].join("/");
}
function markSelection(){
  document.querySelectorAll("[data-entry]").forEach(el=>{
    const chosen=el.dataset.entry==="search"?el.dataset.id===inspectedSearch?.id:entryKey(el)===pickedKey;
    el.classList.toggle("entry-picked",chosen);
    if(el.dataset.entry==="search")el.closest("tr").classList.toggle("active-file",chosen);
    el.setAttribute("aria-pressed",String(chosen));
  });
}
function entryArgs(button){
  return {entry:button.dataset.entry,id:button.dataset.entry==="file"?Number(button.dataset.id):button.dataset.id};
}
async function openEntry(button){
  if(button.dataset.entry==="proposal"){
    const folder=button.closest("details");
    folder.open=!folder.open;return;
  }
  if(button.dataset.entry==="search")return call("openSearchResult",{id:button.dataset.id});
  return call("openReviewEntry",entryArgs(button));
}
function renameSearchPaths(result){
  if(!searchBackend)return;
  const old=result.old.toLowerCase(), prefix=old+"\\";
  const query=$("#external-query").value.trim().toLowerCase();
  const previousCount=shownSearchRows.length;
  shownSearchRows=shownSearchRows.filter(row=>row.path.toLowerCase()!==old||result.name.toLowerCase().includes(query));
  searchTotal-=previousCount-shownSearchRows.length;
  for(const row of shownSearchRows){
    const current=row.path.toLowerCase();
    if(current===old)Object.assign(row,{name:result.name,path:result.path});
    else if(current.startsWith(prefix))row.path=result.path+row.path.slice(result.old.length);
  }
  if(view==="search"){
    paintSearchRows();
    showFileIcons(liveVersion).catch(()=>{});
  }else retryOnReturn=true;
}
async function applyRename(button,title,prepared){
  const {entry,id}=entryArgs(button);
  if(entry==="proposal"){
    const result=await call("edit",{kind:"folderTitle",group:id,title});
    Object.assign(groups.get(id),{title:result.title,note:result.note,reason:result.reason});
    data.layout=result.layout;
  }else{
    const result=await call("renameEntry",{token:prepared.token,title});
    renameSearchPaths(result);
    if(result.refresh&&data){
      const translate=p=>p===result.old?result.path:p.startsWith(result.old+"\\")?result.path+p.slice(result.old.length):p;
      const checked=new Set(data.files.filter(f=>selected.has(f.id)).map(f=>translate(f.path)));
      const openPaths=new Set(data.files.filter(f=>expanded.has(folderBranches.get(f.group)||"hold")).map(f=>translate(f.path)));
      const before=data;
      await scan({...options,roots:result.roots},false);
      if(data===before){
        data=null;groups.clear();files.clear();view="search";render();
        return;
      }
      selected=new Set(data.files.filter(f=>checked.has(f.path)).map(f=>f.id));
      for(const f of data.files){
        if(openPaths.has(f.path))expanded.add(folderBranches.get(f.group)||"hold");
        if(entry==="file"&&f.path===result.path){
          button.dataset.id=String(f.id);
          pickedKey=entryKey(button);
        }
      }
    }
    if(result.layout&&data){
      for(const g of result.groups)Object.assign(groups.get(g.id),g);
      data.layout=result.layout;
    }
  }
  if(data)originalLayout=new Map(data.layout.map(row=>[row.id,row]));
  layoutKey="";layoutReady=false;
}
async function editEntry(button){
  if(busy||folderEditor||!button.isConnected)return;
  clearTimeout(renameTimer);
  const original=button.querySelector(".entry-text").textContent;
  const input=document.createElement("input"),args=entryArgs(button);
  input.className="folder-title-input";input.value=original;input.maxLength=args.entry==="proposal"?100:255;
  input.setAttribute("aria-label","새 이름");
  let saving=false;
  folderEditor=input;
  const prepared=args.entry==="proposal"?Promise.resolve({name:original,isFolder:true}):call("beginRename",args);
  const finish=focus=>{
    if(folderEditor!==input)return;
    folderEditor=null;
    if(input.isConnected)input.replaceWith(button);
    if(data&&view==="review"){nav();rows();}
    if(focus)document.querySelector('[data-entry="'+args.entry+'"][data-id="'+CSS.escape(button.dataset.id)+'"]')?.focus({preventScroll:true});
  };
  button.replaceWith(input);input.focus();input.select();
  prepared.then(result=>{
    if(folderEditor!==input)return;
    const dot=original.lastIndexOf(".");
    if(!result.isFolder&&dot>0&&input.value===original)input.setSelectionRange(0,dot);
  }).catch(error=>{if(folderEditor===input){finish(true);errorDialog(error);}});
  input.addEventListener("click",e=>e.stopPropagation());
  input.addEventListener("blur",()=>{if(!saving)finish(false);});
  input.addEventListener("input",()=>input.setCustomValidity(""));
  input.addEventListener("keydown",async e=>{
    if(e.isComposing||e.keyCode===229||!["Enter","Escape"].includes(e.key))return;
    e.preventDefault();e.stopPropagation();
    if(saving)return;
    if(e.key==="Escape"||input.value===original){finish(true);return;}
    if(!input.value.trim()){input.setCustomValidity("새 이름을 입력하세요.");input.reportValidity();return;}
    saving=true;input.readOnly=true;
    try{
      await applyRename(button,input.value,await prepared);
      finish(true);
      toast(args.entry==="proposal"?"예상 이동 경로에 새 이름을 적용했습니다.":"디스크에 새 이름을 적용했습니다.");
    }catch(error){
      saving=false;input.readOnly=false;
      if(!input.isConnected){finish(false);errorDialog(error);return;}
      input.focus();input.setCustomValidity(error.message);input.reportValidity();
    }
  });
}
function rows(){
  if(!data||!$("#folder-tree"))return;
  const ids=moveCandidates().map(f=>f.id),key=data.generation+"/"+ids.join(",");
  if(key!==layoutKey){
    layoutKey=key;layoutReady=false;layout=new Map();
    call("review",{files:ids}).then(result=>{
      if(key!==layoutKey)return;
      layout=new Map(result.map(row=>[row.id,row]));layoutReady=true;paintTree();
    }).catch(error=>{if(key===layoutKey){layoutKey="";errorDialog(error);}});
  }
  paintTree();
}
function infoRows(items){return '<dl class="info-list">'+items.filter(([,v])=>v!==undefined && v!==null && v!=="").map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join("")+'</dl>';}
function syncInspector(){
  const el=$("#file-inspector");if(!el)return;
  el.closest(".review-workspace").classList.toggle("inspecting",detailOpen);el.classList.toggle("open",detailOpen);$("#detail-scrim").hidden=!compactDetails.matches||!detailOpen;
  el.setAttribute("role",compactDetails.matches?"dialog":"complementary");
  if(compactDetails.matches&&detailOpen)el.setAttribute("aria-modal","true");else el.removeAttribute("aria-modal");
}
function closeDetail(){
  detailOpen=false;syncInspector();$('[data-file="'+activeId+'"]')?.focus();
}
async function detail(id,open=true){
  const f=files.get(id);if(!f)return;
  const version=++detailVersion,generation=data.generation;
  activeId=id;detailInfo=null;relatedRows=null;relatedBusy=false;relatedError="";detailTab="evidence";detailOpen=open;rows();syncInspector();
  $("#inspector-body").innerHTML='<div class="empty" role="status">파일 근거를 불러오는 중…</div>';
  if(open&&compactDetails.matches)$("#file-inspector").focus();
  try{
    const info=await call("detail",{id});
    if(version!==detailVersion||data?.generation!==generation||!$("#inspector-body"))return;
    detailInfo=info;renderInspector();
  }catch(e){if(version===detailVersion&&$("#inspector-body"))$("#inspector-body").innerHTML='<div class="empty" role="alert">'+esc(e.message)+btn("retryDetail","다시 시도","arrows-clockwise")+'</div>';}
}
function renderInspector(){
  const f=files.get(activeId),info=detailInfo;if(!f||!info||!$("#inspector-body"))return;
  const targetLabel=f.state==="중복 사본"?"보존할 대표 파일":"예상 경로";
  const archiveSection=info.archiveEntries?.length
    ?'<section class="detail-section"><h3>압축 내부 파일 ('+(info.archiveTruncated?info.archiveTotal+'개 이상':info.archiveTotal+'개')+')</h3><ul class="archive-list">'+
      info.archiveEntries.map(name=>'<li title="'+esc(name)+'">'+esc(name)+'</li>').join("")+
      '</ul>'+(info.archiveTotal>info.archiveEntries.length||info.archiveTruncated?'<p class="muted archive-note">압축을 풀지 않고 앞부분 '+info.archiveEntries.length+'개 이름만 표시합니다.</p>':"")+'</section>'
    :"";
  $("#inspector-body").innerHTML='<div class="inspector-file">'+reviewIcon(f.ext)+'<div><h3>'+esc(f.name)+'</h3><p>'+esc((f.ext||"파일").toUpperCase())+' · '+bytes(f.size)+'</p></div></div><div class="detail-tabs" role="group" aria-label="파일 근거 보기 방식"><button data-detail-tab="evidence" aria-pressed="'+(detailTab==="evidence")+'">파일 근거</button><button data-detail-tab="related" aria-pressed="'+(detailTab==="related")+'">'+icon("git-branch")+'관계 보기</button></div>'+
    (detailTab==="related"?relatedContent(f):'<section class="detail-section"><h3>추천 설명</h3><p class="info-note">'+esc(info.note||"추천 설명이 없습니다.")+(info.evidence?'<br>'+esc(info.evidence):"")+'</p>'+infoRows([["현재 묶음",groups.get(f.group)?.title||"미분류"],["판정",f.state],["신뢰도",f.confidence?.toFixed(2)]])+'</section><section class="detail-section"><h3>실제 파일 정보</h3>'+infoRows([["원래 경로",info.path||f.path],[targetLabel,originalLayout.get(f.id)?.target||"원래 위치 유지"],["수정 시각",info.modified],["생성 시각",info.created]])+'</section>'+archiveSection+'<details class="detail-more"><summary>추가 분석 정보</summary>'+infoRows([["정규화 이름",info.normalized],["핵심 단어",info.tokens?.join(" · ")],["역할",info.roles?.join(" · ")],["순번",info.sequence],["버전",info.versions?.join(" · ")],["다운로드 페이지",info.page],["출처 페이지",info.source_page],["다운로드 사이트",f.host],["본문 발췌",info.excerpt]])+'</details>');
}
function relatedContent(f){
  const center='<div class="relation-center">'+icon("file-text")+'<div><small>선택한 파일</small><strong>'+esc(f.name)+'</strong></div></div>';
  if(relatedBusy)return center+'<p class="empty" role="status">연결된 파일을 확인하는 중…</p>';
  if(relatedError)return center+'<p class="empty" role="alert">'+esc(relatedError)+'</p>'+btn("retryRelated","다시 시도","arrows-clockwise");
  const rows=relatedRows||[];
  return '<p class="related-caption">관련 파일 최대 5개 · 파일명을 누르면 상세 근거가 열립니다.</p>'+center+
    (rows.length?'<ol class="related-list">'+rows.map(r=>{
      const score=Number(r.score),band=score>=60?"high":score>=35?"medium":"low";
      const label=score>=60?"높음":score>=35?"보통":"낮음";
      return '<li><button class="related-file" data-related-file="'+esc(r.id)+'" aria-label="'+esc(r.name)+' 상세 보기, 관련도 '+score+'점, '+label+'"><span class="relation-score '+band+'" title="관련도 '+score+'/100 · '+label+'" aria-hidden="true">'+score+'</span><strong>'+esc(r.name)+'</strong></button></li>';
    }).join("")+'</ol><p class="relation-legend">관련도 / 100 · 초록 60 이상 · 노랑 35–59 · 빨강 34 이하</p>':'<p class="empty">현재 연결된 파일이 없습니다. 다른 파일을 선택해 살펴보세요.</p>');
}
async function loadRelated(){
  if(activeId===null||!detailInfo||relatedBusy)return;
  const id=activeId,version=detailVersion;relatedBusy=true;relatedError="";renderInspector();
  try{
    const result=await call("related",{id});if(version!==detailVersion||id!==activeId)return;
    relatedRows=result.slice(0,5);
  }catch(e){if(version===detailVersion)relatedError=e.message;}
  finally{if(version===detailVersion){relatedBusy=false;renderInspector();}}
}
async function historyDialog(){
  const version=++searchVersion;
  showDialog("정리 이력","","<div id='history-list' aria-live='polite'>기록을 불러오는 중…</div>",btn("close","닫기"),null,true);
  const batches=await call("history");
  if(version!==searchVersion||!$("#history-list"))return;
  $("#history-list").innerHTML=batches.map(batch=>{
    const operation=batch.operation==="rename"?"이름 변경":"이동";
    const parts=[operation+" "+batch.moved+"개","복원 "+batch.undone+"개","복원 대기 "+batch.pending+"개"];
    if(batch.trashed)parts.push("휴지통 이동 "+batch.trashed+"개");
    if(batch.deleted)parts.push("영구 삭제 "+batch.deleted+"개");
    const summary=batch.readable?parts.join(" · "):"이력 파일을 읽을 수 없습니다.";
    return '<article class="history-batch"><div class="history-head"><strong>'+esc(batch.time)+'</strong>'+
      '<button class="btn" data-history="'+esc(batch.id)+'" '+(batch.readable?"":"disabled")+'>파일과 경로 보기</button></div><p>'+summary+'</p></article>';
  }).join("")||"정리 기록이 없습니다.";
}
async function historyDetail(batch){
  const version=++searchVersion, records=await call("historyDetail",{batch});
  if(version!==searchVersion)return;
  const states={moved:"이동됨",undone:"복원됨",skipped:"건너뜀",failed:"실패",planned:"이동 미확인",trashed:"휴지통으로 이동됨",deleted:"영구 삭제됨",undo_reverting:"되돌리기 취소 복구 중"};
  const body=records.map(r=>'<div class="move-row"><b>'+esc(r.operation==="rename"&&r.status==="moved"?"이름 변경됨":states[r.status]||r.status)+'</b>'+
    infoRows([["원래 경로",r.source],["대상 경로",r.target],["기록 당시 원본",r.recordedSource],["기록 당시 목적지",r.recordedTarget],["사유",r.reason]])+'</div>').join("");
  showDialog("정리 기록 상세","",body,btn("history","이력 목록")+
    (records.some(r=>r.pending)?btn("submitDialog","이 작업 복원 미리보기","arrow-counter-clockwise",true):""),()=>preview("undo",{batch}),true);
}
function groupMenu(){
  const items=[],ids=editableIds();
  const g=groups.get(files.get(ids[0])?.group)||groups.get(scope);
  const add=(type,label,glyph)=>items.push('<button class="menu-btn" data-edit="'+type+'" data-group="'+esc(g?.id||"")+'">'+icon(glyph)+esc(label)+'</button>');
  if(ids.length){add("assign","다른 그룹으로 이동","folder-notch-open");add("create","새 그룹 만들기","folder-simple-plus");add("manual","체크한 파일을 폴더로 이동","arrow-square-out");}
  if(g){add("rename","그룹 이름 변경","pencil-simple");add("merge","두 그룹 병합","intersect");if(ids.length&&ids.length<g.count&&ids.every(id=>files.get(id).group===g.id))add("split","선택 파일로 그룹 분리","git-fork");}
  if(ids.length===2){add("must","두 파일을 같은 그룹으로 지정","link");add("cannot","두 파일을 다른 그룹으로 지정","link-break");add("clear","두 파일의 관계 해제","eraser");}
  showDialog("그룹 편집",ids.length?ids.length+"개 파일 선택":g?.title||"",items.join(""));
}
async function applyEdit(args){
  await call("edit",args);
  close();await scan();toast("그룹 편집을 저장했어요.");
}
async function editForm(kind,gid){
  const ids=editableIds(),g=groups.get(gid);
  if(kind==="rename"){
    const name=$('[data-tree="'+CSS.escape(folderBranches.get(gid)||gid)+'"] .entry-title');
    close();
    if(!name){toast("폴더를 목록에서 다시 선택하세요.");return;}
    name.scrollIntoView({block:"nearest"});pickedKey=entryKey(name);markSelection();
    return editEntry(name);
  }
  if(kind==="manual"){close();return preview("manual");}
  const args={kind,files:ids,group:g?.id||null};
  if(["must","cannot","clear"].includes(kind))return applyEdit(args);
  if(["assign","merge"].includes(kind)){
    const choices=data.groups.filter(t=>kind!=="merge"||t.id!==gid);
    if(!choices.length&&kind==="merge"){toast("병합할 다른 그룹이 없습니다.");return;}
    const opts=(kind==="assign"?'<option value="">미분류</option>':"")+choices.map(t=>'<option value="'+t.id+'">'+esc(t.title)+" ("+t.count+'개)</option>').join("");
    showDialog(kind==="assign"?"다른 그룹으로 이동":"두 그룹 병합","","<label>대상 그룹<select id=\"value\" class=\"field\">"+opts+"</select></label>",
      btn("close","취소")+btn("submitDialog","적용","check",true),()=>applyEdit({...args,target:$("#value").value}));return;
  }
  const cover=kind==="course"?await call("cover",{group:gid}):null;
  const title=({create:"새 그룹 만들기",split:"그룹 분리",course:"그룹 이름 확인"})[kind];
  showDialog(title,cover?.[1]||"",'<label>그룹 이름<input id="value" class="field" maxlength="140" value="'+esc(cover?.[0]||"")+'"></label>',
    btn("close","취소")+btn("submitDialog","저장","check",true),()=>{const val=$("#value").value.trim();if(!val){$("#value").focus();return;}return applyEdit({...args,title:val});});
  $("#value").focus();$("#value").select();
}
function showExecutionResultDialog(report){
  if(!report||Array.isArray(report)){
    const lines=Array.isArray(report)?report:[];
    showDialog("파일 처리 결과","",'<div class="result-lines">'+esc(lines.join("\n"))+'</div>',btn("close","닫기","check",true),null,true);
    return;
  }
  const s=report.summary||{};
  const isUndo=report.kind==="undo";
  const cancelled=Boolean(report.cancelled);
  const issues=report.issues||[];
  const groupsList=report.groups||[];
  const trashed=report.trashedFiles||[];
  const deleted=report.deletedFiles||[];
  const rolledBack=report.rolledBackFiles||[];
  const fmt=n=>Number(n||0).toLocaleString("ko-KR");

  let bannerKind="success",bannerIcon="check-circle",bannerTitle="",bannerSub="";
  if(cancelled){
    if(s.rollbackFailed>0){
      bannerKind="danger";bannerIcon="warning";
      bannerTitle=(isUndo?"되돌리기 취소됨":"작업 취소됨")+" · 일부 파일 복구 확인 필요";
      bannerSub=fmt(s.rolledBack)+"개 복구 완료 · "+fmt(s.rollbackFailed)+"개 복구 실패";
    }else if(isUndo){
      bannerKind="cancelled";bannerIcon="arrow-counter-clockwise";
      bannerTitle="되돌리기 취소됨 · 이전 상태 유지";
      bannerSub=s.rolledBack>0
        ?"복원 중이던 "+fmt(s.rolledBack)+"개 파일을 다시 정리 폴더로 되돌렸습니다."+(s.notAttempted>0?" 나머지 "+fmt(s.notAttempted)+"개는 그대로 두었습니다.":"")
        :"변경된 파일 없이 되돌리기를 취소했습니다.";
    }else{
      const hasIrreversible=(s.trashed||0)>0||(s.deleted||0)>0;
      bannerKind=(!s.rolledBack&&hasIrreversible)?"warning":"cancelled";
      bannerIcon=(!s.rolledBack&&hasIrreversible)?"warning-circle":"arrow-counter-clockwise";
      if(s.rolledBack>0&&hasIrreversible)bannerTitle="작업 취소됨 · 이동 파일 복구 완료";
      else if(s.rolledBack>0)bannerTitle="작업 취소됨 · 원위치 복구 완료";
      else if(hasIrreversible)bannerTitle="작업 취소됨 · 일부 사본 정리됨";
      else bannerTitle="작업 취소됨";
      const subParts=[];
      if(s.rolledBack>0)subParts.push("이미 이동한 "+fmt(s.rolledBack)+"개 파일을 원래 위치로 되돌렸습니다.");
      else if(!hasIrreversible)subParts.push("변경된 파일 없이 작업을 취소했습니다.");
      if(s.trashed>0)subParts.push("이미 휴지통으로 이동한 "+fmt(s.trashed)+"개는 Windows 휴지통에서 복원할 수 있습니다.");
      if(s.deleted>0)subParts.push("이미 영구 삭제된 "+fmt(s.deleted)+"개는 복원할 수 없습니다.");
      if(s.notAttempted>0)subParts.push("나머지 "+fmt(s.notAttempted)+"개는 처리하지 않았습니다.");
      bannerSub=subParts.join(" ");
    }
  }else if(issues.length>0){
    bannerKind="warning";bannerIcon="warning-circle";
    bannerTitle=(isUndo?"파일 복원 완료":"파일 이동 완료")+" · "+fmt(issues.length)+"건 확인 필요";
    if(isUndo){
      bannerSub=fmt(s.moved)+"개 파일을 원래 위치로 복원했습니다.";
    }else{
      const doneParts=[];
      if(s.moved>0)doneParts.push(fmt(s.moved)+"개 파일을 "+fmt(s.folders)+"개 폴더로 이동");
      if(s.trashed>0)doneParts.push("중복 "+fmt(s.trashed)+"개 휴지통 이동");
      if(s.deleted>0)doneParts.push("중복 "+fmt(s.deleted)+"개 영구 삭제");
      bannerSub=doneParts.length?doneParts.join(" · ")+"했습니다.":"아래 확인 필요한 항목을 확인하세요.";
    }
  }else{
    bannerTitle=isUndo?"파일 복원 완료":"파일 이동 완료";
    if(isUndo){
      bannerSub=fmt(s.moved)+"개 파일을 "+fmt(s.folders)+"개 위치로 되돌렸습니다.";
    }else{
      const doneParts=[];
      if(s.moved>0)doneParts.push(fmt(s.moved)+"개 파일을 "+fmt(s.folders)+"개 폴더로 정리");
      if(s.trashed>0)doneParts.push("중복 사본 "+fmt(s.trashed)+"개 휴지통 이동");
      if(s.deleted>0)doneParts.push("중복 사본 "+fmt(s.deleted)+"개 영구 삭제");
      bannerSub=doneParts.length?doneParts.join(" · ")+"했습니다.":"처리할 파일이 없었습니다.";
    }
  }

  const statCards=[];
  const addStat=(label,value,tone="")=>statCards.push('<div class="result-stat'+(tone?" "+tone:"")+'"><small>'+esc(label)+'</small><strong>'+fmt(value)+'<span>개</span></strong></div>');
  if(isUndo){
    if(!cancelled||s.moved>0)addStat("복원 완료",s.moved,"success");
    if(s.folders>0)addStat("복원 위치",s.folders);
    if(s.rolledBack>0)addStat("원래 폴더 복구",s.rolledBack,"accent");
    if(s.notAttempted>0)addStat("미처리(취소)",s.notAttempted);
    if(s.skipped>0)addStat("보류 · 불가",s.skipped,s.rollbackFailed>0?"danger":"warning");
  }else{
    if(!cancelled||s.moved>0)addStat("이동 완료",s.moved,"success");
    if(s.folders>0)addStat("정리 폴더",s.folders);
    if(s.trashed>0)addStat("휴지통 이동",s.trashed,"warning");
    if(s.deleted>0)addStat("영구 삭제",s.deleted,"danger");
    if(s.rolledBack>0)addStat("원위치 복구",s.rolledBack,"accent");
    if(s.notAttempted>0)addStat("미처리(취소)",s.notAttempted);
    if(s.skipped>0)addStat("건너뜀 · 오류",s.skipped,s.rollbackFailed>0?"danger":"warning");
  }

  const issueHtml=issues.length?'<section class="result-section result-issues"><div class="result-section-head"><h3>'+icon("warning-circle")+'확인 필요한 항목</h3><span class="result-count warning">'+fmt(issues.length)+'건</span></div><ul class="result-issue-list">'+
    issues.map(item=>'<li class="result-issue-row"><span class="result-pill '+(item.label==="복구 실패"?"danger":"warning")+'">'+esc(item.label)+'</span><div class="result-issue-body"><strong title="'+esc(item.source||item.target||item.name)+'">'+esc(item.name)+'</strong>'+(item.reason?'<small>'+esc(item.reason)+'</small>':"")+'</div></li>').join("")+
    '</ul></section>':"";

  const detailPanels=[];
  for(const g of groupsList){
    detailPanels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span><i class="result-folder" aria-hidden="true"></i><strong title="'+esc(g.folder)+'">'+esc(g.name)+'</strong><span class="result-group-path" title="'+esc(g.folder)+'">'+esc(g.parent||g.folder)+'</span><b>'+fmt(g.files.length)+'개</b></summary><ul class="result-file-list">'+
      g.files.map((name,i)=>'<li title="'+esc(g.paths?.[i]||name)+'">'+esc(name)+'</li>').join("")+'</ul></details>');
  }
  if(trashed.length){
    detailPanels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span>'+icon("trash")+'<strong>휴지통으로 이동한 중복 사본</strong><span class="result-group-path">Windows 휴지통</span><b>'+fmt(trashed.length)+'개</b></summary><ul class="result-file-list">'+
      trashed.map(f=>'<li title="'+esc(f.source)+'">'+esc(f.name)+'<span class="result-file-meta"> · 대표: '+esc(f.representative)+'</span></li>').join("")+'</ul></details>');
  }
  if(deleted.length){
    detailPanels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span>'+icon("warning")+'<strong>영구 삭제한 중복 사본</strong><span class="result-group-path">복원 불가</span><b>'+fmt(deleted.length)+'개</b></summary><ul class="result-file-list">'+
      deleted.map(f=>'<li title="'+esc(f.source)+'">'+esc(f.name)+'<span class="result-file-meta"> · 대표: '+esc(f.representative)+'</span></li>').join("")+'</ul></details>');
  }
  if(rolledBack.length){
    detailPanels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span>'+icon("arrow-counter-clockwise")+'<strong>'+(isUndo?"원래 폴더로 되돌린 파일":"원위치 복구된 파일")+'</strong><span class="result-group-path">자동 복구 완료</span><b>'+fmt(rolledBack.length)+'개</b></summary><ul class="result-file-list">'+
      rolledBack.map(f=>'<li title="'+esc(f.source)+'">'+esc(f.name)+'</li>').join("")+'</ul></details>');
  }

  const groupsHeading=isUndo?"복원 위치별 내역":(cancelled?"처리 및 복구 내역":"폴더별 처리 내역");
  const groupsHtml=detailPanels.length?'<section class="result-section result-groups"><div class="result-section-head"><h3>'+esc(groupsHeading)+'</h3>'+
    (detailPanels.length>=2?'<button type="button" class="result-toggle-all" id="result-toggle-all">모두 펼치기</button>':"")+
    '</div><div class="result-group-list">'+detailPanels.join("")+'</div></section>':"";

  const body='<div class="result-banner '+bannerKind+'">'+icon(bannerIcon)+'<div><strong>'+esc(bannerTitle)+'</strong><p>'+esc(bannerSub)+'</p></div></div>'+
    (statCards.length?'<div class="result-stats">'+statCards.join("")+'</div>':"")+
    issueHtml+groupsHtml;
  showDialog("파일 처리 결과","",body,btn("close","닫기","check",true),null,true);
  const toggleAll=$("#result-toggle-all");
  if(toggleAll){
    toggleAll.onclick=()=>{
      const panels=[...document.querySelectorAll("#dialog .result-group")];
      const shouldOpen=panels.some(p=>!p.open);
      panels.forEach(p=>{p.open=shouldOpen;});
      toggleAll.textContent=shouldOpen?"모두 접기":"모두 펼치기";
    };
  }
}
async function executePlan(token, mode="move", existingTask=null){
  close();setBusy(true);
  let task=existingTask;
  if(task?.cancelling){
    endTask();setBusy(false);
    toast(mode==="undo"?"되돌리기 작업을 취소했습니다.":"작업을 취소했습니다.");
    return;
  }
  if(task){
    task.phase="execute";
    task.percent=null;
    task.etaSeconds=null;
    task.etaUpdatedAt=performance.now();
    $("#status-label").textContent=mode==="undo"?"파일 원위치 복원 중":"파일 이동 중";
    renderTaskTime();
  }else{
    task=beginTask(mode,mode==="undo"?"파일 원위치 복원 중":"파일 이동 중","execute");
  }
  let report;
  try{report=await call("execute",{token,detailed:true,taskId:task.taskId});}
  catch(e){
    if(e.code==="cancelled"){toast(e.message||(mode==="undo"?"되돌리기 작업을 취소했습니다.":"작업을 취소했습니다."));return;}
    throw e;
  }
  finally{endTask();setBusy(false);}
  const diskChanged=!report||Array.isArray(report)||!report.cancelled||((report.summary?.moved||0)+(report.summary?.trashed||0)+(report.summary?.deleted||0)+(report.summary?.rollbackFailed||0))>0;
  if(diskChanged){
    const notice=mode==="undo"
      ?"파일 복원이 완료되었습니다. 다시 정리하려면 [파일 정리하기]를 누르세요."
      :"파일 이동이 완료되었습니다. 다시 정리하려면 [파일 정리하기]를 누르세요.";
    clearReviewState(notice);
  }
  showExecutionResultDialog(report);
  if($("#external-query").value.trim()){
    if(view==="search")liveSearch();else retryOnReturn=true;
  }
}
function showPreviewDialog(kind, result, args={}){
  const mode=kind==="undo"?"undo":"move";
  const isUndo=kind==="undo";
  const fmt=n=>Number(n||0).toLocaleString("ko-KR");
  const baseName=p=>String(p||"").split(/[\\/]/).filter(Boolean).pop()||String(p||"");
  const rows=result.rows||[];
  const active=rows.filter(r=>!r.skip);
  const moveRows=rows.filter(r=>(r.action||"move")==="move");
  const trashRows=rows.filter(r=>r.action==="trash");
  const deleteRows=rows.filter(r=>r.action==="delete");
  const activeMove=moveRows.filter(r=>!r.skip);
  const activeTrash=trashRows.filter(r=>!r.skip);
  const activeDelete=deleteRows.filter(r=>!r.skip);
  const skippedRows=rows.filter(r=>r.skip);
  const byFolder=new Map();
  activeMove.forEach(r=>{const path=parentPath(r.target);if(!byFolder.has(path))byFolder.set(path,[]);byFolder.get(path).push(r);});
  const sortedFolders=[...byFolder.entries()].sort((a,b)=>baseName(a[0]).localeCompare(baseName(b[0]),"ko")||a[0].localeCompare(b[0],"ko"));
  const title=isUndo?"복원 경로 미리보기":"폴더 정리 미리보기";

  const parts=[];
  if(activeMove.length)parts.push(fmt(activeMove.length)+"개 파일 "+(isUndo?"복원 예정":"이동 예정"));
  if(sortedFolders.length)parts.push(fmt(sortedFolders.length)+"개 "+(isUndo?"위치":"폴더"));
  if(activeTrash.length)parts.push("휴지통 이동 "+fmt(activeTrash.length)+"개");
  if(activeDelete.length)parts.push("영구 삭제 "+fmt(activeDelete.length)+"개");
  if(!parts.length)parts.push("0개 파일 "+(isUndo?"복원 예정":"처리 예정"));
  if(skippedRows.length)parts.push(fmt(skippedRows.length)+"개 "+(isUndo?"보류":"건너뜀"));

  const statCards=[];
  const addStat=(label,value,tone="")=>statCards.push('<div class="result-stat'+(tone?" "+tone:"")+'"><small>'+esc(label)+'</small><strong>'+fmt(value)+'<span>개</span></strong></div>');
  if(isUndo){
    addStat("복원할 파일",activeMove.length,"accent");
    if(sortedFolders.length)addStat("복원 위치",sortedFolders.length);
    if(skippedRows.length)addStat("복원 불가 · 보류",skippedRows.length,"warning");
  }else{
    addStat("이동할 파일",activeMove.length,"accent");
    if(sortedFolders.length)addStat("정리 폴더",sortedFolders.length);
    if(activeTrash.length)addStat("중복 · 휴지통",activeTrash.length,"warning");
    if(activeDelete.length)addStat("중복 · 영구 삭제",activeDelete.length,"danger");
    if(skippedRows.length)addStat("건너뜀 · 보류",skippedRows.length,"warning");
  }

  const notice=activeDelete.length
    ?'<p class="delete-warning" role="alert">'+icon("warning")+"영구 삭제 "+fmt(activeDelete.length)+"개는 되돌릴 수 없습니다.</p>"
    :(activeTrash.length
      ?'<p class="preview-notice">'+icon("trash")+"중복 사본 "+fmt(activeTrash.length)+"개는 대표 원본 1개를 보존한 뒤 Windows 휴지통으로 이동합니다.</p>"
      :"");

  const skippedHtml=skippedRows.length
    ?'<section class="result-section result-issues"><div class="result-section-head"><h3>'+icon("warning-circle")+(isUndo?"복원 불가 · 보류 항목":"건너뛰는 항목")+'</h3><span class="result-count warning">'+fmt(skippedRows.length)+'건</span></div><ul class="result-issue-list">'+
      skippedRows.map(r=>{
        const pill=isUndo?(r.action==="trash"||r.action==="delete"?"복원 불가":"복원 보류"):"건너뜀";
        return '<li class="result-issue-row move-row"><span class="result-pill warning">'+esc(pill)+'</span><div class="result-issue-body"><strong title="'+esc(r.source)+'">'+esc(r.name)+'</strong><small>'+esc(r.skip)+'</small></div></li>';
      }).join("")+
      '</ul></section>'
    :"";

  const panels=[];
  const dupPanel=(label,sub,glyph,list)=>{
    if(!list.length)return;
    panels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span>'+icon(glyph)+'<strong>'+esc(label)+'</strong><span class="result-group-path">'+esc(sub)+'</span><b>'+fmt(list.length)+'개</b></summary><ul class="result-file-list">'+
      list.map(f=>'<li class="move-row" title="'+esc("현재: "+f.source+"\n보존 대표: "+f.target)+'">'+esc(f.name)+'<span class="result-file-meta"> · 대표 보존: '+esc(baseName(f.target))+'</span></li>').join("")+
      '</ul></details>');
  };
  dupPanel("휴지통으로 이동할 중복 사본","Windows 휴지통","trash",activeTrash);
  dupPanel("영구 삭제할 중복 사본","복원 불가","warning",activeDelete);

  for(const [folder,fs] of sortedFolders){
    const folderLabel=baseName(folder);
    const parentLabel=parentPath(folder);
    panels.push('<details class="result-group"><summary><span class="disclosure-hit" aria-hidden="true"></span><i class="result-folder" aria-hidden="true"></i><strong title="'+esc(folder)+'">'+esc(folderLabel)+'</strong><span class="result-group-path" title="'+esc(folder)+'">'+esc(parentLabel||folder)+'</span><b>'+fmt(fs.length)+'개</b></summary><ul class="result-file-list">'+
      fs.map(f=>{
        const srcParent=parentPath(f.source);
        const fromHint=(!isUndo&&srcParent&&srcParent!==parentLabel)?'<span class="result-file-meta"> · ← '+esc(baseName(srcParent))+'</span>':"";
        return '<li class="move-row" title="'+esc("원래: "+f.source+"\n"+(isUndo?"복원: ":"이동: ")+f.target)+'">'+esc(f.name)+fromHint+'</li>';
      }).join("")+
      '</ul></details>');
  }

  const listHeading=isUndo?"복원 위치별 예정 내역":"폴더별 정리 예정 내역";
  const panelsHtml=panels.length
    ?'<section class="result-section result-groups"><div class="result-section-head"><h3>'+esc(listHeading)+'</h3>'+
      (panels.length>=2?'<button type="button" class="result-toggle-all" id="preview-toggle-all">모두 펼치기</button>':"")+
      '</div><div class="result-group-list">'+panels.join("")+'</div></section>'
    :"";

  const body=rows.length
    ?(notice+'<div class="result-stats">'+statCards.join("")+'</div>'+skippedHtml+panelsHtml)
    :'<p class="empty">처리할 파일이 없습니다.</p>';

  const submitLabel=isUndo?active.length+"개 파일 복원":(activeTrash.length||activeDelete.length)?active.length+"개 파일 정리":active.length+"개 파일 이동";
  showDialog(title,parts.join("   ·   "),body,btn("close","취소")+
    (kind==="organize"&&activeMove.length?btn("changeMoveParent","새 묶음의 상위 폴더 변경","folder-open"):"")+(active.length?btn("submitDialog",submitLabel,isUndo?"arrow-counter-clockwise":"folder-simple-plus",true):""),
    ()=>executePlan(result.token,mode),true);

  const toggleAll=$("#preview-toggle-all");
  if(toggleAll){
    const syncLabel=()=>{
      const all=[...document.querySelectorAll("#dialog .result-group")];
      toggleAll.textContent=all.some(p=>!p.open)?"모두 펼치기":"모두 접기";
    };
    syncLabel();
    toggleAll.onclick=()=>{
      const all=[...document.querySelectorAll("#dialog .result-group")];
      const shouldOpen=all.some(p=>!p.open);
      all.forEach(p=>{p.open=shouldOpen;});
      syncLabel();
    };
  }
  const change=$('[data-action="changeMoveParent"]');
  if(change)change.onclick=async()=>{
    try{
      const destination=await call("chooseFolder");
      if(destination)await preview(kind,{...args,destination});
    }catch(e){errorDialog(e);}
  };
}
async function preview(kind,args={}){
  if(busy)return;
  const targetFiles=kind==="organize"?moveCandidates().map(f=>f.id):kind==="manual"?editableIds():[];
  const mode=kind==="undo"?"undo":"move";
  let result;
  setBusy(true);const task=beginTask(mode,kind==="undo"?"되돌릴 파일과 경로 확인 중":"파일과 경로 확인 중","check");
  try{result=await call("preview",{kind,files:targetFiles,taskId:task.taskId,...args});}
  catch(e){
    if(e.code==="cancelled"){toast(e.message||(kind==="undo"?"되돌리기 작업을 취소했습니다.":"작업을 취소했습니다."));return;}
    throw e;
  }
  finally{endTask();setBusy(false);}
  if(task.cancelling){toast(kind==="undo"?"되돌리기 작업을 취소했습니다.":"작업을 취소했습니다.");return;}
  if(!result)return;
  showPreviewDialog(kind,result,args);
}
async function action(key){
  if(key==="close"){close();return;}
  if(key==="closeDetail"){closeDetail();return;}
  if(key==="cancel"){requestCancel();return;}
  if(key==="openDownloads"){await call("openDownloads");return;}
  if(busy)return;
  switch(key){
    case "scan":return scan();
    case "settings":return settingsDialog();
    case "all":return setScope("all");
    case "dismissBanner":searchBanner="";syncSearchBanner();return;
    case "moveSelected":
    case "organize":
      if($("#move-selected")?.disabled)return;
      return preview("organize",{destinationMode:options.folderMode});
    case "addSource":return addSource();
    case "installAiPack":return installAiPack();
    case "sources":return sourcesDialog();
    case "rules":return rulesDialog();
    case "clearRulesAsk":rulesConfirmClear=true;if(currentRules)renderRulesDialog(currentRules);return;
    case "clearRulesCancel":rulesConfirmClear=false;if(currentRules)renderRulesDialog(currentRules);return;
    case "clearRulesConfirm":return clearAllRules();
    case "history":return historyDialog();
    case "retryRelated":return loadRelated();
    case "undo":return preview("undo");
    case "groupMenu":return groupMenu();
    case "groupRename":return editForm("rename",scope);
    case "retryDetail":return detail(activeId);
    case "confirmCourse":return editForm("course",scope);
    case "submitDialog":{const fn=dialogAction;if(fn){const b=$('[data-action="submitDialog"]');if(b)b.disabled=true;try{await fn();}finally{if(b?.isConnected)b.disabled=false;}}return;}
  }
}
document.addEventListener("click",async e=>{
  try {
    const searchRow=e.target.closest("tr[data-search-id]");
    if(searchRow && !e.target.closest("[data-copy-path],input")){
      const button=searchRow.querySelector("[data-entry]");
      inspectSearch(shownSearchRows.find(r=>r.id===searchRow.dataset.searchId));
      if(button && !e.target.closest(".entry-text") && e.detail!==0){
        clearTimeout(renameTimer);renameCandidate="";pickedKey=entryKey(button);markSelection();
        button.focus({preventScroll:true});return;
      }
    }
    const nameButton=e.target.closest("[data-entry]");
    if(nameButton){
      e.preventDefault();
      clearTimeout(renameTimer);
      if(busy||(!e.target.closest(".entry-text")&&e.detail!==0))return;
      const key=entryKey(nameButton),already=pickedKey===key && (nameButton.dataset.entry!=="search"||renameCandidate===key);
      renameCandidate=key;
      pickedKey=key;markSelection();
      if(e.detail===0)return await openEntry(nameButton);
      if(e.detail===1&&already)renameTimer=setTimeout(()=>{
        if(nameButton.isConnected&&pickedKey===key)editEntry(nameButton).catch(errorDialog);
      },doubleClickMs+30);
      return;
    }
    clearTimeout(renameTimer);
    const el=e.target.closest("button,input,tr[data-file]");if(!el)return;
    const d=el.dataset;
    if(d.history)return await historyDetail(d.history);
    if(d.copyPath){await navigator.clipboard.writeText(d.copyPath);toast("경로를 복사했어요.");return;}
    if(d.action)return await action(d.action);
    if(busy)return;
    if(d.removeRoot!==undefined){sourceDraft.roots.splice(Number(d.removeRoot),1);renderSources();return;}
    if(d.ruleKind!==undefined)return await deleteRuleItem(d.ruleKind,Number(d.ruleIndex),el);
    if(d.view){if(d.view!=="search"&&!data)return await sourcesDialog();status("");view=d.view;scope=null;detailOpen=false;detailVersion++;render();return;}
    if(d.scope){setScope(d.scope);return;}
    if(d.tierFilter){tierFilter=d.tierFilter;document.querySelectorAll("[data-tier-filter]").forEach(b=>{const on=b.dataset.tierFilter===tierFilter;b.classList.toggle("active",on);b.setAttribute("aria-pressed",String(on));});paintTree();return;}
    if(d.fileEdit){const ids=editableIds();if(!ids.length)return;if(d.fileEdit==="unclassify")return await applyEdit({kind:"assign",files:ids,target:""});return await editForm(d.fileEdit,scope);}
    if(d.detailTab){detailTab=d.detailTab;renderInspector();if(detailTab==="related"&&relatedRows===null)return await loadRelated();return;}
    if(d.relatedFile!==undefined){
      const id=Number(d.relatedFile),f=files.get(id);if(!f)return;
      query="";$("#search").value="";expanded.add(folderBranches.get(f.group)||"hold");rows();await detail(id);
      $('[data-file="'+id+'"]')?.scrollIntoView({block:"nearest"});return;
    }
    if(d.check!==undefined||el.id==="all-check"){
      if(el.id==="all-check")visibleFiles().forEach(f=>el.checked?selected.add(f.id):selected.delete(f.id));
      else if(el.checked)selected.add(+d.check);else selected.delete(+d.check);rows();return;
    }
    if(d.file!==undefined)return await detail(+d.file);
    if(d.edit)return await editForm(d.edit,d.group||null);
  } catch(err){errorDialog(err);}
});
document.addEventListener("pointerdown",e=>{
  const button=e.target.closest("[data-entry]");
  if(button&&!e.target.closest(".entry-text"))e.preventDefault();
});
document.addEventListener("dblclick",e=>{
  const button=e.target.closest(".entry-text")?.closest("[data-entry]");
  if(!button||busy)return;
  clearTimeout(renameTimer);e.preventDefault();openEntry(button).catch(errorDialog);
});
document.addEventListener("keydown",e=>{
  if(e.key===" " && e.target.matches('[data-entry="search"]')){
    e.preventDefault();clearTimeout(renameTimer);renameCandidate="";
    pickedKey=entryKey(e.target);markSelection();
    inspectSearch(shownSearchRows.find(row=>row.id===e.target.dataset.id));return;
  }
  if(e.key==="F2"&&!folderEditor){
    const button=e.target.closest("[data-entry]")||e.target.closest(".folder-tree summary")?.querySelector("[data-entry]");
    if(button){
      if(button.dataset.entry==="search")inspectSearch(shownSearchRows.find(row=>row.id===button.dataset.id));
      e.preventDefault();pickedKey=entryKey(button);markSelection();editEntry(button).catch(errorDialog);return;
    }
  }
  if(e.ctrlKey&&e.key.toLowerCase()==="k"&&!$("#dialog").open){e.preventDefault();if(view==="review")$("#search")?.focus();else{view="search";render();$("#external-query").focus();}}
  if(e.key==="Enter"&&e.target.matches("tr[data-file]")){e.preventDefault();detail(+e.target.dataset.file).catch(errorDialog);}
  if(e.key==="Enter"&&e.target.id==="value"&&e.target.tagName==="INPUT"){e.preventDefault();action("submitDialog").catch(errorDialog);}
  if(e.key==="Escape"&&!$("#dialog").open&&detailOpen){e.preventDefault();closeDetail();}
  if(e.key==="Tab"&&compactDetails.matches&&detailOpen&&!$("#dialog").open){
    const focusable=[...$("#file-inspector").querySelectorAll('button:not(:disabled),input,select,summary,[tabindex="0"]')];
    const first=focusable[0],last=focusable.at(-1);
    if(e.shiftKey&&(e.target===first||e.target===$("#file-inspector"))){e.preventDefault();last?.focus();}
    else if(!e.shiftKey&&e.target===last){e.preventDefault();first?.focus();}
  }
});
$("#group-search").oninput=e=>{groupQuery=e.target.value;nav();};
compactDetails.addEventListener("change",syncInspector);
window.desktop.status(message=>{
  if(message&&typeof message==="object"&&message.toast){toast(message.toast);return;}
  if(aiPackBusy&&typeof message==="string"){const note=$("#note-semantic");if(note)note.textContent=message;return;}
  if(activeTask){
    if(typeof message==="string"){
      if(activeTask.mode==="scan")status(message,true);
      else toast(message);
    }else{
      updateTaskProgress(message);
    }
    return;
  }
  if(busy&&typeof message==="string")status(message,false);
});
$("#dialog").addEventListener("cancel",()=>{searchVersion++;dialogAction=null;currentRules=null;rulesConfirmClear=false;flushRulesChange();});
$("#external-query").oninput=liveSearch;
call("doubleClickTime").then(value=>{doubleClickMs=value;}).catch(()=>{});
render();
