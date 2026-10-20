const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync(require('node:path').join(__dirname,'../frontend/src/ScoreReview.tsx'),'utf8');
const code = ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const flush = () => new Promise(resolve=>setImmediate(resolve));
function harness(server = { current: {agent_name:'Example agent',original_score:62,previous_score:62,final_score:62,revision:0,history:[]} }) {
  const cells=[],effects=[],calls=[];let index=0,saved=0;
  let current=server.current;
  const hooks={useState(value){const i=index++;if(!(i in cells))cells[i]=value;return[cells[i],value=>{cells[i]=typeof value==='function'?value(cells[i]):value;}];},useRef(value){const i=index++;return cells[i]||(cells[i]={current:value});},useEffect(effect,deps){const i=index++;if(!cells[i]){cells[i]=deps;effects.push(effect);}}};
  const api=async(url,options={})=>{calls.push({url,options});if(options.method==='POST'){const body=JSON.parse(options.body);current={...current,previous_score:current.final_score,final_score:body.score,revision:1,history:[{revision:1,previous_score:62,revised_score:body.score,reason:body.reason,changed_at:'2026-10-20T12:00:00Z'}]};server.current=current;}return current;};
  const context={exports:{},require:name=>name==='react'?hooks:name==='./api'?{api}:name==='react/jsx-runtime'?{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})}:{},AbortController};
  vm.runInNewContext(code,context);
  const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
  const render=()=>{index=0;const tree=context.exports.default({evaluationId:1,onSaved:()=>saved++});while(effects.length)effects.shift()();return tree;};
  render();return{calls,nodes,render,server,get saved(){return saved;},async ready(){await flush();return render();}};
}

test('score override saves without credential fields and displays before/after',async()=>{
  const h=harness();let tree=await h.ready();
  assert.equal(h.nodes(tree).filter(n=>n.props?.type==='password').length,0);
  h.nodes(tree).find(n=>n.props?.id==='overall-score').props.onChange({target:{value:'85'}});
  h.nodes(tree).find(n=>n.props?.id==='overall-score-reason').props.onChange({target:{value:'Evidence checked'}});
  tree=h.render();await h.nodes(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
  tree=h.render();const request=h.calls.find(c=>c.options.method==='POST');
  assert.deepEqual(JSON.parse(request.options.body),{score:85,reason:'Evidence checked',revision:0});
  assert.match(JSON.stringify(tree),/62%/);assert.match(JSON.stringify(tree),/85%/);assert.equal(h.saved,1);
});

test('saved score and change history survive closing and reopening the editor',async()=>{
  const h=harness();let tree=await h.ready();
  h.nodes(tree).find(n=>n.props?.id==='overall-score').props.onChange({target:{value:'85'}});
  h.nodes(tree).find(n=>n.props?.id==='overall-score-reason').props.onChange({target:{value:'Reviewed evidence'}});
  tree=h.render();await h.nodes(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
  assert.match(JSON.stringify(h.render()),/Score saved/);
  const reopened=harness(h.server);tree=await reopened.ready();
  assert.equal(reopened.nodes(tree).find(n=>n.props?.id==='overall-score').props.value,'85');
  assert.match(JSON.stringify(tree),/62%/);
  assert.match(JSON.stringify(tree),/85%/);
  assert.match(JSON.stringify(tree),/Reviewed evidence/);
  assert.equal(reopened.calls.filter(c=>c.options.method==='POST').length,0);
});


for(const [entered,expected] of [['101','100'],['100.01','100'],['999999','100'],['-1','0'],['99.5','99.5'],['',''],['1e309','']])test(`score input clamps ${entered} to ${expected}`,async()=>{
 const h=harness();const tree=await h.ready();h.nodes(tree).find(n=>n.props?.id==='overall-score').props.onChange({target:{value:entered}});
 assert.equal(h.nodes(h.render()).find(n=>n.props?.id==='overall-score').props.value,expected);
 assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);
});
test('entering above 100 submits at most 100 after an explicit save',async()=>{
 const h=harness();let tree=await h.ready();h.nodes(tree).find(n=>n.props?.id==='overall-score').props.onChange({target:{value:'125'}});
 h.nodes(tree).find(n=>n.props?.id==='overall-score-reason').props.onChange({target:{value:'Evidence checked'}});
 tree=h.render();await h.nodes(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
 const request=h.calls.find(c=>c.options.method==='POST');assert.equal(JSON.parse(request.options.body).score,100);
});
test('unchanged manual score explains the rejected save inside the form',async()=>{
 const h=harness();let tree=await h.ready();await h.nodes(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
 tree=h.render();const form=h.nodes(tree).find(n=>n.type==='form');assert.match(JSON.stringify(form),/different from the current score/);
 assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);
});
test('missing manual reason is visible beside Save and never silently ignored',async()=>{
 const h=harness();let tree=await h.ready();h.nodes(tree).find(n=>n.props?.id==='overall-score').props.onChange({target:{value:'80'}});
 tree=h.render();await h.nodes(tree).find(n=>n.type==='form').props.onSubmit({preventDefault(){}});
 const form=h.nodes(h.render()).find(n=>n.type==='form');assert.match(JSON.stringify(form),/Explain why/);
 assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);
});
