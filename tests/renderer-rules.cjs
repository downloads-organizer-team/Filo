"use strict";
// Exercise the real saved-rules dialog renderer helpers without Electron or a DOM.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const renderer=fs.readFileSync("desktop/renderer.js","utf8");
function fn(name){const match=renderer.match(new RegExp("(?:async )?function "+name+"\\([^]*?\\n}"));if(!match)throw new Error(name);return match[0];}
const context=vm.createContext({});
vm.runInContext(`
const calls=[];
let scanCalls=0,toasts=[],lastDialog=null;
let data={generation:1,files:[]},options={roots:["C:\\\\Downloads"]},busy=false,searchVersion=0,dialogAction=null;
let currentRules=null,rulesDirty=false,rulesConfirmClear=false;
const dialogEl={open:true,close(){this.open=false;}};
const $=sel=>sel==="#dialog"?dialogEl:null;
const esc=value=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icon=name=>'<i class="ph ph-'+name+'"></i>';
const btn=(action,label)=>'<button data-action="'+action+'">'+esc(label)+'</button>';
function toast(msg){toasts.push(msg);}
function errorDialog(e){throw e;}
function showDialog(title,description,body,footer){lastDialog={title,description,body,footer};dialogEl.open=true;}
async function scan(){scanCalls++;}
async function call(action,args){
  calls.push({action,args});
  if(action==="deleteRule"){
    return {deleted:true,rules:{placements:[],relations:[],groupNames:[],courseTitles:[],total:0}};
  }
  if(action==="clearRules"){
    return {cleared:3,rules:{placements:[],relations:[],groupNames:[],courseTitles:[],total:0}};
  }
  throw new Error("unexpected "+action);
}
${fn('flushRulesChange')}
${fn('close')}
${fn('renderRulesDialog')}
${fn('deleteRuleItem')}
${fn('clearAllRules')}
`,context);

async function run(){
  const sample={
    placements:[{uid:"u1",name:'<script>bad.pdf',path:'C:\\Downloads\\<script>bad.pdf',gid:"g1",groupTitle:'"Project"',active:true}],
    relations:[{a:"u1",b:"u2",kind:"cannot",nameA:"a.pdf",nameB:"b.pdf",pathA:"",pathB:"",active:true}],
    groupNames:[{gid:"g1",title:'"Project"',memberCount:1,active:true}],
    courseTitles:[{scope:"lms:101",title:"네트워크"}],
    total:4,
  };
  vm.runInContext(`renderRulesDialog(${JSON.stringify(sample)})`,context);
  const dialog=vm.runInContext('lastDialog',context);
  assert.ok(!dialog.body.includes("<script>"));
  assert.ok(dialog.body.includes("&lt;script&gt;bad.pdf"));
  assert.ok(dialog.footer.includes('data-action="clearRulesAsk"'));

  // Closing without any modification must not rescan.
  vm.runInContext('close()',context);
  assert.equal(vm.runInContext('scanCalls',context),0);

  // Deleting a placement sends exact payload and rescans once on close.
  vm.runInContext(`renderRulesDialog(${JSON.stringify(sample)})`,context);
  await vm.runInContext('deleteRuleItem("placement",0,{disabled:false})',context);
  const firstCall=JSON.parse(vm.runInContext('JSON.stringify(calls[0])',context));
  assert.deepEqual(firstCall,{action:"deleteRule",args:{kind:"placement",uid:"u1"}});
  assert.equal(vm.runInContext('rulesDirty',context),true);
  assert.equal(vm.runInContext('scanCalls',context),0);
  vm.runInContext('close()',context);
  assert.equal(vm.runInContext('scanCalls',context),1);
  assert.equal(vm.runInContext('rulesDirty',context),false);

  // Clear all rules when no scan is loaded does not trigger scan on close.
  vm.runInContext(`data=null;renderRulesDialog(${JSON.stringify(sample)})`,context);
  await vm.runInContext('clearAllRules()',context);
  assert.equal(vm.runInContext('rulesDirty',context),true);
  vm.runInContext('close()',context);
  assert.equal(vm.runInContext('scanCalls',context),1);
  assert.equal(vm.runInContext('rulesDirty',context),false);

  console.log("Renderer saved rules regression passed");
}

run().catch(err=>{console.error(err);process.exit(1);});
