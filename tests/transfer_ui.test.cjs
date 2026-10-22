const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync(require('node:path').join(__dirname, '../frontend/src/TransferQa.tsx'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const flush = () => new Promise(resolve => setImmediate(resolve));
function harness({ canReview = true, fail = false, missing = false, listFail = false, summaryFail = false, segments = [], recordings = [], backlog = {} } = {}) {
  const cells = [], effects = [], calls = []; let index = 0;
  const hooks = {
    useState(initial) { const i = index++; if (!(i in cells)) cells[i] = initial; return [cells[i], value => { cells[i] = typeof value === 'function' ? value(cells[i]) : value; }]; },
    useRef(initial) { const i = index++; if (!(i in cells)) cells[i] = { current: initial }; return cells[i]; },
    useEffect(effect, deps) { const i = index++; const old = cells[i]; if (!old || deps.some((d,j) => d !== old.deps[j])) { old?.cleanup?.(); const entry = { deps }; cells[i] = entry; effects.push(() => { entry.cleanup = effect(); }); } },
  };
  const jsx = (type, props) => ({ type, props });
  const api = async (url, options = {}) => {
    if(url.endsWith('/summary')) { if(summaryFail) throw Error('Summary unavailable'); return {pass_count:502,fail_count:28,total_candidates:3237,confirmed_xfer:3138,...backlog}; }
    calls.push({ url, options });
    if (url.startsWith('/api/v1/transfer-workspace/calls?') && listFail) throw Error('QA service unavailable');
    if (url.startsWith('/api/v1/transfer-workspace/calls?')) return { items: [{ evaluation_id: 7, agent_name: 'Alex', review_status: 'needs_review' }], total: 26 };
    if (url.endsWith('/transcript')) { if (missing) throw Error('Transcript missing'); return { text: 'Complete call transcript', segments }; }
    if (options.method === 'POST') { if (fail) throw Error('Model unavailable'); return { result: { summary: 'Customer reached specialist', overall_status: 'REVIEW_REQUIRED', score: null, criteria: [] } }; }
    return { evaluation_id: 7, recordings, qa_summary: 'Saved summary' };
  };
  const context = { exports: {}, AbortController, AbortSignal, URLSearchParams, Error, JSON,
    require(name) {
      if (name === './CriterionPoints') {
        const module = { exports: {}, require: dependency => dependency === 'react/jsx-runtime' ? { jsx, jsxs: jsx } : {} };
        vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/CriterionPoints.tsx', 'utf8'), { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, module);
        return module.exports;
      }
      if (name === 'react') return hooks;
      if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
      if (name === './api') return { api, audioUrl: id => `/audio/${id}`, transcriptUrl: id => `/transcript/${id}` };
      if (name.endsWith('.css')) return {};
      if (name === './RegradeHint') return { default: 'RegradeHint' };
      if (name === './TransferQaReport') return { default: 'TransferQaReport' };
      throw Error(name);
    },
  };
  vm.runInNewContext(code, context);
  const nodes = (tree, predicate) => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(n => nodes(n, predicate)) : [...(predicate(tree) ? [tree] : []), ...nodes(tree.props?.children, predicate)];
  const render = () => { index = 0; const tree = context.exports.default({ canReview }); while (effects.length) effects.shift()(); return tree; };
  const button = (tree, label) => nodes(tree, n => n.type === 'button' && n.props.children === label)[0];
  render();
  return { calls, render, nodes, button, async ready() { await flush(); return render(); }, async select() { let tree = await this.ready(); nodes(tree,n => n.props?.className?.startsWith('transfer-call '))[0].props.onClick(); render(); await flush(); return render(); } };
}

test('list uses transfer-only search and resets pagination', async () => {
  const h = harness(); let tree = await h.ready();
  assert.ok(h.calls[0].url.startsWith('/api/v1/transfer-workspace/calls?'));
  h.button(tree, 'Next').props.onClick(); h.render(); await flush(); tree = h.render();
  h.nodes(tree,n => n.type === 'input')[0].props.onChange({ target: { value: '3122694' } }); tree = h.render();
  h.nodes(tree,n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} }); h.render(); await flush();
  assert.ok(h.calls.at(-1).url.includes('lead_id=3122694'));
  assert.ok(h.calls.at(-1).url.includes('offset=0'));
});
test('call selection loads evaluation and complete transcript', async () => {
  const h = harness(), tree = await h.select();
  assert.ok(h.calls.some(c => c.url === '/api/v1/evaluations/7'));
  assert.ok(h.nodes(tree,n => n.type === 'pre' && n.props.children === 'Complete call transcript').length);
});
for (const [field,value,message] of [['lead_id','abc-123','digits only'],['agent','a'.repeat(101),'100 characters'],['campaign','debt\nva','control characters']]) {
  test(`${field} validation prevents a request and Clear all removes the error`, async () => {
    const h = harness(); let tree = await h.ready(); const before = h.calls.length;
    h.nodes(tree,n => n.type === 'input' && n.props.name === field)[0].props.onChange({target:{value}});
    tree=h.render(); h.nodes(tree,n=>n.type==='form')[0].props.onSubmit({preventDefault(){}}); tree=h.render(); await flush();
    assert.equal(h.calls.length,before);
    assert.ok(h.nodes(tree,n=>n.props?.role==='alert' && n.props.children.includes(message)).length);
    assert.equal(h.nodes(tree,n=>n.type==='input' && n.props.name===field)[0].props['aria-invalid'],true);
    h.button(tree,'Clear all').props.onClick(); tree=h.render();
    assert.equal(h.nodes(tree,n=>n.props?.className==='transfer-field-error').length,0);
    await flush();
  });
}
test('Call ID field is removed', async () => {
  const h=harness(),tree=await h.ready();
  assert.equal(h.nodes(tree,n=>n.type==='input' && n.props.name==='call_id').length,0);
});
test('transfer tooltips provide help without question-mark markers',async()=>{
  const h=harness(),tree=await h.ready();
  const hints=h.nodes(tree,n=>n.type==='RegradeHint');
  for(const label of ['Pass','Fail','Transfers','Call-bound transfer records','Lead ID','Agent','Campaign','Search','Clear all','Refresh calls','Previous page','Next page']) {
    const hint=hints.find(n=>n.props.label===label);
    assert.ok(hint,label);assert.equal(hint.props.marker,false);assert.ok(hint.props.text.length>20);
  }
});
test('page cards show authoritative transfer counts instead of search totals',async()=>{
  const h=harness(),tree=await h.ready();
  for(const [key,value] of Object.entries({pass_count:'502',fail_count:'28',total_candidates:'3,237',confirmed_xfer:'3,138'})) {
    assert.equal(h.nodes(tree,n=>n.props?.['data-transfer-count']===key)[0].props.children,value);
  }
});
for(const [label,view] of [['Passed calls','pass'],['Failed calls','fail'],['All transfers','transfers'],['Call-bound transfers','call_bound']]) {
  test(`clicking ${label} loads its matching records`,async()=>{
    const h=harness();let tree=await h.ready();
    h.nodes(tree,n=>n.type==='button' && n.props['aria-label']===`Show ${label}`)[0].props.onClick();h.render();await flush();tree=h.render();
    const params=new URL('http://local'+h.calls.at(-1).url).searchParams;
    assert.equal(params.get('view'),view);assert.equal(params.get('offset'),'0');
    assert.equal(h.nodes(tree,n=>n.type==='button' && n.props['aria-label']===`Show ${label}`)[0].props['aria-pressed'],true);
    h.button(tree,'Clear all').props.onClick();h.render();await flush();
    assert.equal(new URL('http://local'+h.calls.at(-1).url).searchParams.get('view'),'transfers');
  });
}
test('unavailable counters show placeholders and a retry message, never invented zeros',async()=>{
  const h=harness({summaryFail:true}),tree=await h.ready();
  assert.ok(h.nodes(tree,n=>n.props?.role==='alert' && n.props.children.includes('counters are unavailable')).length);
  for(const node of h.nodes(tree,n=>n.props?.['data-transfer-count'])) assert.equal(node.props.children,'—');
});
for (const [field, value] of [['lead_id','3122694'],['agent','Brewer'],['campaign','debt']]) {
  test(`${field} alone searches its own criterion`, async () => {
    const h = harness(); let tree = await h.ready();
    h.nodes(tree,n => n.type === 'input' && n.props.name === field)[0].props.onChange({ target: { value: ` ${value} ` } });
    tree = h.render(); h.nodes(tree,n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} }); h.render(); await flush();
    const params = new URL('http://local'+h.calls.at(-1).url).searchParams;
    assert.equal(params.get(field),value);
    for (const other of ['lead_id','agent','campaign','call_id'].filter(key => key !== field)) assert.equal(params.has(other),false);
  });
}
test('combined fields persist on pagination and Clear all resets fields/results/page/selection', async () => {
  const h = harness(); let tree = await h.select();
  for (const [name,value] of [['agent','Brewer'],['campaign','debt']]) {
    h.nodes(tree,n => n.type === 'input' && n.props.name === name)[0].props.onChange({ target: { value } }); tree = h.render();
  }
  h.nodes(tree,n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} }); h.render(); await flush(); tree = h.render();
  h.button(tree,'Next').props.onClick(); h.render(); await flush(); tree = h.render();
  let params = new URL('http://local'+h.calls.at(-1).url).searchParams;
  assert.equal(params.get('agent'),'Brewer'); assert.equal(params.get('campaign'),'debt'); assert.equal(params.get('offset'),'25');
  h.button(tree,'Clear all').props.onClick(); h.render(); await flush(); tree = h.render();
  params = new URL('http://local'+h.calls.at(-1).url).searchParams;
  assert.equal(params.get('offset'),'0'); assert.equal(params.has('agent'),false); assert.equal(params.has('campaign'),false);
  for (const input of h.nodes(tree,n => n.type === 'input')) assert.equal(input.props.value,'');
  assert.ok(h.nodes(tree,n => n.type === 'p' && n.props.children.startsWith?.('Select a call')).length);
});
for (const [label, action] of [['Generate summary','summary'],['Grade transfer','grade']]) {
  test(`${label} posts correct action and prevents duplicate clicks`, async () => {
    const h = harness(), tree = await h.select(), click = h.button(tree,label).props.onClick;
    click(); click(); await flush(); const updated = h.render();
    const posts = h.calls.filter(c => c.options.method === 'POST'); assert.equal(posts.length,1);
    assert.equal(JSON.parse(posts[0].options.body).action, action);
    if (action === 'grade') assert.ok(h.nodes(updated,n => n.props?.['aria-label'] === 'Transfer grade preview').length);
  });
}
test('read-only users cannot run analysis', async () => {
  const h = harness({ canReview: false }), tree = await h.select();
  assert.equal(h.button(tree,'Grade transfer').props.disabled,true);
  h.button(tree,'Grade transfer').props.onClick(); await flush();
  assert.equal(h.calls.filter(c => c.options.method === 'POST').length,0);
});
test('missing transcripts show an error and disable grading', async () => {
  const h = harness({ missing: true }), tree = await h.select();
  assert.ok(h.nodes(tree,n => n.props?.role === 'alert' && n.props.children === 'Transcript missing').length);
  assert.equal(h.button(tree,'Grade transfer').props.disabled,true);
});
test('model failures are visible and controls recover', async () => {
  const h = harness({ fail: true }), tree = await h.select();
  h.button(tree,'Grade transfer').props.onClick(); await flush(); const updated = h.render();
  assert.ok(h.nodes(updated,n => n.props?.role === 'alert' && n.props.children === 'Model unavailable').length);
  assert.equal(h.button(updated,'Grade transfer').props.disabled,false);
});

