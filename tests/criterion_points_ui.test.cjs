const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(file, suffix='') {
  const cells=[];let cursor=0;
  const jsx=(type,props)=>({type,props});
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});}};
  const scope={exports:{},Date,require(name){if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};return{};}};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file,'utf8')+suffix,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
  return {exports:scope.exports,render(fn,props){cursor=0;return fn(props);}};
}
const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];

test('uses the saved weight for pass, fail and partial points without changing the criterion',()=>{
 const h=load('frontend/src/CriterionPoints.tsx');const format=h.exports.criterionPointText;
 for(const [criterion,expected] of [[{status:'pass',points:5},'5 / 5 points'],[{status:'fail',points:5},'0 / 5 points'],[{status:'partial',points:5},'2.5 / 5 points'],[{status:'PASS',points:0.5},'0.5 / 0.5 points']]){
 const before=JSON.stringify(criterion);assert.equal(format(criterion),expected);assert.equal(JSON.stringify(criterion),before);
 assert.equal(h.render(h.exports.default,{criterion}).props.children,expected);
 }
});
test('pending, excluded and zero-weight criteria cannot be mistaken for scored zeroes',()=>{
 const format=load('frontend/src/CriterionPoints.tsx').exports.criterionPointText;
 assert.equal(format({status:'not_applicable',points:5}),'Not applicable · excluded from score');
 assert.equal(format({status:'REVIEW_REQUIRED',points:5}),'Pending review · 5 possible points');
 assert.equal(format({status:'review_required',points:1}),'Pending review · 1 possible point');
 assert.equal(format({status:'review_required'}),'Pending review · points unavailable');
 assert.equal(format({status:'pass',points:0}),'Not scored · 0-point criterion');
 assert.equal(format({status:'unavailable',points:5}),'Points pending · 5 possible points');
});
test('legacy or invalid weights are not fabricated from the current calibration defaults',()=>{
 const format=load('frontend/src/CriterionPoints.tsx').exports.criterionPointText;
 for(const points of [undefined,null,-1,NaN,Infinity,'5'])assert.equal(format({status:'pass',points}),'Points unavailable');
});
test('reported DEBT result retains eleven earned points out of thirteen applicable points',()=>{
 const format=load('frontend/src/CriterionPoints.tsx').exports.criterionPointText;
 const criteria=[...Array(11).fill({status:'pass',points:1}),...Array(2).fill({status:'fail',points:1}),...Array(5).fill({status:'not_applicable',points:1})];
 const displayed=criteria.map(format);const fractions=displayed.filter(s=>s.includes(' / ')).map(s=>s.split(' / ').map(parseFloat));
 assert.equal(fractions.reduce((n,p)=>n+p[0],0),11);assert.equal(fractions.reduce((n,p)=>n+p[1],0),13);
 assert.equal(displayed.filter(s=>s==='Not applicable · excluded from score').length,5);
});

test('positive earned credit is Pass without rounding points up; pending stays pending',()=>{
 const h=load('frontend/src/CriterionPoints.tsx').exports;
 assert.equal(h.criterionStatus({status:'pass',points:5,points_earned:1}),'PASS');
 assert.equal(h.criterionPointText({status:'pass',points:5,points_earned:1}),'1 / 5 points');
 assert.equal(h.criterionStatus({status:'partial',points:5}),'PASS');
 assert.equal(h.criterionPointText({status:'partial',points:5}),'2.5 / 5 points');
 assert.equal(h.criterionStatus({status:'review_required',points:5,points_earned:5}),'review_required');
 assert.equal(h.criterionStatus({status:'fail',points:5,points_earned:1}),'REVIEW_REQUIRED');
});
