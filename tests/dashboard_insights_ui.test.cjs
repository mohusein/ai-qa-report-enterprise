const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(file, suffix='') {
  const cells=[];let cursor=0;
  const jsx=(type,props)=>({type,props});
  const hooks={useState(initial){const i=cursor++;if(!(i in cells))cells[i]=initial;return[cells[i],v=>cells[i]=typeof v==='function'?v(cells[i]):v];},useRef(initial){const i=cursor++;return cells[i]||(cells[i]={current:initial});}};
  const scope={exports:{},Date,require(name){if(name==='./tooltipHelp')return load('frontend/src/tooltipHelp.ts').exports;if(name==='react')return hooks;if(name==='react/jsx-runtime')return{jsx,jsxs:jsx};return{};}};
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file,'utf8')+suffix,{compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
  return {exports:scope.exports,render(fn,props){cursor=0;return fn(props);}};
}
const nodes=tree=>!tree||typeof tree!=='object'?[]:Array.isArray(tree)?tree.flatMap(nodes):[tree,...nodes(tree.props?.children)];
const dashboard={summary:{total:5},by_agent:[{label:'Agent',count:5}],by_team:[{label:'Team',count:5}],by_campaign:[{label:'DEBT',count:5}],by_client:[{label:'Client',count:5}],by_dialer:[{label:'Blue',count:5}],by_calibration:[{label:'DEBT',count:5}],calibrations:[{dialer:'vicidial_blue',program:'DEBT',evaluated:5,passed:2,partial:1,failed:1,needs_review:1}]};
const props={dashboard,activeFilterCount:2,dateFrom:'1969-01-01',dateTo:'2100-01-01',onDates(){},duration:'4m 58s',quality:{type:'quality'},scorecard:{type:'scorecard'},outcomes:{type:'outcomes'},activity:{type:'activity'},bars:(title,items)=>({type:'bars',props:{title,items}})};

test('one dashboard panel exposes each unique chart in its focused view without duplicates',()=>{
  const h=load('frontend/src/DashboardInsights.tsx');
  let tree=h.render(h.exports.default,props);
  assert.equal(nodes(tree).filter(n=>n.props?.role==='tabpanel').length,1);
  for(const marker of ['quality','scorecard','outcomes'])assert.equal(nodes(tree).filter(n=>n.type===marker).length,1);
  for(const [view,titles] of [['people',['Agent call volume','Team call volume']],['campaigns',['Campaign call volume','Client call volume','Dialer call volume']],['calibrations',['Calibration usage']],['activity',[]]]) {
    nodes(tree).find(n=>n.props?.id==='dashboard-tab-'+view).props.onClick();tree=h.render(h.exports.default,props);
    assert.equal(nodes(tree).find(n=>n.props?.role==='tabpanel').props.id,'dashboard-panel-'+view);
    assert.deepEqual(nodes(tree).filter(n=>n.type==='bars').map(n=>n.props.title),titles);
    assert.equal(nodes(tree).filter(n=>n.type==='quality'||n.type==='scorecard'||n.type==='outcomes').length,0);
    if(view==='calibrations')assert.deepEqual(nodes(tree).filter(n=>n.type==='dd').map(n=>n.props.children),['2','1','1','1']);
    if(view==='activity')assert.equal(nodes(tree).filter(n=>n.type==='activity').length,1);
  }
});

test('keyboard tabs use a single focus stop and update their linked panel',()=>{
  const h=load('frontend/src/DashboardInsights.tsx');let focused='',prevented=0;
  let tree=h.render(h.exports.default,props);
  let tabs=nodes(tree).filter(n=>n.props?.role==='tab');
  for(const tab of tabs)tab.props.ref({focus(){focused=tab.props.id;}});
  tabs[0].props.onKeyDown({key:'ArrowRight',preventDefault(){prevented++;}});
  tree=h.render(h.exports.default,props);tabs=nodes(tree).filter(n=>n.props?.role==='tab');
  assert.equal(focused,'dashboard-tab-people');assert.equal(prevented,1);
  assert.equal(tabs.filter(n=>n.props.tabIndex===0).length,1);
  assert.equal(tabs.find(n=>n.props['aria-selected']).props['aria-controls'],nodes(tree).find(n=>n.props?.role==='tabpanel').props.id);
  tabs[1].props.onKeyDown({key:'End',preventDefault(){}});
  tree=h.render(h.exports.default,props);
  assert.equal(nodes(tree).find(n=>n.props?.role==='tabpanel').props.id,'dashboard-panel-activity');
});

