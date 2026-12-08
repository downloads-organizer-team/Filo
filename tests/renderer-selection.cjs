"use strict";
// Exercise the real renderer selection functions without Electron or a DOM.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const renderer=fs.readFileSync("desktop/renderer.js","utf8");
function fn(name){const match=renderer.match(new RegExp("(?:async )?function "+name+"\\([^]*?\\n}"));if(!match)throw new Error(name);return match[0];}
const context=vm.createContext({});
vm.runInContext(`
let sourceFilter="kakao",selected=new Set([1,2,3]),sourceSelected=new Set(),activeId=1,query="";
let data={generation:1,files:[1,2,3,4,5].map(id=>({id,name:"photo"+id+".jpg",path:"C:\\\\Photos\\\\photo"+id+".jpg",sourceKind:"kakaotalk",group:id<=3?"gps":null}))};
let groups=new Map(),files=new Map(),expanded=new Set(),folderBranches=new Map(),originalLayout=new Map(),options={roots:["C:\\\\Photos"]};
let view="review",pickedKey="",layoutKey="",layoutReady=true;
${fn('reviewSelection')}
${fn('snapshotSelections')}
${fn('restoreSelections')}
${fn('visibleFiles')}
${fn('editableIds')}
${fn('moveCandidates')}
${fn('applyRename')}
`,context);
const evaluate=code=>JSON.parse(vm.runInContext(`JSON.stringify(${code})`,context));
assert.deepEqual(evaluate('editableIds()'),[]);
vm.runInContext('reviewSelection().add(4)',context);
assert.deepEqual(evaluate('editableIds()'),[4]);
assert.deepEqual(evaluate('moveCandidates().map(f=>f.id)'),[]);
vm.runInContext('sourceFilter="kakao-hold"',context);
assert.deepEqual(evaluate('editableIds()'),[4]);
vm.runInContext('sourceSelected.clear()',context);
assert.deepEqual(evaluate('editableIds()'),[]);
vm.runInContext('sourceFilter="all"',context);
assert.deepEqual(evaluate('moveCandidates().map(f=>f.id)'),[1,2,3]);
vm.runInContext('selected.clear();query="photo5"',context);
assert.deepEqual(evaluate('editableIds()'),[]);

async function testRenamePreservesSeparateSelections(){
  // Scenario 1: full list unchecked, KakaoTalk view checked; rename pending photo in KakaoTalk view.
  vm.runInContext(`
    query="";
    sourceFilter="kakao";
    selected=new Set();
    sourceSelected=new Set([1,2,3]);
    data={generation:1,layout:[],files:[1,2,3,4,5].map(id=>({id,name:"KakaoTalk_"+id+".jpg",path:"C:\\\\Photos\\\\KakaoTalk_"+id+".jpg",sourceKind:"kakaotalk",group:id<=3?"gps":null}))};
    function entryArgs(b){return {entry:b.dataset.entry,id:Number(b.dataset.id)};}
    function entryKey(b){return [b.dataset.entry,data.generation,b.dataset.id].join("/");}
    function renameSearchPaths(){}
    function render(){}
    async function call(action){
      if(action==="renameEntry"){
        return {refresh:true,old:"C:\\\\Photos\\\\KakaoTalk_4.jpg",path:"C:\\\\Photos\\\\KakaoTalk_4_note.jpg",roots:["C:\\\\Photos"]};
      }
      throw new Error("unexpected call "+action);
    }
    async function scan(){
      // Rescan assigns new IDs (+10) and resets filter/selection state like real scan().
      sourceFilter="all";
      sourceSelected.clear();
      data={generation:2,layout:[],files:[1,2,3,4,5].map(id=>({
        id:id+10,
        name:id===4?"KakaoTalk_4_note.jpg":"KakaoTalk_"+id+".jpg",
        path:id===4?"C:\\\\Photos\\\\KakaoTalk_4_note.jpg":"C:\\\\Photos\\\\KakaoTalk_"+id+".jpg",
        sourceKind:"kakaotalk",
        group:id<=3?"gps":null
      }))};
      selected=new Set([11,12,13]);
    }
  `,context);
  await vm.runInContext('applyRename({dataset:{entry:"file",id:"4"}},"KakaoTalk_4_note.jpg",{token:"t1"})',context);
  assert.deepEqual(evaluate('[...selected]'),[]);
  assert.deepEqual(evaluate('moveCandidates().map(f=>f.id)'),[]);
  assert.deepEqual(evaluate('[...sourceSelected]'),[11,12,13]);
  vm.runInContext('sourceFilter="kakao"',context);
  assert.deepEqual(evaluate('editableIds()'),[11,12,13]);

  // Scenario 2: full list checked, kakao-hold unchecked; rename pending photo in kakao-hold view.
  vm.runInContext(`
    sourceFilter="kakao-hold";
    selected=new Set([11,12,13]);
    sourceSelected=new Set();
    async function call(action){
      if(action==="renameEntry"){
        return {refresh:true,old:"C:\\\\Photos\\\\KakaoTalk_4_note.jpg",path:"C:\\\\Photos\\\\trip_note.jpg",roots:["C:\\\\Photos"]};
      }
      throw new Error("unexpected call "+action);
    }
    async function scan(){
      sourceFilter="all";
      sourceSelected.clear();
      data={generation:3,layout:[],files:[1,2,3,4,5].map(id=>({
        id:id+20,
        name:id===4?"trip_note.jpg":"KakaoTalk_"+id+".jpg",
        path:id===4?"C:\\\\Photos\\\\trip_note.jpg":"C:\\\\Photos\\\\KakaoTalk_"+id+".jpg",
        sourceKind:id===4?"":"kakaotalk",
        group:id<=3?"gps":null
      }))};
      selected=new Set([21,22,23]);
    }
  `,context);
  await vm.runInContext('applyRename({dataset:{entry:"file",id:"14"}},"trip_note.jpg",{token:"t2"})',context);
  assert.deepEqual(evaluate('[...selected]'),[21,22,23]);
  assert.deepEqual(evaluate('moveCandidates().map(f=>f.id)'),[21,22,23]);
  assert.deepEqual(evaluate('[...sourceSelected]'),[]);

  // Scenario 3: checked KakaoTalk file renamed out of kakaotalk source drops from sourceSelected only.
  vm.runInContext(`
    sourceFilter="kakao";
    selected=new Set([24]);
    sourceSelected=new Set([25]);
    async function call(action){
      if(action==="renameEntry"){
        return {refresh:true,old:"C:\\\\Photos\\\\KakaoTalk_5.jpg",path:"C:\\\\Photos\\\\family.jpg",roots:["C:\\\\Photos"]};
      }
      throw new Error("unexpected call "+action);
    }
    async function scan(){
      sourceFilter="all";
      sourceSelected.clear();
      data={generation:4,layout:[],files:[
        {id:34,name:"trip_note.jpg",path:"C:\\\\Photos\\\\trip_note.jpg",sourceKind:"",group:null},
        {id:35,name:"family.jpg",path:"C:\\\\Photos\\\\family.jpg",sourceKind:"",group:null}
      ]};
      selected=new Set();
    }
  `,context);
  await vm.runInContext('applyRename({dataset:{entry:"file",id:"25"}},"family.jpg",{token:"t3"})',context);
  assert.deepEqual(evaluate('[...selected]'),[34]);
  assert.deepEqual(evaluate('[...sourceSelected]'),[]);
}

testRenamePreservesSeparateSelections().then(()=>{
  console.log("Renderer source selection regression passed");
}).catch(err=>{
  console.error(err);
  process.exit(1);
});
