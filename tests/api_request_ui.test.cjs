const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
function harness(fetch) {
  const timers = new Map(); let next = 0;
  const scope = {exports:{}, AbortController, DOMException, Error,
    setTimeout(fn, ms) { timers.set(++next, {fn,ms}); return next; },
    clearTimeout(id) { timers.delete(id); }};
  const compile = source => ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  vm.runInNewContext(compile(fs.readFileSync('frontend/src/request.ts','utf8')),scope);
  const apiScope = {...scope, exports:{}, fetch, require:()=>scope.exports};
  vm.runInNewContext(compile(fs.readFileSync('frontend/src/api.ts','utf8').replace('import.meta.env.VITE_API_BASE_URL','""')),apiScope);
  return {api:apiScope.exports.api,timers,expire(){[...timers.values()].forEach(t=>t.fn());}};
}
test('stalled fetch times out, aborts transport, clears timer, and permits another request',async()=>{
  let signal, calls=0;
  const h=harness((url,options)=>{calls++;signal=options.signal;return calls===1?new Promise(()=>{}):Promise.resolve({ok:true,json:async()=>({ready:true})});});
  const pending=h.api('/api/v1/calls');
  assert.equal([...h.timers.values()][0].ms,30000);
  h.expire(); await assert.rejects(pending,/timed out after 30 seconds/);
  assert.equal(signal.aborted,true); assert.equal(h.timers.size,0);
  assert.equal((await h.api('/api/v1/calls')).ready,true);assert.equal(calls,2);
});
test('timeout also bounds a stalled response body',async()=>{
  const h=harness(async()=>({ok:true,json:()=>new Promise(()=>{})}));
  const pending=h.api('/report');await Promise.resolve();h.expire();
  await assert.rejects(pending,{name:'TimeoutError'});assert.equal(h.timers.size,0);
});
test('caller cancellation remains AbortError and cleans timer',async()=>{
  const h=harness(()=>new Promise(()=>{})), controller=new AbortController();
  const pending=h.api('/calls',{signal:controller.signal});controller.abort();
  await assert.rejects(pending,{name:'AbortError'});assert.equal(h.timers.size,0);
});
test('already cancelled requests never start the transport',async()=>{
  let calls=0;const h=harness(()=>{calls++;}),controller=new AbortController();controller.abort();
  await assert.rejects(h.api('/calls',{signal:controller.signal}),{name:'AbortError'});assert.equal(calls,0);
});
test('AI mutations have a longer bounded wait and are never retried',async()=>{
  let calls=0;const h=harness(()=>{calls++;return new Promise(()=>{});});
  const pending=h.api('/analyze',{method:'POST',body:'{}'});
  assert.equal([...h.timers.values()][0].ms,180000);h.expire();
  await assert.rejects(pending,/server may still be processing/);assert.equal(calls,1);
});
test('HTTP errors survive and explicit timeout override is respected',async()=>{
  const h=harness(async()=>({ok:false,status:503,json:async()=>({detail:'Service unavailable'})}));
  await assert.rejects(h.api('/report'),{status:503,message:'Service unavailable'});assert.equal(h.timers.size,0);
  const other=harness(()=>new Promise(()=>{}));const pending=other.api('/slow',{timeoutMs:60000});
  assert.equal([...other.timers.values()][0].ms,60000);other.expire();await assert.rejects(pending,/60 seconds/);
});
