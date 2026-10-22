const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync(require('node:path').join(__dirname, '../frontend/src/App.tsx'), 'utf8');
const start = source.indexOf('function RegradePage() {');
const component = source.slice(start, source.indexOf('\nfunction Drawer(', start));
const code = ts.transpileModule(component + '\nexports.Page = RegradePage;', {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const flush = () => new Promise(resolve => setImmediate(resolve));
function harness({ status = 'completed', failed = 0, enabled = true, authenticationRequired = false, rejectStatus = false, rejectAction = false, available = 3, suspended = false, runnerReady = true } = {}) {
  const cells = [], calls = [], effects = []; let index = 0;
  let job = { job_id: 11, status, available_recordings: available, runner_suspended: suspended, counts: { failed, completed: 1 }, eligible_recordings: 1, total_recordings: 2, progress_percentage: 100 };
  const context = {
    exports: {}, Error, RegradeHint: 'RegradeHint', Metric: 'Metric', PageIntro: 'PageIntro',
    window: { setTimeout: () => 1, clearTimeout: () => {} },
    useState(initial) { const i = index++; if (!(i in cells)) cells[i] = initial; return [cells[i], value => { cells[i] = typeof value === 'function' ? value(cells[i]) : value; }]; },
    useRef(initial) { const i = index++; if (!(i in cells)) cells[i] = { current: initial }; return cells[i]; },
    useEffect(effect) { const i = index++; if (!(i in cells)) { cells[i] = true; effects.push(effect); } },
    require(name) { assert.equal(name, 'react/jsx-runtime'); return { jsx: (type, props) => ({ type, props }), jsxs: (type, props) => ({ type, props }) }; },
    async api(url, options = {}) {
      if (url.endsWith('/capabilities')) return { writes_enabled: enabled, authentication_required: authenticationRequired, runner_ready: runnerReady, reason: 'Dashboard is read-only; workers are paused.' };
      if (options.method === 'POST') {
        const body = JSON.parse(options.body); calls.push({ url, body });
        if (url === '/api/v1/auth/login') { enabled = true; authenticationRequired = false; return { username: 'reviewer' }; }
        if (rejectAction) throw Error('Dashboard write operations are disabled.');
        if (body.action === 'stop') job = { ...job, status: 'stopped', counts: { completed: 1, cancelled: 2 } };
        else if (body.action === 'pause') job = { ...job, status: 'paused' };
        else if (body.action === 'resume' || body.action === 'retry_failed') job = { ...job, status: 'running', counts: { queued: 1 } };
        else job = { ...job, job_id: 12, status: 'running', counts: { queued: 1 } };
        return structuredClone(job);
      }
      if (rejectStatus) throw Error('Status service unavailable');
      return structuredClone(job);
    },
  };
  vm.runInNewContext(code, context);
  function render() { index = 0; const tree = context.exports.Page(); while (effects.length) effects.shift()(); return tree; }
  function nodes(tree, predicate) { if (!tree || typeof tree !== 'object') return []; if (Array.isArray(tree)) return tree.flatMap(t => nodes(t, predicate)); return [...(predicate(tree) ? [tree] : []), ...nodes(tree.props?.children, predicate)]; }
  const button = (tree, name) => nodes(tree, n => n.type === 'button' && n.props.children === name)[0];
  render();
  return { calls, render, button, nodes, async ready() { await flush(); return render(); } };
}
test('completed jobs offer starts, with pause, resume and retry disabled', async () => {
  const h = harness(), tree = await h.ready();
  assert.equal(h.button(tree, 'Start sample').props.disabled, false);
  assert.equal(h.button(tree, 'Start full regrade').props.disabled, false);
  for (const name of ['Pause', 'Resume', 'Retry failed']) assert.equal(h.button(tree, name).props.disabled, true);
});
test('start sample is single-flight and refreshes the new job', async () => {
  const h = harness(), tree = await h.ready(), click = h.button(tree, 'Start sample').props.onClick;
  click(); click();
  assert.ok(h.button(h.render(), 'Starting sample…'));
  await flush(); const updated = h.render();
  assert.equal(h.calls.length, 1); assert.equal(h.calls[0].body.sample, true);
  assert.equal(h.button(updated, 'Pause').props.disabled, false);
  assert.equal(h.button(updated, 'Start full regrade').props.disabled, true);
});
test('full regrade submits sample=false', async () => {
  const h = harness(), tree = await h.ready(); h.button(tree, 'Start full regrade').props.onClick(); await flush();
  assert.equal(h.calls[0].body.sample, false);
});
for (const [status, failed, label, action] of [['running',0,'Pause','pause'],['paused',0,'Resume','resume'],['completed',2,'Retry failed','retry_failed']]) {
  test(`${label} submits the correct job action`, async () => {
    const h = harness({ status, failed }), tree = await h.ready();
    assert.equal(h.button(tree, label).props.disabled, false); h.button(tree, label).props.onClick(); await flush();
    assert.equal(h.calls[0].url, '/api/v1/admin/regrade/11/action'); assert.equal(h.calls[0].body.action, action);
    const updated = h.render(); assert.ok(h.nodes(updated, n => n.props?.role === 'status').length);
  });
}
test('read-only deployment explains disabled controls without making write requests', async () => {
  const h = harness({ enabled: false }), tree = await h.ready();
  for (const name of ['Start sample','Pause','Resume','Retry failed','Start full regrade']) assert.equal(h.button(tree, name).props.disabled, true);
  assert.equal(h.button(tree, 'Refresh status').props.disabled, false);
  assert.ok(h.nodes(tree, n => n.props?.role === 'status').length); assert.equal(h.calls.length, 0);
});
test('API rejection is visible and clears the busy state', async () => {
  const h = harness({ rejectAction: true }), tree = await h.ready(); h.button(tree,'Start sample').props.onClick(); await flush();
  const updated = h.render(); assert.ok(h.nodes(updated, n => n.props?.role === 'alert' && n.props.children.includes('write operations')).length);
  assert.equal(h.button(updated,'Refresh status').props.disabled, false);
});
test('status failures are visible and prevent actions on stale state', async () => {
  const h = harness({ rejectStatus: true }), tree = await h.ready();
  assert.ok(h.nodes(tree, n => n.props?.role === 'alert').length); assert.equal(h.button(tree,'Start sample').props.disabled, true);
});


test('reviewer sign-in enables the full regrade control', async () => {
  const h = harness({ enabled: false, authenticationRequired: true });
  let tree = await h.ready();
  for (const input of h.nodes(tree, n => n.type === 'input' && ['username','password'].includes(n.props.name))) input.props.onChange({ target: { value: input.props.name === 'username' ? 'reviewer' : 'fixture-password' } });
  tree = h.render();
  assert.equal(h.button(tree, 'Sign in').props.disabled, false);
  h.nodes(tree, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} });
  await flush(); tree = h.render();
  assert.equal(h.button(tree, 'Start full regrade').props.disabled, false);
  assert.equal(h.calls[0].url, '/api/v1/auth/login');
});

