const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),ts=require('../frontend/node_modules/typescript');
const browser=()=>{};
const scope={exports:{},require(name){if(name==='react/jsx-runtime')return{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})};if(name==='./EvaluationBrowser')return{default:browser};return{};}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/ReportsWorkspace.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
const nodes=t=>!t||typeof t!=='object'?[]:Array.isArray(t)?t.flatMap(nodes):[t,...nodes(t.props?.children)];
const render=props=>scope.exports.default({state:'ready',onOpen(){},onRefresh(){},badge(){},...props});
const metrics=tree=>nodes(tree).filter(n=>n.type==='dd').map(n=>n.props.children);
test('report counts honor saved final outcomes and keep other statuses separate',()=>{
 const items=[{evaluation_id:1,overall_status:'PASS',final_result:'REVIEW_REQUIRED'},{evaluation_id:2,overall_status:'PASS'},{evaluation_id:3,final_result:'FAIL'},{evaluation_id:4,final_result:'NON_GRADABLE'},{evaluation_id:5}];
 const tree=render({items});assert.deepEqual(metrics(tree),['5','1','1','1']);assert.match(JSON.stringify(tree),/2 loaded evaluations have another status/);
 assert.equal(nodes(tree).find(n=>n.type===browser).props.items,items);
});
test('stale report counts remain unavailable while loading or on error',()=>{
 for(const state of ['loading','error'])assert.deepEqual(metrics(render({items:[{evaluation_id:1,final_result:'PASS'}],state})),Array(4).fill('Unavailable'));
 assert.deepEqual(metrics(render({items:[]})),['0','0','0','0']);
});
test('report cap is explicit and evaluation navigation and retry callbacks are retained',()=>{
 const items=Array.from({length:100},(_,i)=>({evaluation_id:i}));let opened,refresh=0;
 const tree=render({items,onOpen:id=>opened=id,onRefresh:()=>refresh++});assert.match(JSON.stringify(tree),/first 100 matches/);
 const child=nodes(tree).find(n=>n.type===browser);child.props.onOpen(42);child.props.onRefresh();assert.equal(opened,42);assert.equal(refresh,1);
});
