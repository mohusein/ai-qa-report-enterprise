const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(file, suffix='') {
  const cells=[],effects=[];let cursor=0;
  const jsx=(type,props)=>({type,props});
  const hooks={useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old[j])){cells[i]=deps;effects.push(fn);}},useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});}};
  const scope={exports:{},Date,require(name){if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};return{};}};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file,'utf8')+suffix,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
  return {exports:scope.exports,render(fn,props){cursor=0;const tree=fn(props);while(effects.length)effects.shift()();return tree;}};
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

test('date validation accepts boundaries and leap days, rejects malformed, impossible and reversed ranges',()=>{
 const h=load('frontend/src/CallFilters.tsx'),validate=h.exports.validateDateRange;
 for(const [from,to] of [['',''],['1969-01-01','2100-01-01'],['2024-02-29','2024-02-29'],['','2026-09-01'],['2026-09-01','']])assert.equal(validate(from,to),'');
 for(const [from,to] of [['1968-12-31',''],['','2100-01-02'],['2026-02-29',''],['2026-02-30',''],['2026-13-01',''],['2026-9-1',''],['not-a-date',''],['2026-09-15','2026-09-01']])assert.notEqual(validate(from,to),'');
});
test('invalid drafts never change applied filters; correcting the other date applies the whole range',()=>{
 const h=load('frontend/src/CallFilters.tsx');const filters={...h.exports.emptyFilters,campaign:'DEBT',team:'TEAM5',date_from:'2026-09-01',date_to:'2026-09-14'};const changes=[];
 const props={filters,options,inline:true,setFilters:v=>changes.push(v)};
 const render=()=>h.render(h.exports.default,props);let tree=render();
 let dates=nodes(tree).filter(n=>n.type==='input'&&n.props.type==='date');
 dates[0].props.onChange({target:{value:'2026-09-15',validity:{badInput:false}}});tree=render();
 assert.equal(changes.length,0);assert.ok(nodes(tree).some(n=>n.props?.role==='alert'));
 dates=nodes(tree).filter(n=>n.type==='input'&&n.props.type==='date');
 assert.ok(dates.every(n=>n.props['aria-invalid']));assert.ok(dates.every(n=>n.props.min==='1969-01-01'&&n.props.max==='2100-01-01'));
 dates[1].props.onChange({target:{value:'2026-09-20',validity:{badInput:false}}});tree=render();
 assert.equal(changes.length,1);assert.deepEqual({...changes[0]},{...filters,date_from:'2026-09-15',date_to:'2026-09-20'});
 assert.ok(!nodes(tree).some(n=>n.props?.role==='alert'));
});
test('bounds and incomplete calendar input stay local; discard and reset recover even with no applied filters',()=>{
 const h=load('frontend/src/CallFilters.tsx');let changes=0;const props={filters:h.exports.emptyFilters,options,inline:true,setFilters:()=>changes++};
 const render=()=>h.render(h.exports.default,props);let tree=render();
 for(const target of [{value:'2100-01-02',validity:{badInput:false}},{value:'',validity:{badInput:true}}]){
 nodes(tree).find(n=>n.type==='input'&&n.props.type==='date').props.onChange({target});tree=render();
 assert.equal(changes,0);assert.ok(nodes(tree).some(n=>n.props?.role==='alert'));
 nodes(tree).find(n=>n.type==='button'&&n.props.children==='discard date edits').props.onClick();tree=render();
 assert.ok(!nodes(tree).some(n=>n.props?.role==='alert'));
 }
 nodes(tree).find(n=>n.type==='input'&&n.props.type==='date').props.onChange({target:{value:'1900-02-29'}});tree=render();
 const reset=nodes(tree).find(n=>n.type==='button'&&n.props.children==='Reset all filters');assert.equal(reset.props.disabled,false);reset.props.onClick();tree=render();
 assert.equal(changes,1);assert.ok(!nodes(tree).some(n=>n.props?.role==='alert'));
});

test('opening defaults to the browser local calendar day while clear defaults keep historical access',()=>{
 const h=load('frontend/src/CallFilters.tsx');
 for(const hour of [0,23]){
 const now=new Date(2026,9,21,hour,59),filters=h.exports.initialFilters(now);
 assert.equal(filters.date_from,'2026-10-21');assert.equal(filters.date_to,'2026-10-21');assert.equal(filters.campaign,'all');
 }
 const jan=h.exports.initialFilters(new Date(2027,0,1,0,1));assert.equal(jan.date_from,'2027-01-01');
 assert.equal(h.exports.emptyFilters.date_from,'1969-01-01');assert.equal(h.exports.emptyFilters.date_to,'2100-01-01');
});