test('date shortcuts include today and All dates resets only the date selection',()=>{
  const h=load('frontend/src/DashboardInsights.tsx');
  const range=h.exports.dashboardDateRange(7,new Date(2026,0,3,12));
  assert.equal(range.date_from,'2025-12-28');assert.equal(range.date_to,'2026-01-03');
  const selected=[];const tree=h.render(h.exports.default,{...props,onDates:range=>selected.push(range)});
  const buttons=nodes(tree).filter(n=>n.type==='button'&&n.props['aria-pressed']!==undefined);
  assert.equal(buttons.length,4);buttons[0].props.onClick();assert.ok(selected[0].date_from&&selected[0].date_to);
  buttons.at(-1).props.onClick();assert.equal(selected[1],null);
  assert.equal(buttons.at(-1).props['aria-pressed'],true);
});

test('a selected view survives new dashboard data and receives its updated rows',()=>{
  const h=load('frontend/src/DashboardInsights.tsx');let tree=h.render(h.exports.default,props);
  nodes(tree).find(n=>n.props?.id==='dashboard-tab-people').props.onClick();
  tree=h.render(h.exports.default,{...props,dashboard:{...dashboard,by_agent:[]},activeFilterCount:3});
  assert.equal(nodes(tree).find(n=>n.props?.role==='tabpanel').props.id,'dashboard-panel-people');
  assert.equal(nodes(tree).find(n=>n.type==='bars').props.items.length,0);
});

test('scorecard expands all questions without altering persisted rates or counts',()=>{
  const h=load('frontend/src/App.tsx','\nexports.Scorecard=Scorecard;');
  const items=Array.from({length:43},(_,i)=>({criterion_id:'C'+i,question:'Question '+i,percent:i/2,count:100+i}));
  const input={items,expandable:true};let tree=h.render(h.exports.Scorecard,input);
  const rows=tree=>nodes(tree).filter(n=>n.props?.className==='scorecard-row');
  assert.equal(rows(tree).length,12);nodes(tree).find(n=>n.type==='button').props.onClick();
  tree=h.render(h.exports.Scorecard,input);assert.equal(rows(tree).length,43);
  assert.deepEqual(rows(tree).map(row=>nodes(row).find(n=>n.type==='strong').props.children),items.map(item=>item.count));
  assert.equal(nodes(tree).find(n=>n.type==='button').props['aria-expanded'],true);
  nodes(tree).find(n=>n.type==='button').props.onClick();assert.equal(rows(h.render(h.exports.Scorecard,input)).length,12);
});

test('loading is announced inside each selected view and hides stale charts',()=>{
 const h=load('frontend/src/DashboardInsights.tsx');let tree=h.render(h.exports.default,{...props,loading:true});
 assert.equal(tree.props['aria-busy'],true);
 for(const view of ['quality','people','campaigns','calibrations','activity']){
 nodes(tree).find(n=>n.props?.id==='dashboard-tab-'+view).props.onClick();tree=h.render(h.exports.default,{...props,loading:true});
 assert.ok(nodes(tree).some(n=>n.props?.role==='status'));
 assert.equal(nodes(tree).filter(n=>['quality','scorecard','outcomes','activity','bars'].includes(n.type)).length,0);
 assert.equal(nodes(tree).filter(n=>n.type==='dd').length,0);
 }
 tree=h.render(h.exports.default,{...props,loading:false});
 assert.equal(tree.props['aria-busy'],false);assert.equal(nodes(tree).find(n=>n.props?.role==='tabpanel').props.id,'dashboard-panel-activity');
 assert.equal(nodes(tree).filter(n=>n.type==='activity').length,1);
});
test('request errors replace stale charts, expose retry and recover in the selected view',()=>{
 const h=load('frontend/src/DashboardInsights.tsx');let retried=0;
 const errorProps={...props,error:'Request timed out',onRetry:()=>retried++};let tree=h.render(h.exports.default,errorProps);
 assert.ok(nodes(tree).some(n=>n.props?.role==='alert'));
 assert.equal(nodes(tree).filter(n=>['quality','scorecard','outcomes','bars'].includes(n.type)).length,0);
 nodes(tree).find(n=>n.type==='button'&&n.props.children==='Retry insights').props.onClick();assert.equal(retried,1);
 tree=h.render(h.exports.default,{...errorProps,loading:true});assert.ok(nodes(tree).some(n=>n.props?.role==='status'));assert.ok(!nodes(tree).some(n=>n.props?.role==='alert'));
 tree=h.render(h.exports.default,props);assert.equal(nodes(tree).filter(n=>n.type==='quality').length,1);
});


