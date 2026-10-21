const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const jsx = (type, props) => ({type, props});
const scope = {exports:{}, require(name){ return name === 'react/jsx-runtime' ? {jsx,jsxs:jsx} : {}; }};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/VolumeTrend.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree,...nodes(tree.props?.children)];
test('dense date ranges keep every count, limit axis labels, and retain accurate zero-height bars',()=>{
  const items=Array.from({length:90},(_,i)=>({label:`date-${i}`,count:i}));
  const all=nodes(scope.exports.default({items}));
  assert.equal(all.filter(n=>n.props?.className==='volume-column').length,90);
  assert.equal(all.filter(n=>n.type==='span').length,4);
  assert.equal(all.filter(n=>n.type==='td').length,90);
  assert.deepEqual(all.filter(n=>n.type==='td').map(n=>n.props.children),items.map(i=>i.count));
  const bars=all.filter(n=>n.type==='i');
  assert.equal(bars[0].props.style.height,'0%');
  assert.equal(bars.at(-1).props.style.height,'100%');
});
test('single date, all zero counts, and empty results are finite and readable',()=>{
  for(const items of [[{label:'2026-10-21',count:0}],[]]){
    const all=nodes(scope.exports.default({items}));
    assert.equal(all.filter(n=>n.type==='span').length,items.length);
    assert.ok(all.filter(n=>n.type==='i').every(n=>n.props.style.height==='0%'));
    if(!items.length) assert.ok(all.some(n=>n.props?.children==='No evaluated calls match these filters.'));
  }
});
