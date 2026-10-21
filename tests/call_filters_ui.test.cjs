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

const options={campaigns:['DEBT'],agents:['Agent A'],teams:['TEAM5'],results:['PASS','FAIL','REVIEW_REQUIRED'],clients:['Client A'],raw_dispositions:['XFER'],canonical_dispositions:['TRANSFERRED'],disposition_resolution_statuses:['RESOLVED']};
test('inline filters expose every labeled field and edit only that shared selection',()=>{
 const h=load('frontend/src/CallFilters.tsx');const defaults=h.exports.emptyFilters;let changed;
 const filters={...defaults,campaign:'DEBT',team:'TEAM5',q:'123'};
 const tree=h.render(h.exports.default,{filters,options,inline:true,setFilters:v=>changed=v});
 const labels=nodes(tree).filter(n=>n.type==='label');assert.equal(labels.length,12);
 const label=labels.find(n=>n.props.children[0].props.children==='Grade / Status');
 nodes(label).find(n=>n.type==='select').props.onChange({target:{value:'PASS'}});
 assert.deepEqual({...changed},{...filters,result:'PASS'});
 const dates=nodes(tree).filter(n=>n.type==='input'&&n.props.type==='date');
 assert.deepEqual(dates.map(n=>n.props.value),['','']);
 dates[0].props.onChange({target:{value:'2026-09-01'}});assert.equal(changed.date_from,'2026-09-01');assert.equal(changed.team,'TEAM5');
 dates[0].props.onChange({target:{value:''}});assert.equal(changed.date_from,defaults.date_from);
});
test('individual removal preserves other filters and reset restores all defaults',()=>{
 const h=load('frontend/src/CallFilters.tsx');const defaults=h.exports.emptyFilters;let changed;
 const filters={...defaults,date_from:'2026-09-01',campaign:'DEBT'};
 const tree=h.render(h.exports.default,{filters,options,inline:true,setFilters:v=>changed=v});
 nodes(tree).find(n=>n.props?.['aria-label']==='Remove Date from filter').props.onClick();
 assert.deepEqual({...changed},{...filters,date_from:defaults.date_from});
 nodes(tree).find(n=>n.type==='button'&&n.props.children==='Reset all filters').props.onClick();
 assert.deepEqual({...changed},{...defaults});
});
