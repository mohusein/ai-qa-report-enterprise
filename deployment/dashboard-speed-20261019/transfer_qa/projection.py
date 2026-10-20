from collections import Counter
import hashlib
import json
from qa_workflow.projection import project

TABLES={'vicidial_closer_log','vicidial_log','vicidial_agent_log'}

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
def row_digest(row):return digest({k:v for k,v in row.items() if k!='human_score'})

def transfer_evidence(records):
    candidates=[r for r in records if str(r.get('raw_disposition') or '').strip().upper()=='XFER']
    identities=[];problems=[];sources=[]
    for r in sorted(candidates,key=lambda r:r['ingestion_id']):
        try:meta=json.loads(r.get('metadata_json') or '{}')
        except (ValueError,TypeError):meta={}
        if not isinstance(meta,dict):meta={}
        source=r.get('source');lead=str(r.get('lead_id') or '')
        uid=str(r.get('source_uniqueid') or meta.get('uniqueid') or '')
        event_id=str(r.get('disposition_source_call_id') or '')
        table=r.get('disposition_source_table')
        if (not source or not lead or not uid or not r.get('record_id') or table not in TABLES
            or r.get('disposition_resolution_status')!='RESOLVED' or event_id!=uid):
            problems.append(dict(ingestion_id=r['ingestion_id'],code='missing_or_mismatched_authoritative_call_binding'))
            continue
        for key in ('uniqueid','source_call_id'):
            if meta.get(key) and str(meta[key])!=uid:
                problems.append(dict(ingestion_id=r['ingestion_id'],code='contradictory_call_identifiers'))
        if meta.get('lead_id') and str(meta['lead_id'])!=lead:
            problems.append(dict(ingestion_id=r['ingestion_id'],code='contradictory_lead_identifiers'))
        identities.append((source,lead,uid))
        sources.append(dict(ingestion_id=r['ingestion_id'],source=source,lead_id=lead,uniqueid=uid,
                            recording_id=str(r['record_id']),source_table=table,source_call_id=event_id,
                            raw_disposition='XFER',audio_sha256=r.get('checksum_sha256')))
    if len(set(identities))>1:
        problems.append(dict(code='multiple_call_identities_require_approved_leg_linkage'))
    return dict(candidate=bool(candidates),authoritative_xfer=bool(identities) and not problems,
                identity=list(identities[0]) if identities and not problems else None,
                disposition_label='XFER disposition recorded',completion='not_established',
                completion_reason='Disposition records alone do not prove initiation, attempt, live handoff completion or failure.',
                source_records=sources,provenance_blockers=problems)

def decision_view(row,records,contract=None,finalized_record=None):
    evidence=transfer_evidence(records);general=project(row)
    blockers=[]
    if not evidence['candidate']:return None
    if not evidence['authoritative_xfer']:
        blockers.append(dict(code='transfer_identity_evidence',details=evidence['provenance_blockers']))
    if not contract or contract.get('approved') is not True or not all(contract.get(k) for k in ('version','approval_reference','approved_by')):
        blockers.append(dict(code='approved_transfer_contract_missing',reason='Approve scope and mapping to the existing rubric or supply the approved transfer-specific contract.'))
    else:
        if contract.get('scope')!='authoritative_xfer_disposition' or contract.get('rubric_policy')!='unchanged_calibration':
            blockers.append(dict(code='unsupported_contract_requires_policy_implementation'))
        if contract.get('require_completion') is not False:
            blockers.append(dict(code='approved_completion_evidence_required',reason='A required completion rule needs approved evidence bindings; XFER is insufficient.'))
    if general['qa_decision'] is None:
        blockers.append(dict(code=general['decision_status'],reasons=general['reasons'],held_criteria=general['held_criteria']))
    # Existing human/general QA decisions remain visible as source decisions.
    # No unsupported contract or unresolved evidence is promoted to a final.
    outcome=general['qa_decision'] if not blockers else None
    if finalized_record:
        if finalized_record['decision'] not in ('PASS','FAIL'):raise ValueError('invalid_stored_binary_decision')
        if finalized_record.get('contract_sha256')!=digest(contract):
            blockers.append(dict(code='finalized_contract_drift_requires_review'));outcome=None
        elif finalized_record['snapshot_sha256']!=row_digest(row) or finalized_record['evidence_sha256']!=digest(evidence):
            blockers.append(dict(code='finalized_snapshot_drift_requires_review'))
            outcome=None
        elif not blockers and finalized_record['decision']!=outcome:
            blockers.append(dict(code='finalized_decision_conflict_requires_review'));outcome=None
    return dict(evaluation_id=row['evaluation_id'],final_decision=outcome,finalized=outcome is not None,
                blocked=outcome is None,blockers=blockers,transfer=evidence,
                general_qa_decision=general['qa_decision'],general_qa_score=general['qa_score'],
                existing_human_decision=general['qa_decision'] if general['decision_source']=='manual' else None,
                contract_version=contract.get('version') if contract else None,
                snapshot_sha256=row_digest(row),evidence_sha256=digest(evidence))

def counts(items):
    items=[r for r in items if r is not None]
    return dict(total_candidates=len(items),confirmed_xfer=sum(r['transfer']['authoritative_xfer'] for r in items),
                finalized=sum(r['finalized'] for r in items),pass_count=sum(r['final_decision']=='PASS' for r in items),
                fail_count=sum(r['final_decision']=='FAIL' for r in items),blocked=sum(r['blocked'] for r in items),
                blocker_counts=dict(Counter(b['code'] for r in items for b in r['blockers'])))