test('search service errors are visible and allow retry',async()=>{
  const h=harness({listFail:true}),tree=await h.ready();
  assert.ok(h.nodes(tree,n=>n.props?.role==='alert' && n.props.children==='QA service unavailable').length);
  assert.equal(h.button(tree,'Search').props.disabled,false);
});

for(const readyState of [0,1]) {
  test(`timestamps seek the correct recording using its local time (readyState=${readyState})`,async()=>{
    const segment={ingestion_id:102,start:130,end:145,recording_start_seconds:10,text:'Second recording excerpt'};
    const h=harness({segments:[segment],recordings:[{ingestion_id:101,filename:'first'},{ingestion_id:102,filename:'second'}]});
    let tree=await h.select();let paused=false,played=false,loaded=false,metadataListener;
    const first={pause(){paused=true;}};
    const second={readyState,duration:90,currentTime:0,pause(){},play(){played=true;return Promise.resolve();},load(){loaded=true;},addEventListener(event,callback){assert.equal(event,'loadedmetadata');metadataListener=callback;}};
    const players=h.nodes(tree,n=>n.type==='audio');players[0].props.ref(first);players[1].props.ref(second);
    h.nodes(tree,n=>n.type==='button' && n.props['aria-label']==='Play audio at 00:02:10')[0].props.onClick();
    if(!readyState){assert.equal(loaded,true);metadataListener();}
    await flush();tree=h.render();assert.equal(second.currentTime,10);assert.equal(played,true);assert.equal(paused,true);
    assert.ok(h.nodes(tree,n=>n.props?.className==='transfer-segment active').length);
  });
}
test('missing audio for a timestamp gives a visible error',async()=>{
  const h=harness({segments:[{ingestion_id:999,start:5,end:8,recording_start_seconds:5,text:'Missing audio'}]});
  const tree=await h.select();h.nodes(tree,n=>n.props?.['aria-label']==='Play audio at 00:00:05')[0].props.onClick();
  assert.ok(h.nodes(h.render(),n=>n.props?.role==='alert' && n.props.children.includes('recording for this timestamp is unavailable')).length);
});

