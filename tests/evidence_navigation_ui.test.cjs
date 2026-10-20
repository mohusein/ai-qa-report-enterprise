const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync('frontend/src/App.tsx','utf8')+'\nexports.Drawer = Drawer;';
const code = ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function harness({reduced=false,failed=false}={}) {
  const cells=[],effects=[],actions=[],requests=[];let cursor=0,id=7;
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old.deps[j])){old?.cleanup?.();cells[i]={deps};effects.push(()=>cells[i].cleanup=fn());}}};
  const jsx=(type,props)=>({type,props});
  const scope={exports:{},AbortController,window:{matchMedia:()=>({matches:reduced})},require(name){
    if(name==='react')return hooks;
    if(name==='react/jsx-runtime')return {jsx,jsxs:jsx};
    if(name==='./api')return {transcriptUrl:id=>'/transcript/'+id,audioUrl:()=>'/audio',api:async(url,options)=>{requests.push({url,options});if(failed)throw Error('Unavailable');return url.endsWith('/segments')?{items:[]}:{grading_json:'{"criteria":[]}',recordings:[]};}};
    return {};
  }};
  vm.runInNewContext(code,scope);
  const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
  const render=()=>{cursor=0;const tree=scope.exports.Drawer({id,canReview:false,onReviewed(){},close(){}});for(const node of nodes(tree)){if(node.props?.ref&&node.props.role==='region')node.props.ref.current={focus:opts=>actions.push({action:'focus',opts,id:node.props.id}),scrollIntoView:opts=>actions.push({action:'scroll',opts,id:node.props.id})};}while(effects.length)effects.shift()();return tree;};
  render();return{render,nodes,actions,requests,setId(value){id=value;render();},async ready(){await new Promise(setImmediate);return render();}};
}
for(const reduced of [false,true])test(`Inspect Evidence scrolls and focuses the loaded panel (reduced motion=${reduced})`,async()=>{
  const h=harness({reduced});const tree=await h.ready();const button=h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Inspect Evidence');
  assert.ok(button);assert.equal(button.props.type,'button');assert.equal(button.props['aria-controls'],'evaluation-evidence-7');
  assert.equal(h.actions.length,0,'Loading alone must not move the viewport');button.props.onClick();
  assert.equal(h.actions[0].action,'focus');assert.equal(h.actions[0].opts.preventScroll,true);
  assert.equal(h.actions[1].action,'scroll');assert.equal(h.actions[1].opts.behavior,reduced?'auto':'smooth');assert.equal(h.actions[1].opts.block,'start');
  assert.equal(h.actions[1].id,'evaluation-evidence-7');
  const panel=h.nodes(tree).find(n=>n.props?.id===button.props['aria-controls']);
  assert.equal(panel.props.tabIndex,-1);assert.equal(panel.props['aria-labelledby'],'evaluation-evidence-heading-7');
  assert.ok(h.requests.every(r=>!r.options.method),'Inspecting evidence must not write or regrade');
});
test('evidence target follows the selected evaluation',async()=>{
  const h=harness();await h.ready();h.setId(8);const tree=await h.ready();
  const button=h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Inspect Evidence');button.props.onClick();
  assert.equal(button.props['aria-controls'],'evaluation-evidence-8');assert.equal(h.actions[1].id,'evaluation-evidence-8');
});
test('failed loads do not expose an evidence button with no panel',async()=>{
  const h=harness({failed:true});const tree=await h.ready();
  assert.equal(h.nodes(tree).filter(n=>n.type==='button'&&n.props.children==='Inspect Evidence').length,0);
});
