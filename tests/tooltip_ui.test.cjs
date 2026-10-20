const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');
const code = ts.transpileModule(fs.readFileSync(require('node:path').join(__dirname,'../frontend/src/RegradeHint.tsx'),'utf8'),{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS}}).outputText;
function harness() {
  let dismissed=false;
  const context={exports:{},require:name=>name==='react'?{useId:()=> 'hint',useState:()=>[dismissed,value=>dismissed=value]}:name==='react/jsx-runtime'?{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})}:{}};
  vm.runInNewContext(code,context);
  return ()=>context.exports.default({label:'Saved evaluation',text:'Open review',children:{type:'button'},marker:false});
}
test('activating the review control dismisses help despite retained focus',()=>{
  const render=harness();render().props.onFocus();assert.equal(render().props['data-dismissed'],false);
  render().props.onClickCapture();assert.equal(render().props['data-dismissed'],true);
});
test('keyboard dismissal and a new interaction still work',()=>{
  const render=harness();let stopped=false;
  render().props.onKeyDown({key:'Escape',stopPropagation(){stopped=true;}});
  assert.equal(stopped,true);assert.equal(render().props['data-dismissed'],true);
  render().props.onMouseEnter();assert.equal(render().props['data-dismissed'],false);
});
