const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../frontend/src/WorkerPerformance.tsx'), 'utf8'), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS },
}).outputText;

function harness(api) {
  const state = []; let cursor = 0, effect, cleanup, timer, cleared = false;
  const jsx = (type, props) => ({ type, props });
  const context = { exports: {}, AbortController, Date, Number, Array,
    window: { setInterval(fn) { timer = fn; return 1; }, clearInterval() { cleared = true; } },
    require: name => name === 'react' ? {
      useState(initial) { const i = cursor++; if (!(i in state)) state[i] = initial; return [state[i], value => state[i] = value]; },
      useEffect(fn) { effect = fn; },
    } : name === './api' ? { api } : { jsx, jsxs: jsx },
  };
  vm.runInNewContext(code, context);
  const render = () => { cursor = 0; return context.exports.default({ refreshKey: 0 }); };
  render(); cleanup = effect();
  return { render, poll: () => timer(), stop: () => cleanup(), cleared: () => cleared };
}
function text(node) {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node !== 'object') return String(node);
  if (Array.isArray(node)) return node.map(text).join(' ');
  return text(node.props?.children);
}
const settle = () => new Promise(resolve => setImmediate(resolve));
const worker = (updated_at) => ({ worker_id: 'worker-one', updated_at, metrics: {
  operations: { transcription: { completed: 7, failed: 1, active: 42, average_seconds: 2.5 } },
  throughput_per_hour: { transcription: 5 }, uptime_seconds: 100,
} });

test('stale snapshots do not report an active count as current', async () => {
  const h = harness(async () => ({ workers: [worker('2020-01-01T00:00:00Z')] }));
  await settle(); const output = text(h.render());
  assert.match(output, /Stale snapshot/); assert.match(output, /Unavailable\s+active/);
  assert.doesNotMatch(output, /42\s+active/); assert.match(output, /Metrics unavailable/);
  h.stop();
});
test('polling does not overlap and unmount aborts pending work', async () => {
  let calls = 0, signal, resolve;
  const h = harness((_, options) => { calls++; signal = options.signal; return new Promise(done => resolve = done); });
  h.poll(); assert.equal(calls, 1);
  h.stop(); assert.equal(signal.aborted, true); assert.equal(h.cleared(), true);
  resolve({ workers: [] }); await settle(); assert.match(text(h.render()), /Loading worker metrics/);
});
test('invalid telemetry becomes a retryable error instead of fabricated metrics', async () => {
  const value = worker(new Date().toISOString()); value.metrics.operations.transcription = {};
  const h = harness(async () => ({ workers: [value] })); await settle();
  assert.match(text(h.render()), /could not be loaded/); h.stop();
});