test('Refresh calls also reloads the open finalized decisions report', async () => {
  const h=harness(); let tree=await h.ready();
  h.nodes(tree,n=>n.type==='button' && n.props['aria-expanded']!==undefined)[0].props.onClick();
  tree=h.render();
  const before=h.nodes(tree,n=>n.type==='TransferQaReport')[0].props.refreshKey;
  h.button(tree,'Refresh calls').props.onClick();tree=h.render();
  assert.equal(h.nodes(tree,n=>n.type==='TransferQaReport')[0].props.refreshKey,before+1);
});


test('transfer page distinguishes PASS from total processed and explains the adjudication backlog',async()=>{
 const h=harness({backlog:{finalized:530,blocked:2709,awaiting_adjudication:2645}});
 const tree=await h.ready();
 const status=h.nodes(tree,n=>n.type==='p'&&n.props.role==='status')[0];
 const text=JSON.stringify(status);
 assert.match(text,/530/);assert.match(text,/2,709/);assert.match(text,/2,645/);
 assert.match(text,/not the number of calls processed/);
 assert.match(text,/increasing worker concurrency alone will not resolve/);
 const pass=h.nodes(tree,n=>n.props?.['data-transfer-count']==='pass_count')[0];
 assert.equal(pass.props.children,'502');
});
