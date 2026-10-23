const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const ts=require('../frontend/node_modules/typescript');
const scope={exports:{}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync('frontend/src/EvidenceStatus.ts','utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,scope);
const describe=scope.exports.evidenceStatusText;

test('alignment errors are distinguished from missing quotations',()=>{
 assert.match(describe({status:'review_required',evidence_validation_code:'excerpt_mismatch'}),/alignment needs review/);
 assert.match(describe({status:'review_required',evidence_validation_code:'missing_positive_evidence'}),/No supporting quote was supplied/);
});
test('branch holds expose the failed dependency instead of claiming no timestamps exist',()=>{
 const text=describe({status:'review_required',branch_blockers:{current_enrollment:{rationale:'The branch quote could not be validated.'}}});
 assert.match(text,/current enrollment/);assert.match(text,/quote could not be validated/);assert.match(text,/Points remain pending/);
 assert.match(describe({status:'review_required',rationale:'The required branch answer could not be verified.'}),/unresolved branch answer/);
});
test('unverified absence is not described as a confirmed omission',()=>{
 const text=describe({status:'review_required',evidence_type:'ABSENCE'});
 assert.match(text,/possible omission/);assert.match(text,/recording completeness/);
});
test('exclusions do not imply missing required evidence; unknown holds stay pending',()=>{
 assert.match(describe({status:'not_applicable'}),/Excluded from score/);
 assert.match(describe({status:'review_required'}),/points remain pending/);
});
test('located quotes and structured scoring holds remain distinct',()=>{
 assert.match(describe({status:'review_required',evidence_verified:true}),/quotes are located/);
 assert.match(describe({status:'review_required',hold_reasons:[{code:'credit_conflict',message:'Earned points conflict with weight.'}]}),/Earned points conflict/);
});
