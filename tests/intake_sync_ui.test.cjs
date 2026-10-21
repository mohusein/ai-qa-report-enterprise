const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync('frontend/src/App.tsx','utf8');
const start = source.indexOf('function IntakePage() {');
const code = ts.transpileModule(source.slice(start,source.indexOf('// Timestamp helper',start))+'\nexports.Page=IntakePage;', {compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const flush=()=>new Promise(setImmediate);
function harness({allowed=true,reply={summary:{observed:5,downloaded:2,skipped:3}},postError='',refreshFails=false,slow=false}={}) {
 const cells=[],effects=[],calls=[];let cursor=0,posted=false,resolvePost;
 const scope={exports:{},Error,PageIntro:'PageIntro',Metric:'Metric',Badge:'Badge',
 useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},
 useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},
 useEffect(fn){const i=cursor++;if(!cells[i]){cells[i]=true;effects.push(fn);}},
 require:()=>({jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})}),
 async api(url,options={}){calls.push({url,options});if(options.method==='POST'){posted=true;if(slow)await new Promise(r=>resolvePost=r);await flush();if(postError)throw Error(postError);return reply;}if(posted&&refreshFails)throw Error('Status service unavailable');return url.includes('/connectors/health')?{manual_sync_allowed:allowed,connectors:{},recent_xfers:[]}:{queue:[]};}};
 vm.runInNewContext(code,scope);
 const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
 const render=()=>{cursor=0;const tree=scope.exports.Page();while(effects.length)effects.shift()();return tree;};
 render();return{calls,render,nodes,finish(){resolvePost();},button(tree,label='Sync now'){return nodes(tree).find(n=>n.type==='button'&&n.props.children===label);},async ready(){await flush();return render();}};
}
test('status refresh confirms completion without starting a sync',async()=>{const h=harness();await h.button(await h.ready(),'Refresh status').props.onClick();await flush();assert.match(JSON.stringify(h.render()),/Status refreshed/);assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);});
test('rapid status refresh clicks make one pair of status reads',async()=>{const h=harness();const click=h.button(await h.ready(),'Refresh status').props.onClick;click();click();assert.ok(h.button(h.render(),'Refreshing status...').props.disabled);await flush();assert.equal(h.calls.filter(c=>!c.options.method).length,4);assert.ok(h.button(h.render(),'Refresh status'));});
test('sync waits beyond the backend 240-second deadline and reports completion',async()=>{const h=harness();await h.button(await h.ready()).props.onClick();assert.ok(h.calls.find(c=>c.options.method==='POST').options.timeoutMs>=270000);assert.match(JSON.stringify(h.render()),/Sync complete/);assert.match(JSON.stringify(h.render()),/5 recordings checked, 2 downloaded, 3 skipped/);});
test('rapid clicks start only one sync while progress is shown',async()=>{const h=harness({slow:true});const submit=h.button(await h.ready()).props.onClick;const first=submit(),second=submit();await flush();assert.equal(h.calls.filter(c=>c.options.method==='POST').length,1);assert.ok(h.button(h.render(),'Syncing...').props.disabled);h.finish();await Promise.all([first,second]);assert.ok(!h.button(h.render()).props.disabled);});
test('sync failure is distinct from connection health and offers actionable guidance',async()=>{const h=harness({postError:'Sync took too long. Refresh connector health before retrying; some recordings may already have synced.'});await h.button(await h.ready()).props.onClick();const text=JSON.stringify(h.render());assert.match(text,/Sync needs attention/);assert.doesNotMatch(text,/Connection unavailable/);assert.match(text,/already have synced/);});
test('saved completion survives a failed status refresh',async()=>{const h=harness({refreshFails:true});await h.button(await h.ready()).props.onClick();const text=JSON.stringify(h.render());assert.match(text,/Sync complete/);assert.match(text,/Status service unavailable/);assert.ok(h.button(h.render(),'Refresh status'));});
test('already-running and partial-error replies are not reported as fresh success',async()=>{for(const [reply,expected] of [[{status:'already_running'},/already running/],[{summary:{observed:5,downloaded:1,connectors_failed:1,failed:2}},/Sync completed with errors/],[{},/no completion summary/]]){const h=harness({reply});await h.button(await h.ready()).props.onClick();assert.match(JSON.stringify(h.render()),expected);assert.doesNotMatch(JSON.stringify(h.render()),/Sync complete\./);}});
test('anonymous users do not receive a sync control',async()=>{const h=harness({allowed:false});assert.equal(h.button(await h.ready()),undefined);assert.equal(h.calls.filter(c=>c.options.method==='POST').length,0);});
