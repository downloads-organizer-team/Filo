"use strict";
// Regression tests for:
// 1. Clicking "파일 이동" (moveSelected) always opens the confirmation preview with only checked files
//    and never jumps straight to execute.
// 2. Completing executePlan (move or undo) clears stale review state, switches to search view with
//    a guidance banner, shows the result dialog, and never launches an automatic background scan.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const html=fs.readFileSync("desktop/index.html","utf8");
const renderer=fs.readFileSync("desktop/renderer.js","utf8");

assert.ok(!html.includes('id="organize"'),"separate #organize preview button should be removed");
assert.ok(html.includes('id="move-selected"'),"#move-selected primary button should exist");
assert.ok(html.includes('id="search-banner"'),"#search-banner guidance element should exist");

function fn(name){
  const match=renderer.match(new RegExp("(?:async )?function "+name+"\\([^]*?\\n}"));
  if(!match)throw new Error("missing function: "+name);
  return match[0];
}

const context=vm.createContext({});
vm.runInContext(`
const calls=[];
let scanCalls=0,renderCalls=0,previewDialogs=[],resultDialogs=[],toasts=[];
let data={generation:"g1",files:[{id:1,name:"a.pdf",group:"gA"},{id:2,name:"b.pdf",group:"gA"},{id:3,name:"c.pdf",group:"gA"},{id:4,name:"d.pdf",group:"gB"}],groups:[{id:"gA",kind:"task"},{id:"gB",kind:"task"}]};
let groups=new Map(data.groups.map(g=>[g.id,g])),files=new Map(data.files.map(f=>[f.id,f]));
let folderBranches=new Map([["gA","gA"],["gB","gB"]]);
let originalLayout=new Map([[1,{mode:"new"}],[2,{mode:"new"}],[3,{mode:"new"}],[4,{mode:"new"}]]);
let layout=new Map(originalLayout),layoutKey="k",layoutReady=true;
let selected=new Set([1,2,3]),expanded=new Set(["gA"]);
let view="review",scope="gA",query="",groupQuery="",tierFilter="all",reviewIcons={};
let activeId=1,detailInfo={note:"x"},detailVersion=1,detailOpen=true,relatedRows=[],relatedBusy=false,relatedError="";
let busy=false,searchBanner="",retryOnReturn=false,options={folderMode:"reuse"};
const dom={
  "#move-selected":{disabled:false},
  "#search-banner":{hidden:true},
  "#search-banner-text":{textContent:""},
  "#external-query":{value:""},
  "#status-label":{textContent:""},
  "#dialog":{open:false},
};
const $=sel=>dom[sel]||null;
function close(){dom["#dialog"].open=false;}
function setBusy(v){busy=v;}
function beginTask(mode,label,phase){return {taskId:"t1",mode,label,phase,cancelling:false};}
function endTask(){}
function renderTaskTime(){}
function toast(msg){toasts.push(msg);}
function errorDialog(e){throw e;}
function render(){renderCalls++;syncSearchBanner();}
function liveSearch(){}
function showPreviewDialog(kind,result,args){previewDialogs.push({kind,result,args});}
function showExecutionResultDialog(report){resultDialogs.push(report);dom["#dialog"].open=true;}
async function scan(){scanCalls++;}
async function call(name,args){
  calls.push({name,args});
  if(name==="preview")return {token:"tok-1",rows:args.files.map(id=>({name:"f"+id,source:"s",target:"t",skip:"",action:"move"}))};
  if(name==="execute")return {kind:"organize",cancelled:false,summary:{moved:3,folders:1,trashed:0,deleted:0,rolledBack:0,notAttempted:0,skipped:0,rollbackFailed:0}};
  throw new Error("unexpected call: "+name);
}
${fn("syncSearchBanner")}
${fn("clearReviewState")}
${fn("fileTier")}
${fn("visibleFiles")}
${fn("moveCandidates")}
${fn("preview")}
${fn("executePlan")}
${fn("action")}
`,context);

async function run(){
  // 1. Clicking moveSelected previews ONLY checked files (1,2,3; excluding unchecked 4) and never calls execute.
  await vm.runInContext('action("moveSelected")',context);
  const calls1=JSON.parse(vm.runInContext('JSON.stringify(calls)',context));
  assert.equal(calls1.length,1);
  assert.equal(calls1[0].name,"preview");
  assert.deepEqual(calls1[0].args.files,[1,2,3]);
  assert.equal(vm.runInContext('previewDialogs.length',context),1);
  assert.equal(vm.runInContext('scanCalls',context),0);

  // 2. Executing the confirmed plan clears review state, moves to search with banner, shows result dialog, and does NOT auto-rescan.
  await vm.runInContext('executePlan("tok-1","move")',context);
  assert.equal(vm.runInContext('scanCalls',context),0,"must not trigger automatic background scan after move");
  assert.equal(vm.runInContext('data',context),null,"stale scan data must be cleared");
  assert.equal(vm.runInContext('view',context),"search","should return to search view");
  assert.ok(vm.runInContext('searchBanner',context).includes("파일 정리하기"),"guidance banner should mention 파일 정리하기");
  assert.equal(vm.runInContext('dom["#search-banner"].hidden',context),false);
  assert.equal(vm.runInContext('resultDialogs.length',context),1);

  // 3. Undo also resets to search with undo notice and triggers zero auto-scans.
  vm.runInContext('data={generation:"g2",files:[],groups:[]};view="review";searchBanner="";',context);
  await vm.runInContext('executePlan("tok-2","undo")',context);
  assert.equal(vm.runInContext('scanCalls',context),0,"must not trigger automatic background scan after undo");
  assert.equal(vm.runInContext('view',context),"search");
  assert.ok(vm.runInContext('searchBanner',context).includes("복원"));

  // 4. Dismissing banner hides it cleanly.
  await vm.runInContext('action("dismissBanner")',context);
  assert.equal(vm.runInContext('dom["#search-banner"].hidden',context),true);

  console.log("Renderer move-flow regression passed");
}

run().catch(err=>{console.error(err);process.exit(1);});
