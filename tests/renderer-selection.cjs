"use strict";
// Exercise the real renderer selection functions without Electron or a DOM.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const renderer=fs.readFileSync("desktop/renderer.js","utf8");
function fn(name){const match=renderer.match(new RegExp("function "+name+"\\([^]*?\\n}"));if(!match)throw new Error(name);return match[0];}
const context=vm.createContext({});
vm.runInContext(`
let sourceFilter="kakao",selected=new Set([1,2,3]),sourceSelected=new Set(),activeId=1,query="";
let data={files:[1,2,3,4,5].map(id=>({id,name:"photo"+id,sourceKind:"kakaotalk",group:id<=3?"gps":null}))};
${fn('reviewSelection')}
${fn('visibleFiles')}
${fn('editableIds')}
${fn('moveCandidates')}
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
console.log("Renderer source selection regression passed");
