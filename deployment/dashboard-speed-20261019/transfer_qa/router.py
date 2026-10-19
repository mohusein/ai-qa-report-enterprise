import csv
import io
import json
from collections import Counter
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from read_models import VersionedTransferSnapshot, accepts_gzip
from fastapi import APIRouter,Depends,HTTPException,Response,Request
from pydantic import BaseModel,Field
from .projection import decision_view,counts,digest

class Finalize(BaseModel):
    snapshot_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    evidence_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')

def create_router(connect,read_access,review_access,*,contract=None,enable_writes=False,allowed_ids=()):
    router=APIRouter(prefix='/api/v1/transfer-qa')
    snapshot_cache=VersionedTransferSnapshot()
    def rows(conn):
        evaluations=[dict(r) for r in conn.execute("SELECT e.* FROM CallEvaluations e WHERE EXISTS(SELECT 1 FROM IngestedRecordings r WHERE r.call_group_id=e.call_group_id AND UPPER(TRIM(COALESCE(r.raw_disposition,'')))='XFER') ORDER BY e.evaluation_id DESC").fetchall()]
        records={}
        for r in conn.execute("SELECT r.* FROM IngestedRecordings r WHERE EXISTS(SELECT 1 FROM CallEvaluations e WHERE e.call_group_id=r.call_group_id)").fetchall():
            records.setdefault(r['call_group_id'],[]).append(dict(r))
        audit={}
        if conn.execute("SELECT to_regclass('public.qaadjudicationevidence') AS present").fetchone()['present']:
            audit={r['evaluation_id']:json.loads(r['evidence_json'])['computed_score']['score'] for r in conn.execute('SELECT evaluation_id,evidence_json FROM QAAdjudicationEvidence').fetchall()}
        finals={}
        if conn.execute("SELECT to_regclass('public.qatransferfinaldecisions') AS present").fetchone()['present']:
            finals={r['evaluation_id']:dict(r) for r in conn.execute('SELECT * FROM QATransferFinalDecisions').fetchall()}
        result=[]
        for row in evaluations:
            if row['evaluation_id'] in audit:row['human_score']=audit[row['evaluation_id']]
            result.append(decision_view(row,records.get(row['call_group_id'],[]),contract,finals.get(row['evaluation_id'])))
        identities=Counter(tuple(r['transfer']['identity']) for r in result if r and r['transfer']['identity'])
        for item in result:
            if item and item['transfer']['identity'] and identities[tuple(item['transfer']['identity'])]>1:
                item.update(final_decision=None,finalized=False,blocked=True)
                item['blockers'].append(dict(code='duplicate_call_identity_evaluations',reason='Reconcile evaluation-to-call identity before counting or finalizing this call.'))
        return result
    def snapshot():
        conn=connect()
        try:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return snapshot_cache.get(conn, rows)
        finally:conn.rollback();conn.close()
    def render_snapshot(kind, renderer, compressed):
        conn=connect()
        try:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return snapshot_cache.render(conn, rows, kind, renderer, compressed=compressed)
        finally:conn.rollback();conn.close()
    @router.get('')
    def report(response:Response,request:Request,access=Depends(read_access)):
        def encode(items):
            payload=dict(summary=counts(items),contract=contract or {'approved':False},
                         decisions=[r for r in items if r['finalized']],
                         blockers=[{k:v for k,v in r.items() if k!='final_decision'} for r in items if r['blocked']],
                         write_enabled=enable_writes)
            return JSONResponse(content=jsonable_encoder(payload)).body
        compressed=accepts_gzip(request.headers.get('accept-encoding',''))
        headers={'Cache-Control':'no-store','Vary':'Accept-Encoding'}
        if compressed:headers['Content-Encoding']='gzip'
        return Response(render_snapshot('json', encode, compressed),media_type='application/json',headers=headers)
    @router.get('/decisions.csv')
    def export(request:Request,access=Depends(read_access)):
        def encode(items):
            output=io.StringIO();writer=csv.writer(output)
            writer.writerow(['evaluation_id','final_decision','qa_score'])
            for item in items:
                if item['finalized']:writer.writerow([item['evaluation_id'],item['final_decision'],item['general_qa_score']])
            return output.getvalue().encode('utf-8')
        compressed=accepts_gzip(request.headers.get('accept-encoding',''))
        headers={'Cache-Control':'no-store','Vary':'Accept-Encoding','Content-Disposition':'attachment; filename="transfer-final-decisions.csv"'}
        if compressed:headers['Content-Encoding']='gzip'
        return Response(render_snapshot('csv', encode, compressed),media_type='text/csv',headers=headers)
    @router.post('/{evaluation_id}/finalize')
    def finalize(evaluation_id:int,body:Finalize,request:Request,access=Depends(review_access)):
        if not enable_writes or evaluation_id not in allowed_ids:raise HTTPException(403,'Transfer finalization writes are disabled or outside the pilot')
        if not access.get('identity_verified') or access.get('mode')!='authenticated':raise HTTPException(403,'Verified reviewer session required')
        if request.headers.get('origin')!=str(request.base_url).rstrip('/'):raise HTTPException(403,'Same-origin write required')
        conn=connect()
        try:
            row=conn.execute('SELECT * FROM CallEvaluations WHERE evaluation_id=? FOR UPDATE',(evaluation_id,)).fetchone()
            if not row:raise HTTPException(404,'Evaluation not found')
            row=dict(row)
            if conn.execute("SELECT to_regclass('public.qaadjudicationevidence') AS present").fetchone()['present']:
                audit=conn.execute('SELECT evidence_json FROM QAAdjudicationEvidence WHERE evaluation_id=?',(evaluation_id,)).fetchone()
                if audit:row['human_score']=json.loads(audit['evidence_json'])['computed_score']['score']
            records=[dict(r) for r in conn.execute('SELECT * FROM IngestedRecordings WHERE call_group_id=? FOR SHARE',(row['call_group_id'],)).fetchall()]
            view=decision_view(row,records,contract)
            all_views=rows(conn)
            matching=next((v for v in all_views if v['evaluation_id']==evaluation_id),None)
            if matching and any(b['code']=='duplicate_call_identity_evaluations' for b in matching['blockers']):
                raise HTTPException(409,'Duplicate call identity requires reconciliation')
            if not view or not view['finalized']:raise HTTPException(409,'Missing evidence or policy prevents a defensible binary decision')
            if view['snapshot_sha256']!=body.snapshot_sha256 or view['evidence_sha256']!=body.evidence_sha256:raise HTTPException(409,'Evidence or decision changed; refresh')
            contract_sha=digest(contract);fingerprint=digest(dict(evaluation_id=evaluation_id,contract=contract_sha,snapshot=body.snapshot_sha256,evidence=body.evidence_sha256,decision=view['final_decision']))
            prior=conn.execute('SELECT * FROM QATransferFinalDecisions WHERE evaluation_id=?',(evaluation_id,)).fetchone()
            if prior:
                if prior['request_fingerprint']!=fingerprint:raise HTTPException(409,'Existing transfer decision is protected; an approved amendment is required')
                conn.rollback();return dict(evaluation_id=evaluation_id,final_decision=prior['decision'],idempotent=True)
            if not contract.get('approval_reference') or not contract.get('approved_by'):raise HTTPException(409,'Approved contract provenance is missing')
            conn.execute('INSERT INTO QATransferContracts(contract_sha256,version,approved_by,approval_reference,contract_json) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING',
                         (contract_sha,contract['version'],contract['approved_by'],contract['approval_reference'],json.dumps(contract,sort_keys=True)))
            conn.execute('INSERT INTO QATransferFinalDecisions(evaluation_id,decision,contract_sha256,snapshot_sha256,evidence_sha256,source_decision_json,provenance_json,request_fingerprint) VALUES(?,?,?,?,?,?,?,?)',
                (evaluation_id,view['final_decision'],contract_sha,body.snapshot_sha256,body.evidence_sha256,json.dumps(row,sort_keys=True),json.dumps(dict(reviewer=access['reviewer'],transfer=view['transfer']),sort_keys=True),fingerprint))
            conn.commit();return dict(evaluation_id=evaluation_id,final_decision=view['final_decision'],idempotent=False)
        except Exception:conn.rollback();raise
        finally:conn.close()
    return router
