const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync('frontend/src/GradingBudget.tsx', 'utf8'), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
function harness(response, reject = false) {
  const cells = [], effects = [], calls = [], timers = new Map(); let index = 0, nextTimer = 0;
  const react = {
    useState(initial) { const i = index++; if (!(i in cells)) cells[i] = initial; return [cells[i], value => cells[i] = value]; },
    useEffect(effect, deps) { const i = index++; if (!cells[i] || deps.some((v,j) => v !== cells[i].deps[j])) { cells[i]?.cleanup?.(); cells[i] = { deps }; effects.push(() => cells[i].cleanup = effect()); } },
  };
  const context = { exports: {}, AbortController, URLSearchParams, window: {
    setTimeout(fn) { timers.set(++nextTimer, fn); return nextTimer; }, clearTimeout(id) { timers.delete(id); },
  }, require(name) {
    if (name === 'react') return react;
    if (name === 'react/jsx-runtime') return { jsx: (type,props) => ({type,props}), jsxs: (type,props) => ({type,props}) };
    if (name === './money') { const module = {exports:{}}; vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/money.ts','utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText, module); return module.exports; }
    if (name === './api') return { async api(url) { calls.push(url); if (reject) throw Error('Budget unavailable'); return response; } };
    throw Error(name);
  }};
  vm.runInNewContext(code, context);
  const settings = { input_rate: '0.75', output_rate: '4.5', prompt_tokens_per_call: 2000, output_tokens_per_call: 1000 };
  function render() { index = 0; const tree = context.exports.default({ settings, model: 'test', refreshKey: settings }); while (effects.length) effects.shift()(); return tree; }
  function nodes(tree) { if (!tree || typeof tree !== 'object') return []; if (Array.isArray(tree)) return tree.flatMap(nodes); return [tree, ...nodes(tree.props?.children)]; }
  function text(tree) { if (Array.isArray(tree)) return tree.map(text).join(' '); if (tree && typeof tree === 'object') return text(tree.props?.children); return tree == null ? '' : String(tree); }
  function enter(value) { nodes(render()).find(n => n.type === 'input').props.onChange({ target: {value} }); render(); }
  return { render, enter, text, nodes, calls, async flush() { for (const fn of timers.values()) fn(); timers.clear(); await new Promise(setImmediate); return render(); } };
}
const response = { balance:'1', categories:[{category:'short', sample_calls:3, grading_cost_per_call:'0.0075', total_cost_per_call:'0.0675', grading_calls_affordable:133, total_calls_affordable:14, grading_zero_api_cost:false, total_zero_api_cost:false}], measured_grading:{calls:0} };
test('shows compact token rates', () => {
  const h = harness(response), text = h.text(h.render());
  assert.match(text, /\$0\.00000075/); assert.match(text, /\$0\.0000045/);
  assert.equal(h.calls.length, 0);
});
test('displays category capacity and unknown measured history', async () => {
  const h = harness(response); h.enter('1'); const text = h.text(await h.flush());
  assert.match(h.calls[0], /balance=1/); assert.match(text, /14/); assert.match(text, /0\.0075/);
  assert.match(text, /No measured grading usage/);
});
test('invalid balance clears previous results without a request', async () => {
  const h = harness(response); h.enter('1'); await h.flush(); h.enter('-1');
  const text = h.text(h.render()); assert.match(text, /Enter a USD balance/); assert.doesNotMatch(text, /133/);
  assert.equal(h.calls.length, 1);
});
test('API failure is visible', async () => {
  const h = harness(response, true); h.enter('1'); assert.match(h.text(await h.flush()), /Budget unavailable/);
});

test('main view keeps token detail collapsed and uses three cost columns', async () => {
  const h = harness(response); h.enter('1');
  const tree = await h.flush();
  const details = h.nodes(tree).find(n => n.type === 'details');
  assert.ok(details);
  assert.ok(!details.props.open);
  const mainTable = h.nodes(tree).find(n => n.type === 'table');
  const headings = h.nodes(mainTable).filter(n => n.type === 'thead').flatMap(n => h.nodes(n).filter(n => n.type === 'th'));
  assert.equal(headings.length, 3);
});


test('long calls show compact costs with a labeled duration example', async () => {
  const sample = structuredClone(response);
  sample.categories = [{ category:'long', sample_calls:0, estimate_basis:'duration_example', example_minutes:45,
    grading_cost_per_call:'0.01275', transcription_cost_per_call:'0.27', total_cost_per_call:'0.28275', total_calls_affordable:35, total_zero_api_cost:false }];
  const h = harness(sample); h.enter('10'); const tree = await h.flush();
  const main = h.nodes(tree).find(n => n.type === 'table');
  assert.match(h.text(main), /Long/); assert.match(h.text(main), /45-min example/);
  assert.match(h.text(main), /\$0\.283/); assert.match(h.text(main), /35/);
  assert.doesNotMatch(h.text(tree), /0\.270000|0\.750000/);
});

test('costs load before balance entry without inventing affordable counts', async () => {
  const h = harness(response); h.render(); const tree = await h.flush();
  const main = h.nodes(tree).find(n => n.type === 'table');
  assert.match(h.calls[0], /balance=0/);
  assert.match(h.text(main), /Enter balance/);
  assert.match(h.text(main), /\$0\.0675/);
});
