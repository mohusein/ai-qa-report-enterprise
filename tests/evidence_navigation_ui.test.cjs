const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const source = fs.readFileSync('frontend/src/App.tsx','utf8')+'\nexports.Drawer = Drawer;';
const code = ts.transpileModule(source,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function harness({reduced=false,failed=false,recordings=[],evidence=[],players={},criterion={}}={}) {
  const cells=[],effects=[],actions=[],requests=[];let cursor=0,id=7;
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});},useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old.deps[j])){old?.cleanup?.();cells[i]={deps};effects.push(()=>cells[i].cleanup=fn());}}};
  const jsx=(type,props)=>({type,props});
  const scope={exports:{},AbortController,window:{matchMedia:()=>({matches:reduced})},require(name){
      if (name === './CriterionPoints' || name === './EvidenceStatus') {
        const module = { exports: {}, require: dependency => dependency === 'react/jsx-runtime' ? { jsx, jsxs: jsx } : {} };
        vm.runInNewContext(ts.transpileModule(fs.readFileSync(name === './EvidenceStatus' ? 'frontend/src/EvidenceStatus.ts' : 'frontend/src/CriterionPoints.tsx', 'utf8'), { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, module);
        return module.exports;
      }
    if(name==='react')return hooks;
    if(name==='react/jsx-runtime')return {jsx,jsxs:jsx};
    if(name==='./api')return {transcriptUrl:id=>'/transcript/'+id,audioUrl:(id,token)=>'/audio/'+id+'?token='+token,api:async(url,options)=>{requests.push({url,options});if(failed)throw Error('Unavailable');return url.endsWith('/segments')?{items:[]}:{grading_json:JSON.stringify({criteria:[{name:'Test criterion',evidence,...criterion}]}),recordings};}};
    return {};
  }};
  vm.runInNewContext(code,scope);
  const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
  const render=()=>{cursor=0;const tree=scope.exports.Drawer({id,canReview:false,onReviewed(){},close(){}});for(const node of nodes(tree)){if(node.type==='audio')node.props.ref(players[Number(node.props.src.split('/')[2].split('?')[0])]||null);if(node.props?.ref&&node.props.role==='region')node.props.ref.current={focus:opts=>actions.push({action:'focus',opts,id:node.props.id}),scrollIntoView:opts=>actions.push({action:'scroll',opts,id:node.props.id})};}while(effects.length)effects.shift()();return tree;};
  render();return{render,nodes,actions,requests,unmount(){cells.forEach(cell=>cell?.cleanup?.());},setId(value){id=value;render();},async ready(){await new Promise(setImmediate);return render();}};
}
for(const reduced of [false,true])test(`Inspect Evidence scrolls and focuses the loaded panel (reduced motion=${reduced})`,async()=>{
  const h=harness({reduced});const tree=await h.ready();const button=h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Inspect Evidence');
  assert.ok(button);assert.equal(button.props.type,'button');assert.equal(button.props['aria-controls'],'evaluation-evidence-7');
  assert.equal(h.actions.length,0,'Loading alone must not move the viewport');button.props.onClick();
  assert.equal(h.actions[0].action,'focus');assert.equal(h.actions[0].opts.preventScroll,true);
  assert.equal(h.actions[1].action,'scroll');assert.equal(h.actions[1].opts.behavior,reduced?'auto':'smooth');assert.equal(h.actions[1].opts.block,'start');
  assert.equal(h.actions[1].id,'evaluation-evidence-7');
  const panel=h.nodes(tree).find(n=>n.props?.id===button.props['aria-controls']);
  assert.equal(panel.props.tabIndex,-1);assert.equal(panel.props['aria-labelledby'],'evaluation-evidence-heading-7');
  assert.ok(h.requests.every(r=>!r.options.method),'Inspecting evidence must not write or regrade');
});
test('evidence target follows the selected evaluation',async()=>{
  const h=harness();await h.ready();h.setId(8);const tree=await h.ready();
  const button=h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Inspect Evidence');button.props.onClick();
  assert.equal(button.props['aria-controls'],'evaluation-evidence-8');assert.equal(h.actions[1].id,'evaluation-evidence-8');
});
test('failed loads do not expose an evidence button with no panel',async()=>{
  const h=harness({failed:true});const tree=await h.ready();
  assert.equal(h.nodes(tree).filter(n=>n.type==='button'&&n.props.children==='Inspect Evidence').length,0);
});
function player(readyState=1){
  const events=new Map();return{readyState,duration:60,currentTime:0,plays:0,pauses:0,loads:0,events,
    play(){this.plays++;return Promise.resolve();},pause(){this.pauses++;},load(){this.loads++;},scrollIntoView(){},
    addEventListener(name,fn){events.set(name,fn);},removeEventListener(name,fn){if(events.get(name)===fn)events.delete(name);}};
}
function audioHarness(players,evidence){return harness({players,recordings:Object.keys(players).map(id=>({ingestion_id:Number(id),playback_token:'test-token'})),evidence});}
function timestamp(h,tree){return h.nodes(tree).find(n=>n.type==='button'&&n.props.className==='timestamp-link');}

test('verified transcript evidence without a timestamp remains visible without a seek button',async()=>{
  const h=audioHarness({11:player()},[{excerpt:'I have a steady income.',speaker:'Customer',ingestion_id:11}]);
  const tree=await h.ready();
  assert.equal(timestamp(h,tree),undefined);
  const rendered=JSON.stringify(tree);
  assert.ok(rendered.includes('I have a steady income.'));
  assert.ok(rendered.includes('Transcript verified; timestamp unavailable.'));
  assert.equal(h.actions.length,0);
});
test('evidence player is inside the inspected region and uses its authorized audio URL',async()=>{
  const h=audioHarness({11:player()},[]),tree=await h.ready();
  const region=h.nodes(tree).find(n=>n.props?.role==='region');
  const audio=h.nodes(region).find(n=>n.type==='audio');
  assert.equal(audio.props.src,'/audio/11?token=test-token');assert.equal(audio.props.controls,true);assert.equal(audio.props.preload,'metadata');
});
for(const readyState of [0,1])test(`timestamp waits for metadata when necessary and uses the matching recording (${readyState})`,async()=>{
  const first=player(),second=player(readyState),h=audioHarness({11:first,12:second},[{ingestion_id:12,seek_seconds:8,timestamp:'00:08',excerpt:'Example'}]);
  const tree=await h.ready();timestamp(h,tree).props.onClick();
  if(!readyState){assert.equal(second.currentTime,0);assert.equal(second.loads,1);second.events.get('loadedmetadata')();}
  assert.equal(second.currentTime,8);assert.equal(second.plays,1);assert.equal(first.plays,0);assert.equal(first.pauses,1);
  assert.ok(h.requests.every(r=>!r.options.method));
});
test('playback rejection is visible and native playback clears the error',async()=>{
  const p=player();p.play=()=>Promise.reject(Error('Blocked'));
  const h=audioHarness({11:p},[{seek_seconds:4,timestamp:'00:04'}]);timestamp(h,await h.ready()).props.onClick();await new Promise(setImmediate);
  let tree=h.render();assert.match(JSON.stringify(h.nodes(tree).find(n=>n.props?.role==='alert')),/Playback could not start/);
  h.nodes(tree).find(n=>n.type==='audio').props.onPlaying();assert.equal(h.nodes(h.render()).filter(n=>n.props?.role==='alert').length,0);
});
test('media load failures offer a reload control',async()=>{
  const p=player(),h=audioHarness({11:p},[]);let tree=await h.ready();h.nodes(tree).find(n=>n.type==='audio').props.onError();
  tree=h.render();assert.match(JSON.stringify(h.nodes(tree).find(n=>n.props?.role==='alert')),/could not be loaded or decoded/);
  h.nodes(tree).find(n=>n.type==='button'&&n.props.children==='Reload audio').props.onClick();assert.equal(p.loads,1);
});
test('ambiguous recording identity does not play the wrong call',async()=>{
  const p=player(),q=player(),h=audioHarness({11:p,12:q},[{timestamp:'00:05',seek_seconds:5}]);timestamp(h,await h.ready()).props.onClick();
  assert.match(JSON.stringify(h.render()),/recording for this evidence is unavailable/);assert.equal(p.plays+q.plays,0);
});
test('new timestamp and unmount cancel obsolete metadata listeners',async()=>{
  const p=player(0),h=audioHarness({11:p},[{timestamp:'00:05',seek_seconds:5}]);const tree=await h.ready(),button=timestamp(h,tree);
  button.props.onClick();const first=p.events.get('loadedmetadata');button.props.onClick();assert.notEqual(first,p.events.get('loadedmetadata'));
  h.unmount();assert.equal(p.events.size,0);
});
test('invalid timestamps fail visibly without starting playback',async()=>{
  const p=player(),h=audioHarness({11:p},[{timestamp:'Invalid',seek_seconds:-5}]);timestamp(h,await h.ready()).props.onClick();
  assert.match(JSON.stringify(h.render()),/invalid audio timestamp/);assert.equal(p.plays,0);
});


test('pending alignment explains the hold without rendering rejected quotes as playable evidence',async()=>{
 const h=harness({criterion:{status:'review_required',points:5,evidence_validation_code:'excerpt_mismatch',unverified_evidence:[{timestamp:'99:99',excerpt:'unverified invented quote'}]}});
 const tree=await h.ready();
 const visible=node=>node==null?'':typeof node==='string'?node:Array.isArray(node)?node.map(visible).join(' '):typeof node==='object'?visible(node.props?.children):'';
 const text=visible(tree);
 assert.match(text,/Evidence alignment needs review/);
 assert.doesNotMatch(text,/No validated timestamped evidence recorded|99:99/);
 assert.match(text,/Unverified or rejected citations/);
 assert.match(text,/unverified invented quote/);
 assert.match(text,/points remain pending/);
});

test('located evidence stays playable alongside role and scoring holds',async()=>{
 const h=harness({evidence:[{timestamp:'00:04',start_seconds:4,ingestion_id:7,excerpt:'Yes.'}],
  criterion:{status:'review_required',points:3,points_earned:null,hold_reasons:[{code:'role_uncertainty',message:'Speaker authority is unresolved; points remain pending.'}]}});
 const tree=await h.ready();
 const visible=node=>node==null?'':typeof node==='string'?node:Array.isArray(node)?node.map(visible).join(' '):typeof node==='object'?visible(node.props?.children):'';
 assert.match(visible(tree),/Speaker authority is unresolved/);
 assert.match(visible(tree),/Yes\./);
 assert.ok(h.nodes(tree).some(n=>n.type==='button'&&n.props.children==='00:04'));
});
