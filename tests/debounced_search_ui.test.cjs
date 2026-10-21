const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),ts=require('../frontend/node_modules/typescript');
function harness(){
 const cells=[],effects=[],timers=new Map(),changes=[];let cursor=0,seq=0,focused=0;
 const jsx=(type,props)=>({type,props});
 const hooks={useRef(v){const i=cursor++;return cells[i]||(cells[i]={current:v});},useState(v){const i=cursor++;if(!(i in cells))cells[i]=v;return[cells[i],v=>cells[i]=v];},useEffect(fn,deps){const i=cursor++,old=cells[i];if(!old||deps.some((v,j)=>v!==old.deps[j])){old?.cleanup?.();cells[i]={deps};effects.push(()=>cells[i].cleanup=fn());}}};
 const scope={exports:{},window:{setTimeout(fn){timers.set(++seq,fn);return seq;},clearTimeout(id){timers.delete(id);}},require(n){if(n==='react')return hooks;if(n==='react/jsx-runtime')return{jsx,jsxs:jsx};return{};}};
 vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/DebouncedSearch.tsx','utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS}}).outputText,scope);
 const onChange=v=>changes.push(v);
 return {changes,timers,get focused(){return focused;},render(value=''){cursor=0;const tree=scope.exports.default({value,onChange,placeholder:'Search records'});while(effects.length)effects.shift()();tree.props.children[0].props.ref.current={focus(){focused++;}};return tree;}};
}
test('one clear control appears only for text and clearing cancels a pending stale search',()=>{
 const h=harness();let tree=h.render();assert.equal(tree.props.children[1],'');
 tree.props.children[0].props.onChange({target:{value:'eval:2551'}});tree=h.render();
 const button=tree.props.children[1];assert.equal(button.type,'button');assert.equal(button.props['aria-label'],'Clear search');assert.equal(button.props.type,'button');assert.equal(h.timers.size,1);
 button.props.onClick();assert.equal(h.timers.size,0);assert.deepEqual(h.changes,['']);assert.equal(h.focused,1);
 tree=h.render();assert.equal(tree.props.children[0].props.value,'');assert.equal(tree.props.children[1],'');
});
test('typing remains debounced and Enter submits the current text',()=>{
 const h=harness();let tree=h.render();tree.props.children[0].props.onChange({target:{value:'123'}});tree=h.render();assert.deepEqual(h.changes,[]);
 [...h.timers.values()][0]();assert.deepEqual(h.changes,['123']);tree.props.children[0].props.onKeyDown({key:'Enter'});assert.deepEqual(h.changes,['123','123']);
});
