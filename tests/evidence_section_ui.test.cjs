const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const ts=require('../frontend/node_modules/typescript');
const code=ts.transpileModule(fs.readFileSync('frontend/src/App.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const filterScope={exports:{},require:()=>({})};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/CallFilters.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,filterScope);
function harness(){
  const cells=[],effects=[],requests=[];let cursor=0;
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=typeof initial==='function'?initial():initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old.deps[j])){old?.cleanup?.();cells[i]={deps};effects.push(()=>cells[i].cleanup=fn());}}};
  const jsx=(type,props,key)=>({type,props,key});
  const storage={getItem:()=>null,setItem(){}};
  const scope={exports:{},AbortController,URLSearchParams,localStorage:storage,window:{},require(name){
    if(name==='./CallFilters')return filterScope.exports;
    if(name==='react')return hooks;
    if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};
    if(name==='./api')return{api(url){requests.push(url);return url==='/api/v1/auth/me'?Promise.resolve({username:'viewer',can_review:false}):new Promise(()=>{});}};
    return{};
  }};
  vm.runInNewContext(code,scope);
  const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
  function render(){cursor=0;const tree=scope.exports.default();while(effects.length)effects.shift()();return tree;}
  const find=(tree,name)=>nodes(tree).find(n=>typeof n.type==='function'&&n.type.name===name);
  const navigate=page=>{find(render(),'Sidebar').props.setPage(page);return render();};
  const open=id=>{find(render(),'QaAssistant').props.onOpenEvaluation(id);return render();};
  render();return{render,nodes,find,navigate,open,requests,async ready(){await new Promise(setImmediate);return render();}};
}
for(const page of ['overview','evaluations','review','failed','reports','performance','analytics','calibrations','transfers','intake','regrade','settings']){
  test(`changing section to ${page} closes evidence and clears assistant call context`,async()=>{
    const h=harness();await h.ready();h.navigate(page==='overview'?'evaluations':'overview');
    let tree=h.open(7);assert.equal(h.find(tree,'Drawer').props.id,7);
    tree=h.navigate(page);assert.equal(h.find(tree,'Drawer'),undefined);
    assert.equal(h.find(tree,'QaAssistant').props.evaluationId,null);
    tree=h.navigate(page==='overview'?'evaluations':'overview');assert.equal(h.find(tree,'Drawer'),undefined,'returning must not reopen stale evidence');
  });
}
test('selecting the current section keeps its active recording',async()=>{
  const h=harness();await h.ready();h.navigate('evaluations');h.open(7);
  assert.equal(h.find(h.navigate('evaluations'),'Drawer').props.id,7);
});
test('switching recordings remounts the drawer to reset evidence and review state',async()=>{
  const h=harness();await h.ready();const first=h.find(h.open(7),'Drawer'),second=h.find(h.open(8),'Drawer');
  assert.equal(first.key,7);assert.equal(second.key,8);assert.notEqual(first.key,second.key);
});
test('settings shortcuts also clear the selected call',async()=>{
  const h=harness();await h.ready();h.navigate('settings');const tree=h.open(7);
  h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Dialer intake').props.onClick();
  assert.equal(h.find(h.render(),'Drawer'),undefined);assert.equal(h.find(h.render(),'Sidebar').props.page,'intake');
});

test('dashboard, options, call requests and assistant context share the supported Blue scope',async()=>{
 const h=harness();let tree=await h.ready();
 let shared=h.find(tree,'QaAssistant').props.filters;assert.equal(shared.dialer,'vicidial_blue');
 assert.equal(h.find(tree,'TopFilters'),undefined,'Overview has no sidebar filters');
 tree=h.navigate('evaluations');
 h.find(tree,'TopFilters').props.setFilters({...shared,dialer:'all',date_from:'1969-01-01',date_to:'2100-01-01'});tree=h.render();
 tree=h.navigate('evaluations');h.navigate('performance');
 const urls=h.requests.filter(url=>url.startsWith('/api/v1/dashboard?')||url.startsWith('/api/v1/dashboard/filter-options?')||url.startsWith('/api/v1/calls?'));
 for(const path of ['/api/v1/dashboard?','/api/v1/dashboard/filter-options?','/api/v1/calls?'])assert.ok(urls.some(url=>url.startsWith(path)));
 assert.ok(urls.every(url=>new URL(url,'http://local.test').searchParams.get('dialer')==='vicidial_blue'));
 assert.equal(h.find(h.render(),'QaAssistant').props.filters.dialer,'vicidial_blue');
});