function chooseCount(h, tree, value) {
  h.nodes(tree, n => n.type === 'select' && n.props['aria-label'] === 'How many to regrade')[0].props.onChange({ target: { value: 'count' } });
  tree = h.render();
  h.nodes(tree, n => n.type === 'input' && n.props['aria-label'] === 'Number to regrade')[0].props.onChange({ target: { value } });
  return h.render();
}
test('custom count is sent to the full regrade endpoint', async () => {
  const h = harness(); let tree = await h.ready(); tree = chooseCount(h, tree, '2');
  assert.equal(h.button(tree, 'Start full regrade').props.disabled, false);
  h.button(tree, 'Start full regrade').props.onClick(); await flush();
  assert.equal(h.calls[0].body.max_recordings, 2); assert.equal(h.calls[0].body.sample, false);
});
for (const value of ['', '0', '-1', '1.5', '4']) {
  test(`count ${JSON.stringify(value)} is rejected before a write request`, async () => {
    const h = harness(); let tree = await h.ready(); tree = chooseCount(h, tree, value);
    assert.equal(h.button(tree, 'Start full regrade').props.disabled, true);
    assert.equal(h.nodes(tree, n => n.type === 'input' && n.props['aria-label'] === 'Number to regrade')[0].props['aria-invalid'], true);
    h.button(tree, 'Start full regrade').props.onClick(); await flush(); assert.equal(h.calls.length, 0);
  });
}
test('zero availability prevents starting either regrade mode', async () => {
  const h = harness({ available: 0 }), tree = await h.ready();
  for (const label of ['Start sample','Start full regrade']) assert.equal(h.button(tree, label).props.disabled, true);
});
test('Stop cancels the current job and does not expose Resume or Retry', async () => {
  const h = harness({ status: 'running', runnerReady: false }), tree = await h.ready();
  assert.equal(h.button(tree, 'Stop').props.disabled, false); h.button(tree, 'Stop').props.onClick(); await flush();
  assert.equal(h.calls[0].body.action, 'stop'); const stopped = h.render();
  for (const label of ['Stop','Resume','Retry failed']) assert.equal(h.button(stopped,label).props.disabled,true);
});
test('suspended running jobs can be explicitly resumed', async () => {
  const h = harness({ status:'running', suspended:true }), tree = await h.ready();
  assert.equal(h.button(tree,'Resume').props.disabled,false);
});

test('timestamp regrading buttons keep help without question-mark badges', async () => {
  const h = harness(), tree = await h.ready();
  for (const label of ['Refresh status', 'Start sample', 'Pause', 'Stop', 'Resume', 'Retry failed', 'Start full regrade']) {
    const hint = h.nodes(tree, node => node.type === 'RegradeHint' && node.props.label === label)[0];
    assert.ok(hint, label);
    assert.equal(hint.props.marker, false, label);
    assert.ok(hint.props.text.length > 30, label);
  }
});
