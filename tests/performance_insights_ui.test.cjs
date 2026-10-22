const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(file, suffix = '') {
  const cells = []; let cursor = 0;
  const jsx = (type, props) => ({type, props});
  const scope = {exports:{}, require(name) {
    if (name === './tooltipHelp') return load('frontend/src/tooltipHelp.ts').exports;
    if (name === 'react/jsx-runtime') return {jsx,jsxs:jsx};
    if (name === 'react') return {useState(initial) {
      const index = cursor++;
      if (!(index in cells)) cells[index] = initial;
      return [cells[index], value => cells[index] = typeof value === 'function' ? value(cells[index]) : value];
    }};
    return {};
  }};
  const code = ts.transpileModule(fs.readFileSync(file,'utf8') + suffix, {compilerOptions:{
    jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,
  }}).outputText;
  vm.runInNewContext(code, scope);
  return {exports:scope.exports, render(fn,props) {cursor=0;return fn(props);}};
}
const nodes = tree => !tree || typeof tree !== 'object' ? [] : Array.isArray(tree) ? tree.flatMap(nodes) : [tree,...nodes(tree.props?.children)];

test('one insights page retains all sections, links, filter scope and saved calibration counts', () => {
  const h=load('frontend/src/PerformanceInsights.tsx');let refreshed=0;
  const props={dashboard:{summary:{total:452},calibrations:[{
    dialer:'vicidial_blue',program:'DEBT',evaluated:452,passed:49,partial:4,failed:28,needs_review:371,
  }]},quality:{type:'quality-marker'},outcomes:{type:'outcomes-marker'},breakdowns:{type:'people-marker'},
    activeFilterCount:2,loading:false,onRefresh:()=>refreshed++};
  const tree=h.exports.default(props), all=nodes(tree);
  for(const id of ['insights-quality','insights-people','insights-calibrations']) {
    assert.equal(all.filter(node=>node.props?.id===id).length,1);
    assert.ok(all.some(node=>node.type==='a'&&node.props.href==='#'+id));
  }
  assert.ok(all.some(node=>node.type==='quality-marker'));
  assert.ok(all.some(node=>node.type==='outcomes-marker'));
  assert.ok(all.some(node=>node.type==='people-marker'));
  const counts=all.filter(node=>node.type==='dd').map(node=>node.props.children);
  assert.deepEqual(counts,['49','4','28','371']);
  assert.ok(all.some(node=>node.props?.role==='status'&&nodes(node).some(child=>child.props?.children==='2 active filters')));
  all.find(node=>node.type==='button').props.onClick();assert.equal(refreshed,1);
  const loading=h.exports.default({...props,loading:true});
  assert.equal(loading.props['aria-busy'],true);
  assert.equal(nodes(loading).find(node=>node.type==='button').props.disabled,true);
});

test('rankings expand beyond eight entries and collapse without changing counts', () => {
  const h=load('frontend/src/App.tsx','\nexports.Bars=Bars;');
  const items=Array.from({length:12},(_,index)=>({label:'Agent '+index,count:20-index}));
  const props={title:'Agent call volume',items,expandable:true};
  let tree=h.render(h.exports.Bars,props);
  const rows=tree=>nodes(tree).filter(node=>node.props?.className==='bar-row');
  assert.equal(rows(tree).length,8);
  let toggle=nodes(tree).find(node=>node.type==='button');
  assert.equal(toggle.props['aria-expanded'],false);toggle.props.onClick();
  tree=h.render(h.exports.Bars,props);assert.equal(rows(tree).length,12);
  assert.deepEqual(rows(tree).map(row=>nodes(row).find(node=>node.type==='b').props.children),items.map(item=>item.count));
  toggle=nodes(tree).find(node=>node.type==='button');assert.equal(toggle.props['aria-expanded'],true);toggle.props.onClick();
  assert.equal(rows(h.render(h.exports.Bars,props)).length,8);
  assert.equal(nodes(h.render(h.exports.Bars,{...props,expandable:false})).some(node=>node.type==='button'),false);
});

test('empty rankings and calibrations explain the selected filter scope', () => {
  const h=load('frontend/src/App.tsx','\nexports.Bars=Bars;');
  const tree=h.render(h.exports.Bars,{title:'Agent call volume',items:[],expandable:true});
  assert.ok(nodes(tree).some(node=>node.props?.children==='No evaluated calls match these filters.'));
  const page=load('frontend/src/PerformanceInsights.tsx').exports.default({
    dashboard:{summary:{total:0},calibrations:[]},activeFilterCount:0,loading:false,onRefresh(){},
  });
  assert.ok(nodes(page).some(node=>node.props?.children==='No calibration results match these filters.'));
});
