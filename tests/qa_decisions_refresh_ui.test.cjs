const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const compile = path => ts.transpileModule(fs.readFileSync(path, 'utf8'), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const code = compile('frontend/src/TransferQaReport.tsx');
const settle = () => new Promise(setImmediate);
function harness() {
  const cells = [], effects = [], requests = [], timers = new Map(); let cursor = 0, nextTimer = 0, refreshKey = 0;
  const hooks = {
    useState(initial) { const i = cursor++; if (!(i in cells)) cells[i] = initial; return [cells[i], value => cells[i] = typeof value === 'function' ? value(cells[i]) : value]; },
    useRef(initial) { const i = cursor++; if (!(i in cells)) cells[i] = { current: initial }; return cells[i]; },
    useEffect(fn, deps) { const i = cursor++, old = cells[i]; if (!old || deps.some((v,j) => v !== old.deps[j])) { old?.cleanup?.(); cells[i] = { deps }; effects.push(() => cells[i].cleanup = fn()); } },
  };
  const jsx = (type, props) => ({ type, props });
  const context = { exports: {}, AbortController, AbortSignal, Error, window: {
    setTimeout(fn) { timers.set(++nextTimer, fn); return nextTimer; }, clearTimeout(id) { timers.delete(id); },
  }, require(name) {
    if (name === 'react') return hooks;
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
    if (name === './api') return { api(url, options) { return new Promise((resolve,reject) => requests.push({url,options,resolve,reject})); } };
    if (name === './transferReport') { const scope = {exports:{}, Error}; vm.runInNewContext(compile('frontend/src/transferReport.ts'), scope); return scope.exports; }
    if (name.endsWith('.css')) return {};
    throw Error(name);
  }};
  vm.runInNewContext(code, context);
  function render() { cursor = 0; const tree = context.exports.default({ refreshKey }); while (effects.length) effects.shift()(); return tree; }
  function nodes(tree, predicate) { if (!tree || typeof tree !== 'object') return []; if (Array.isArray(tree)) return tree.flatMap(n => nodes(n,predicate)); return [...(predicate(tree) ? [tree] : []), ...nodes(tree.props?.children,predicate)]; }
  const button = tree => nodes(tree,n => n.type === 'button' && n.props['aria-label'] === 'Refresh QA decisions')[0];
  const text = tree => Array.isArray(tree) ? tree.map(text).join(' ') : tree && typeof tree === 'object' ? text(tree.props?.children) : tree == null || typeof tree === 'boolean' ? '' : String(tree);
  function runTimers() { const pending = [...timers.values()]; timers.clear(); pending.forEach(fn => fn()); }
  return { requests, render, nodes, button, text, runTimers, parentRefresh() { refreshKey++; return render(); }, unmount() { cells.forEach(cell => cell?.cleanup?.()); }, async resolve(i, value) { requests[i].resolve(value); await settle(); return render(); }, async reject(i, reason) { requests[i].reject(reason); await settle(); return render(); } };
}
function report(id=1, decision='PASS') {
  return { summary:{finalized:1,pass_count:decision==='PASS'?1:0,fail_count:decision==='FAIL'?1:0,total_candidates:1,confirmed_xfer:1,blocked:0},contract:{approved:true},write_enabled:false,decisions:[{evaluation_id:id,final_decision:decision,general_qa_decision:null,blockers:[],transfer:{authoritative_xfer:true,disposition_label:'XFER',completion:'confirmed'}}],blockers:[] };
}
test('refresh reloads QA decisions with loading feedback and updated results', async () => {
  const h=harness(); h.render(); h.runTimers(); let tree=await h.resolve(0,report());
  assert.ok(h.button(tree),'QA decisions need a refresh control');
  const click=h.button(tree).props.onClick; click(); click(); tree=h.render(); h.runTimers();
  assert.equal(h.requests.length,2); assert.equal(h.button(tree).props.disabled,true);
  assert.ok(h.nodes(tree,n=>n.props?.role==='status').some(n=>/Refreshing/.test(h.text(n))));
  assert.equal(h.requests[1].url,'/api/v1/transfer-qa'); assert.equal(h.requests[1].options.cache,'no-store');
  tree=await h.resolve(1,report(2,'FAIL'));
  assert.equal(h.button(tree).props.disabled,false);
  assert.equal(h.nodes(tree,n=>n.props?.['data-transfer-count']==='fail_count')[0].props.children,'1');
  assert.match(h.text(tree),/QA decisions loaded/);
  assert.ok(h.requests.every(r=>!r.options.method || r.options.method==='GET'));
});
test('failed refresh clears stale results, explains the failure, and allows retry', async () => {
  const h=harness();h.render();h.runTimers();let tree=await h.resolve(0,report());
  h.button(tree).props.onClick();h.render();h.runTimers();tree=await h.reject(1,Error('Service unavailable'));
  assert.match(h.text(h.nodes(tree,n=>n.props?.role==='alert')[0]),/Service unavailable/);
  assert.equal(h.nodes(tree,n=>n.props?.['data-testid']==='transfer-finals').length,0);
  assert.equal(h.button(tree).props.disabled,false);
  h.button(tree).props.onClick();h.render();h.runTimers();tree=await h.resolve(2,report(3));
  assert.equal(h.nodes(tree,n=>n.props?.role==='alert').length,0);
});
test('parent refresh aborts the previous load and ignores its late response', async () => {
  const h=harness();h.render();h.runTimers();h.parentRefresh();h.runTimers();
  assert.equal(h.requests[0].options.signal.aborted,true);
  let tree=await h.resolve(1,report(2,'FAIL'));await h.resolve(0,report(1,'PASS'));tree=h.render();
  assert.equal(h.nodes(tree,n=>n.props?.['data-transfer-count']==='fail_count')[0].props.children,'1');
  h.unmount();assert.equal(h.requests[1].options.signal.aborted,true);
});
test('invalid refreshed data is a visible error instead of a render failure', async () => {
  const h=harness();h.render();h.runTimers();const tree=await h.resolve(0,{summary:{}});
  assert.ok(h.nodes(tree,n=>n.props?.role==='alert').length);
});
test('unmount before the deferred load prevents the request', () => {
  const h=harness();h.render();h.unmount();h.runTimers();assert.equal(h.requests.length,0);
});

test('awaiting adjudication displays as Manual review while preserving reasons, counts and source decisions',async()=>{
 const h=harness();h.render();h.runTimers();const payload=report();
 payload.summary.total_candidates=2;payload.summary.confirmed_xfer=2;payload.summary.blocked=1;
 payload.blockers=[{evaluation_id:2,general_qa_decision:'PASS',blockers:[{code:'awaiting_adjudication',reasons:['Speaker evidence needs review']},{code:'processing_recovery',reasons:['Retry transcription']}],transfer:{authoritative_xfer:true,disposition_label:'XFER',completion:'confirmed'}}];
 const original=JSON.stringify(payload);const tree=await h.resolve(0,payload);
 const table=h.nodes(tree,n=>n.props?.['data-testid']==='transfer-blockers')[0];
 assert.match(h.text(table),/Manual review: Speaker evidence needs review/);
 assert.doesNotMatch(h.text(table),/awaiting_adjudication|Awaiting adjudication/);
 assert.match(h.text(table),/processing_recovery: Retry transcription/);
 assert.match(h.text(table),/PASS/);
 assert.equal(JSON.stringify(payload),original);
 assert.equal(h.nodes(tree,n=>n.props?.['data-transfer-count']==='blocked')[0].props.children,'1');
});


test('report exposes workload scope, bounded keyboard regions and collapsed blocker details',async()=>{
 const h=harness();h.render();h.runTimers();const payload=report();
 payload.summary.total_candidates=2;payload.summary.blocked=1;
 payload.blockers=[{evaluation_id:2,general_qa_decision:'PASS',blockers:[{code:'awaiting_adjudication',reasons:['Evidence required']}],transfer:{authoritative_xfer:true,disposition_label:'XFER',completion:'not_established'}}];
 const original=JSON.stringify(payload),tree=await h.resolve(0,payload);
 assert.match(h.text(tree),/independent of the call search/);assert.match(h.text(tree),/alone does not establish transfer completion/);
 assert.equal(h.nodes(tree,n=>n.props?.role==='region'&&n.props.tabIndex===0).length,2);
 assert.equal(h.nodes(tree,n=>n.type==='details'&&!n.props.open).length,1);
 assert.match(h.text(tree),/Manual review: Evidence required/);assert.equal(JSON.stringify(payload),original);
});


test('initial opening exposes an accessible loading state until saved data arrives',async()=>{
 const h=harness();let tree=h.render();
 assert.equal(tree.props['aria-busy'],true);assert.match(h.text(tree),/Loading finalized transfer report/);
 assert.equal(h.button(tree).props.disabled,true);assert.equal(h.nodes(tree,n=>n.props?.['data-testid']==='transfer-finals').length,0);
 h.runTimers();tree=await h.resolve(0,report());assert.equal(tree.props['aria-busy'],false);
 assert.doesNotMatch(h.text(tree),/Loading finalized transfer report/);
});
test('timed out report load exposes retry, and closing aborts an in-flight request',async()=>{
 const h=harness();h.render();h.runTimers();let tree=await h.reject(0,Object.assign(Error('timeout'),{name:'TimeoutError'}));
 assert.match(h.text(tree),/Loading the report took too long/);assert.equal(h.button(tree).props.disabled,false);
 h.button(tree).props.onClick();h.render();h.runTimers();h.unmount();assert.equal(h.requests[1].options.signal.aborted,true);
});