test('empty seven-day results explain the range and offer a date-only recovery in every view',()=>{
 const h=load('frontend/src/DashboardInsights.tsx'),dates=[];
 const input={...props,dashboard:{...dashboard,summary:{total:0}},dateFrom:'2026-10-15',dateTo:'2026-10-21',onDates:range=>dates.push(range)};
 let tree=h.render(h.exports.default,input);
 for(const view of ['quality','people','campaigns','calibrations','activity']){
  nodes(tree).find(n=>n.props?.id==='dashboard-tab-'+view).props.onClick();tree=h.render(h.exports.default,input);
  assert.match(JSON.stringify(tree),/No evaluated calls match these filters/);
  assert.match(JSON.stringify(tree),/2026-10-15/);assert.match(JSON.stringify(tree),/2026-10-21/);
  assert.equal(nodes(tree).filter(n=>['quality','scorecard','outcomes','activity','bars'].includes(n.type)).length,0);
 }
 nodes(tree).find(n=>n.type==='button'&&n.props.children==='View all dates').props.onClick();assert.deepEqual(dates,[null]);
});
test('empty all-date scope asks for other filters without an ineffective date reset',()=>{
 const h=load('frontend/src/DashboardInsights.tsx');const tree=h.render(h.exports.default,{...props,dashboard:{...dashboard,summary:{total:0}}});
 assert.match(JSON.stringify(tree),/All available dates/);assert.equal(nodes(tree).filter(n=>n.type==='button'&&n.props.children==='View all dates').length,0);
});
test('empty totals never mask loading, errors, or unscored evaluations',()=>{
 for(const extra of [{loading:true},{error:'Unavailable'}]){
  const h=load('frontend/src/DashboardInsights.tsx');const tree=h.render(h.exports.default,{...props,...extra,dashboard:{...dashboard,summary:{total:0}}});
  assert.doesNotMatch(JSON.stringify(tree),/No evaluated calls match these filters/);
 }
 const h=load('frontend/src/DashboardInsights.tsx');const tree=h.render(h.exports.default,{...props,dashboard:{...dashboard,summary:{total:5,average_score:null}}});
 assert.ok(nodes(tree).find(n=>n.type==='quality'));assert.doesNotMatch(JSON.stringify(tree),/No evaluated calls match these filters/);
});


test('historical date recovery is explicit and anchors ranges to the latest matching call',()=>{
 const h=load('frontend/src/DashboardInsights.tsx');const selected=[];
 const input={...props,dateFrom:'2026-10-16',dateTo:'2026-10-22',dashboard:{...dashboard,summary:{total:0},available_date_range:{date_from:'2026-08-19',date_to:'2026-09-16'}},onDates:r=>selected.push(r)};
 const tree=h.render(h.exports.default,input);
 for(const days of [7,30]) nodes(tree).find(n=>n.type==='button'&&Array.isArray(n.props.children)&&n.props.children.join('')===`Latest available ${days} days`).props.onClick();
 assert.equal(selected[0].date_from,'2026-09-10');assert.equal(selected[0].date_to,'2026-09-16');
 assert.equal(selected[1].date_from,'2026-08-18');assert.equal(selected[1].date_to,'2026-09-16');
 for(const extra of [{loading:true},{error:'Offline'},{dashboard:{...input.dashboard,available_date_range:null}}]){
  assert.equal(nodes(h.render(h.exports.default,{...input,...extra})).filter(n=>n.type==='button'&&[n.props.children].flat().join('').startsWith('Latest available')).length,0);
 }
 const leap=h.exports.latestAvailableRange(7,'2024-03-01');assert.equal(leap.date_from,'2024-02-24');
 const year=h.exports.latestAvailableRange(30,'2026-01-03');assert.equal(year.date_from,'2025-12-05');
});


test('Performance and Insights section links and headings carry explicit help independent of section numbers',()=>{
 const h=load('frontend/src/PerformanceInsights.tsx');
 const tree=h.render(h.exports.default,{dashboard,quality:null,outcomes:null,breakdowns:null,activeFilterCount:0,loading:false,onRefresh(){}});
 const links=nodes(tree).filter(n=>n.type==='a');
 assert.equal(links.length,3);
 for(const link of links){
  assert.ok(link.props['data-help'].length>40);
  const heading=nodes(tree).find(n=>n.props?.id===link.props.href.slice(1)+'-title');
  assert.equal(heading.props['data-help'],link.props['data-help']);assert.equal(heading.props.tabIndex,0);
 }
 assert.match(links[1].props['data-help'],/agent, team, campaign, client, and dialer/);
});