test('an incomplete date still blocks application when the other date is edited',()=>{
 const h=load('frontend/src/CallFilters.tsx');let changes=0;const props={filters:h.exports.emptyFilters,options,inline:true,setFilters:()=>changes++};
 const render=()=>h.render(h.exports.default,props);let tree=render();
 const dates=()=>nodes(tree).filter(n=>n.type==='input'&&n.props.type==='date');
 dates()[0].props.onChange({target:{value:'',validity:{badInput:true}}});tree=render();
 dates()[1].props.onChange({target:{value:'2026-09-14',validity:{badInput:false}}});tree=render();
 assert.equal(changes,0);assert.ok(nodes(tree).some(n=>n.props?.role==='alert'));
 dates()[0].props.onChange({target:{value:'2026-09-01',validity:{badInput:false}}});tree=render();
 assert.equal(changes,1);assert.ok(!nodes(tree).some(n=>n.props?.role==='alert'));
});

test('shared active QA requests scope all and retired selections to supported Blue without changing saved filters',()=>{
 const h=load('frontend/src/CallFilters.tsx');
 for(const dialer of ['all','vicidial_blue','vicidial_red','vicidial_green']){
 const filters={...h.exports.emptyFilters,dialer,campaign:'DEBT',team:'TEAM5',date_from:'2026-09-01',q:'3120721'};
 const before=JSON.stringify(filters),scoped=h.exports.activeQaFilters(filters);
 assert.equal(scoped.dialer,'vicidial_blue');assert.equal(scoped.campaign,filters.campaign);assert.equal(scoped.team,filters.team);assert.equal(scoped.q,filters.q);assert.equal(scoped.date_from,filters.date_from);assert.equal(JSON.stringify(filters),before);
 }
 const tree=h.render(h.exports.default,{filters:h.exports.emptyFilters,options,inline:true,setFilters(){}});
 assert.ok(nodes(tree).some(n=>n.type==='option'&&n.props.children==='All supported dialers'));
});


test('legacy retired dialer is normalized without losing client or dates',()=>{
 const h=load('frontend/src/CallFilters.tsx');const changes=[];
 const filters={...h.exports.emptyFilters,dialer:'vicidial_red',client:'Client A',campaign:'DEBT',team:'TEAM5',date_from:'2026-09-01',date_to:'2026-09-14'};
 const tree=h.render(h.exports.default,{filters,options,setFilters:value=>changes.push(value)});
 const dialer=nodes(tree).find(n=>n.type==='label'&&n.props.children[0].props.children==='Dialer');
 const select=nodes(dialer).find(n=>n.type==='select');
 assert.equal(select.props.value,'all');assert.ok(!nodes(select).some(n=>n.type==='option'&&n.props.value==='vicidial_red'));
 assert.equal(changes.length,1);assert.deepEqual({...changes[0]},{...filters,dialer:'all'});
 select.props.onChange({target:{value:'vicidial_blue'}});
 assert.deepEqual({...changes.at(-1)},{...filters,dialer:'vicidial_blue'});
 assert.equal(h.exports.activeQaFilters(changes.at(-1)).dialer,'vicidial_blue');
});
test('supported dialer state is stable and malformed changes cannot re-enable retired sources',()=>{
 const h=load('frontend/src/CallFilters.tsx');const filters={...h.exports.emptyFilters,client:'Client A'};let changed;
 const tree=h.render(h.exports.default,{filters,options,setFilters:value=>changed=value});
 assert.equal(changed,undefined);
 const dialer=nodes(tree).find(n=>n.type==='label'&&n.props.children[0].props.children==='Dialer');
 nodes(dialer).find(n=>n.type==='select').props.onChange({target:{value:'vicidial_green'}});
 assert.deepEqual({...changed},{...filters,dialer:'all'});
});

test('human-review shortcut narrows the shared request filters and preserves every other selection',()=>{
 const h=load('frontend/src/CallFilters.tsx');let changed;
 const filters={...h.exports.emptyFilters,dialer:'vicidial_blue',client:'Client A',campaign:'DEBT',team:'TEAM5',agent:'Agent A',q:'123',date_from:'2026-09-01',date_to:'2026-09-14',result:'FAIL'};
 let tree=h.render(h.exports.ReviewQueueShortcut,{filters,setFilters:v=>changed=v});
 let button=nodes(tree).find(n=>n.type==='button');assert.equal(button.props['aria-pressed'],false);button.props.onClick();
 assert.deepEqual({...changed},{...filters,result:'REVIEW_REQUIRED'});
 tree=h.render(h.exports.ReviewQueueShortcut,{filters:changed,setFilters:v=>changed=v});
 button=nodes(tree).find(n=>n.type==='button');assert.equal(button.props['aria-pressed'],true);button.props.onClick();
 assert.deepEqual({...changed},{...filters,result:'all'});
});
