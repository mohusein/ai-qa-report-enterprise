const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),ts=require('../frontend/node_modules/typescript');
const code=ts.transpileModule(fs.readFileSync('frontend/src/FailedCalls.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const flush=()=>new Promise(setImmediate);
function harness({writes=true,canReview=true,authentication=false}={}){
 const cells=[],effects=[],calls=[],timers=new Map();let cursor=0,next=0,refreshKey=0;
 const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old.deps[j])){old?.cleanup?.();cells[i]={deps};effects.push(()=>cells[i].cleanup=fn());}}};
 const scope={exports:{},AbortController,Error,FormData:class{constructor(form){this.form=form;}get(name){return this.form.fields[name];}},window:{setTimeout(fn){timers.set(++next,fn);return next;},clearTimeout(id){timers.delete(id);}},require(name){if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})};if(name==='./api')return{api(url,options={}){return new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}));}};return{};}};
 vm.runInNewContext(code,scope);
 const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
 const render=()=>{cursor=0;const tree=scope.exports.default({canReview,refreshKey,onOpen:id=>calls.push({opened:id})});while(effects.length)effects.shift()();return tree;};
 const listing={items:[{evaluation_id:7,processing_error:'Provider timeout'}],total:1,writes_enabled:writes,authentication_required:authentication,reason:writes?'':'Read-only service'};
 render();return{summary:scope.exports.failureSummary,render,nodes,calls,timers,listing,parentRefresh(){refreshKey++;return render();},button(tree,label){return nodes(tree).find(n=>n.type==='button'&&n.props.children===label);},async ready(){calls[0].resolve(listing);await flush();return render();},async resolve(index,value){calls[index].resolve(value);await flush();return render();},async reject(index){calls[index].reject(Error('Service unavailable'));await flush();return render();},tick(){const pending=[...timers.values()];timers.clear();pending.forEach(fn=>fn());},unmount(){cells.forEach(c=>c?.cleanup?.());}};
}
test('failed calls display real failure details and expose an explicit per-call action',async()=>{
 const h=harness(),tree=await h.ready();assert.match(JSON.stringify(tree),/Failed Calls/);assert.match(JSON.stringify(tree),/Provider timeout/);assert.equal(h.button(tree,'Regrade call').props.disabled,false);assert.equal(h.calls.length,1);
 h.button(tree,'Open call').props.onClick();assert.equal(h.calls[1].opened,7);
});
test('regrade is single-flight, scoped to one call, and reports processing then completion',async()=>{
 const h=harness(),tree=await h.ready(),button=h.button(tree,'Regrade call');button.props.onClick();button.props.onClick();assert.equal(h.calls.length,2);assert.equal(h.calls[1].url,'/api/v1/failed-calls/7/regrade');assert.equal(h.calls[1].options.method,'POST');
 let result=await h.resolve(1,{job_id:12,status:'queued'});assert.match(JSON.stringify(result),/Waiting for the worker/);assert.equal(h.button(result,'Regrade call').props.disabled,true);
 h.tick();assert.equal(h.calls[2].url,'/api/v1/failed-calls/7/regrade/12');result=await h.resolve(2,{status:'processing'});assert.match(JSON.stringify(result),/in progress/);
 h.tick();result=await h.resolve(3,{status:'completed',final_result:'PASS'});assert.match(JSON.stringify(result),/Regrade completed. Result: PASS/);assert.equal(h.timers.size,0);
});
for(const options of [{writes:false}])test(`unauthorized or read-only view cannot submit regrades ${JSON.stringify(options)}`,async()=>{
 const h=harness(options),tree=await h.ready();assert.equal(h.button(tree,'Regrade call').props.disabled,true);h.button(tree,'Regrade call').props.onClick();assert.equal(h.calls.length,1);
});
test('queue error is visible and the action recovers',async()=>{
 const h=harness();h.button(await h.ready(),'Regrade call').props.onClick();const tree=await h.reject(1);assert.match(JSON.stringify(tree),/Service unavailable/);assert.equal(h.button(tree,'Regrade call').props.disabled,false);
});
test('worker failure is reported without pretending the call passed',async()=>{
 const h=harness();h.button(await h.ready(),'Regrade call').props.onClick();await h.resolve(1,{job_id:12,status:'queued'});h.tick();const tree=await h.resolve(2,{status:'failed',error:'Model unavailable'});assert.match(JSON.stringify(tree),/Regrade failed: Model unavailable/);
});
test('unmount aborts progress and prevents further polling',async()=>{
 const h=harness();h.button(await h.ready(),'Regrade call').props.onClick();await h.resolve(1,{job_id:12,status:'queued'});h.tick();h.unmount();assert.equal(h.calls[2].options.signal.aborted,true);assert.equal(h.timers.size,0);
});
test('status errors retain the attempt and allow an explicit refresh',async()=>{
 const h=harness();h.button(await h.ready(),'Regrade call').props.onClick();await h.resolve(1,{job_id:12,status:'queued'});h.tick();let tree=await h.reject(2);assert.match(JSON.stringify(tree),/Regrade status unavailable/);h.button(tree,'Refresh').props.onClick();h.render();assert.equal(h.timers.size,1);
});


