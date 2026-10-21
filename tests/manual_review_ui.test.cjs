const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync('frontend/src/App.tsx','utf8')+'\nexports.Drawer = Drawer;';
const code = ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const flush=()=>new Promise(setImmediate);
function harness({refreshFails=false,postFails=false,canReview=true,server={current:{evaluation_id:7,review_required:true,review_status:'needs_review',final_result:'REVIEW_REQUIRED',recordings:[]}}}={}) {
 const cells=[],effects=[],calls=[];let cursor=0,reviewed=0,gets=0;
 const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},useEffect(fn,deps){const i=cursor++;if(!cells[i]){cells[i]=deps;effects.push(fn);}}};
 const jsx=(type,props)=>({type,props});
 const scope={exports:{},AbortController,Error,window:{confirm:()=>true},require(name){if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};if(name==='./api')return{transcriptUrl:id=>'/transcript/'+id,api:async(url,options={})=>{calls.push({url,options});if(url.endsWith('/segments'))return{items:[]};if(options.method==='POST'){await flush();if(postFails)throw Error('Not authorized');server.current={...server.current,reviewed:true,review_required:false,review_status:'reviewed',decision_source:'manual',final_result:JSON.parse(options.body).decision};return{status:'recorded',evaluation_id:7,final_result:server.current.final_result};}if(++gets>1&&refreshFails)throw Error('Detail unavailable');return server.current;}};return{};}};
 vm.runInNewContext(code,scope);
 const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
 const render=()=>{cursor=0;const tree=scope.exports.Drawer({id:7,canReview,onReviewed(){reviewed++;},close(){}});while(effects.length)effects.shift()();return tree;};
 render();return{render,nodes,calls,server,get reviewed(){return reviewed;},async ready(){await flush();return render();},fill(tree){nodes(tree).find(n=>n.type==='input'&&n.props.value==='').props.onChange({target:{value:'QA reviewer'}});nodes(tree).find(n=>n.type==='textarea').props.onChange({target:{value:'Verified evidence'}});return render();}};
}
const button=(h,tree)=>h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Mark as Pass');
test('persisted review remains successful when detail refresh fails',async()=>{
 const h=harness({refreshFails:true});let tree=h.fill(await h.ready());await button(h,tree).props.onClick();tree=h.render();
 assert.match(JSON.stringify(tree),/Review saved/);assert.match(JSON.stringify(tree),/could not be refreshed/);assert.equal(button(h,tree),undefined);assert.equal(h.reviewed,1);
 const reopened=harness({server:h.server});assert.equal(button(reopened,await reopened.ready()),undefined);
});
test('rapid repeated submission sends one decision',async()=>{
 const h=harness();const tree=h.fill(await h.ready()),submit=button(h,tree).props.onClick;await Promise.all([submit(),submit()]);assert.equal(h.calls.filter(c=>c.options.method==='POST').length,1);assert.equal(h.reviewed,1);
});
test('failed save retains entered fields and allows retry',async()=>{
 const h=harness({postFails:true});let tree=h.fill(await h.ready());await button(h,tree).props.onClick();tree=h.render();assert.match(JSON.stringify(tree),/Not authorized/);assert.ok(button(h,tree));assert.equal(h.reviewed,0);assert.match(JSON.stringify(tree),/Verified evidence/);
});
test('read-only users cannot see decision controls',async()=>{const h=harness({canReview:false});assert.equal(button(h,await h.ready()),undefined);assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);});


test('confirmed fail decision saves and survives reopening',async()=>{const h=harness();let tree=h.fill(await h.ready());await h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Mark as Fail').props.onClick();assert.match(JSON.stringify(h.render()),/Review saved/);const request=h.calls.find(c=>c.options.method==='POST');assert.deepEqual(JSON.parse(request.options.body),{decision:'FAIL',reason:'Verified evidence',reviewer_name:'QA reviewer'});const reopened=harness({server:h.server});tree=await reopened.ready();assert.equal(button(reopened,tree),undefined);assert.equal(reopened.server.current.final_result,'FAIL');});
