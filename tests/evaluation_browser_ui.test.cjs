const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(file, suffix='') {
  const cells=[];let cursor=0;
  const jsx=(type,props)=>({type,props});
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});}};
  const scope={exports:{},Date,require(name){if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};return{};}};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file,'utf8')+suffix,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
  return {exports:scope.exports,render(fn,props){cursor=0;return fn(props);}};
}
const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];

const longReason='Speaker attribution is unresolved; reviewed evidence is required. '.repeat(8);
const call={evaluation_id:42,lead_id:'123',agent_name:'Agent A',campaign_id:'DEBT',client:'Client A',user_group:'TEAM5',call_timestamp:'2026-09-01T12:00:00Z',final_result:'REVIEW_REQUIRED',overall_status:'PASS',review_reason:longReason};
const text=tree=>nodes(tree).flatMap(n=>{const c=n.props?.children;return typeof c==='string'||typeof c==='number'?[String(c)]:Array.isArray(c)?c.filter(x=>typeof x==='string'||typeof x==='number').map(String):[]}).join(' ');
test('cards retain saved grade, complete findings and direct evaluation action',()=>{
 const h=load('frontend/src/EvaluationBrowser.tsx');let opened;
 const tree=h.render(h.exports.default,{items:[call],state:'ready',onOpen:id=>opened=id,onRefresh(){},badge:value=>({type:'saved-grade',props:{children:value}})});
 assert.equal(nodes(tree).find(n=>n.type==='saved-grade').props.children,'REVIEW_REQUIRED');
 assert.ok(nodes(tree).some(n=>n.type==='details'));assert.ok(nodes(tree).some(n=>n.type==='p'&&n.props.children===longReason));
 for(const label of ['Client','Campaign','Dialer','Team','Call date','Duration','Disposition','Calibration'])assert.ok(nodes(tree).some(n=>n.type==='dt'&&n.props.children===label));
 nodes(tree).find(n=>n.props?.['aria-label']==='Open evaluation 42 for lead 123').props.onClick();assert.equal(opened,42);
});
test('loading and failed requests hide stale cards and offer a retry',()=>{
 const h=load('frontend/src/EvaluationBrowser.tsx');let refreshed=0;
 for(const state of ['loading','error']){
 const tree=h.render(h.exports.default,{items:[call],state,onOpen(){},onRefresh(){refreshed++},badge(){}});
 assert.equal(nodes(tree).filter(n=>n.type==='article').length,0);
 const button=nodes(tree).find(n=>n.type==='button');assert.equal(button.props.disabled,state==='loading');
 if(state==='error'){button.props.onClick();assert.ok(nodes(tree).some(n=>n.props?.role==='alert'));}
 }assert.equal(refreshed,1);
});
test('empty and limited results describe loaded rows without claiming a total',()=>{
 const h=load('frontend/src/EvaluationBrowser.tsx');const props={state:'ready',onOpen(){},onRefresh(){},badge(){}};
 assert.match(text(h.render(h.exports.default,{...props,items:[]})),/No calls match these filters/);
 const tree=h.render(h.exports.default,{...props,items:Array.from({length:100},(_,i)=>({...call,evaluation_id:i}))});
 assert.match(text(tree),/First 100 matches/);assert.equal(nodes(tree).filter(n=>n.type==='article').length,100);
});

test("date-only metadata does not shift to the previous day",()=>{const h=load("frontend/src/EvaluationBrowser.tsx", "\nexport { callTime };");assert.equal(h.exports.callTime("2026-09-14"),new Date("2026-09-14T00:00:00").toLocaleDateString());});