test('the internal portal button works without a reviewer login or form',async()=>{
 const h=harness({canReview:false,authentication:true});const tree=await h.ready();
 assert.equal(h.nodes(tree).filter(n=>n.type==='form'||(n.type==='input'&&n.props.type==='password')).length,0);
 assert.equal(h.button(tree,'Regrade call').props.disabled,false);
 h.button(tree,'Regrade call').props.onClick();
 assert.equal(h.calls[1].url,'/api/v1/failed-calls/7/regrade');
 assert.ok(h.calls.every(call=>!call.url?.includes('/auth/')));
 const queued=await h.resolve(1,{job_id:12,status:'queued'});assert.match(JSON.stringify(queued),/Waiting for the worker/);
});


test('reported error summaries distinguish credit exhaustion from rate limits and preserve uncertainty',()=>{
 const h=harness();
 assert.equal(h.summary('RateLimitError 429 insufficient_quota credit_balance_exhausted').category,'Provider credits');
 assert.equal(h.summary('RateLimitError 429').category,'Provider limit');
 assert.equal(h.summary('CalledProcessError: transcription processing failed').category,'Transcription');
 assert.equal(h.summary('speaker_role_validation_required').category,'Speaker validation');
 assert.equal(h.summary('Unexpected unknown failure').category,'Processing');
});
test('technical disclosures preserve every error source and absent metadata stays explicit',async()=>{
 const h=harness();h.listing.items[0]={evaluation_id:7,processing_error:'Original audio error',regrade_error:'Older retry error',retry_error:'Latest provider error',call_date:'bad-date'};
 const tree=await h.ready(),text=JSON.stringify(tree);
 for(const value of ['Original audio error','Older retry error','Latest provider error','Date unavailable','Unknown agent','No attempt recorded'])assert.ok(text.includes(value),value);
 assert.equal(h.nodes(tree).filter(n=>n.type==='details').length,1);
 assert.equal(h.nodes(tree).find(n=>n.type==='details').props.open,undefined);
 assert.equal(h.calls.length,1);
});


test('page filters combine error category, retry state and trimmed search without requests or writes',async()=>{
 const h=harness();h.listing.items=[
  {evaluation_id:7,agent_name:'Alex',processing_error:'RateLimitError 429',retry_status:'cancelled'},
  {evaluation_id:8,agent_name:'Blair',processing_error:'transcription failed',retry_status:'cancelled'},
  {evaluation_id:9,agent_name:'Alex',processing_error:'RateLimitError 429',retry_status:'failed'}
 ];h.listing.total=30;
 let tree=await h.ready();
 const field=id=>h.nodes(tree).find(n=>n.props?.id===id);
 field('failure-search').props.onChange({target:{value:'  ALEX  '}});
 field('failure-category').props.onChange({target:{value:'Provider limit'}});
 field('failure-retry').props.onChange({target:{value:'cancelled'}});
 tree=h.render();
 assert.equal(h.nodes(tree).filter(n=>n.type==='article').length,1);
 h.button(tree,'Open call').props.onClick();assert.equal(h.calls.pop().opened,7);
 assert.equal(h.calls.length,1);
 h.button(tree,'Clear filters').props.onClick();tree=h.render();
 assert.equal(h.nodes(tree).filter(n=>n.type==='article').length,3);
 assert.equal(h.calls.length,1);
});
test('empty page filter result can recover without altering the queue or retry protections',async()=>{
 const h=harness({writes:false});let tree=await h.ready();
 h.nodes(tree).find(n=>n.props?.id==='failure-search').props.onChange({target:{value:'no matching call'}});
 tree=h.render();assert.match(JSON.stringify(tree),/No calls match these page filters/);
 h.button(tree,'Show all calls on this page').props.onClick();tree=h.render();
 assert.equal(h.nodes(tree).filter(n=>n.type==='article').length,1);
 assert.equal(h.button(tree,'Regrade call').props.disabled,true);assert.equal(h.calls.length,1);
});

test('manual score refresh updates the list while keeping the active AI attempt',async()=>{
 const h=harness();let tree=await h.ready();h.button(tree,'Regrade call').props.onClick();await h.resolve(1,{job_id:12,status:'queued'});
 h.parentRefresh();tree=await h.resolve(2,{...h.listing,items:[{...h.listing.items[0],qa_score:85}]});
 assert.match(JSON.stringify(tree),/Current score:.*85%/);assert.match(JSON.stringify(tree),/Waiting for the worker/);assert.equal(h.timers.size,1);
});

test('ringing-only completion shows a clear no-score outcome and stops polling',async()=>{
 const h=harness();h.button(await h.ready(),'Regrade call').props.onClick();
 await h.resolve(1,{job_id:12,status:'queued'});h.tick();
 const tree=await h.resolve(2,{status:'completed',final_result:'NON_GRADABLE',non_gradable_reason_detail:'Ringing only; no conversation was transcribed. No AI grade was assigned.'});
 assert.match(JSON.stringify(tree),/Not gradable.*Ringing only/);
 assert.doesNotMatch(JSON.stringify(tree),/Regrade failed/);
 assert.equal(h.timers.size,0);
});

test('empty transcription offers an explicit human ringing-only confirmation',async()=>{
 const h=harness();h.listing.items[0].regrade_error='EmptyTranscriptionError: no speech';
 const tree=await h.ready();assert.match(JSON.stringify(tree),/If you listened and heard only ringing/);
 h.button(tree,'Mark ringing only').props.onClick();
 assert.equal(h.calls[1].url,'/api/v1/failed-calls/7/regrade?ringing_only_confirmed=true');
 assert.equal(h.calls[1].options.method,'POST');
});
