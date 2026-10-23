"""Replay cached reviews through current safeguards; write an auditable LOCAL result only."""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from program_calibration import validate_debt_branch_answers
from transcript_hold_review import (AGENT_ONLY, VERSION, aggregate, apply_candidates, normalize_proposals,
                                    normalize_approvals, source_segments, suffix)
from review_backlog import manual


def replay(original, baseline, run, segments, transcript):
    pending = [x['criterion_id'] for x in baseline['criteria'] if x['status'] == 'review_required']
    proposals, approvals = [], {}
    branches = validate_debt_branch_answers(baseline.get('branch_answers'), segments, None, transcript=transcript)
    branch_conflicts=[]
    response = run.get('proposal_response') or {}
    if response:
        # A later run may include a criterion resolved by the improved replay of an earlier run.
        raw = [x for x in response.get('criteria', []) if x['criterion_id'] in pending]
        proposals = normalize_proposals(raw, pending)
        candidate_ids = {x['criterion_id'] for x in proposals if x['status'] != 'review_required'}
        semantic = [x for x in run.get('semantic_response', {}).get('criteria', [])
                    if x['criterion_id'] in candidate_ids]
        approvals = normalize_approvals(semantic, candidate_ids)
        validated = validate_debt_branch_answers(response.get('branch_answers'), segments, None, transcript=transcript)
        for field, value in validated.items():
            if value.get('validation_status') == 'verified':
                previous = branches.get(field, {})
                if previous.get('validation_status') == 'verified' and previous['value'] != value['value']:
                    branch_conflicts.append(field)
                    branches[field] = {'value': 'unknown', 'validation_status': 'unresolved',
                                       'validation_code': 'conflicting_review_branch_answers'}
                else:
                    branches[field] = value
            elif branches.get(field, {}).get('validation_status') != 'verified':
                branches[field] = value
    proposals = [x for x in proposals if suffix(x['criterion_id']) != 'SAVINGS_TIMELINE']
    for cid in pending:
        if suffix(cid) == 'SAVINGS_TIMELINE':
            proposals.append({'criterion_id': cid, 'status': 'not_applicable', 'points_earned': None,
                              'evidence': [], 'rationale': 'The approved rubric makes timeline wording optional.'})
    after, changes, blocked = apply_candidates(baseline, proposals, branches, segments, transcript, approvals)
    if branch_conflicts:
        after.setdefault('review_flags', []).append({'criterion_id':'GLOBAL_LOCAL_BRANCH_CONFLICT',
            'status':'review_required','description':'Conflicting source-backed branch interpretations',
            'fields':branch_conflicts})
    roles = {s.get('speaker_role') for s in segments}
    for cid in pending:
        if cid not in blocked and not any(x['criterion_id'] == cid for x in changes):
            blocked[cid] = ('source_speaker_role_unresolved' if 'agent' not in roles or
                           not roles.intersection({'customer', 'homeowner'}) and suffix(cid) not in AGENT_ONLY
                           else 'independent_transcript_review_still_pending')
    return after, changes, blocked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--reviews', type=Path, required=True)
    parser.add_argument('--repair', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--adjudications', type=Path)
    args = parser.parse_args()
    raw = args.source.read_bytes();snapshot = json.loads(raw.decode('utf-8-sig'))
    adjudications = json.loads(args.adjudications.read_text()) if args.adjudications else []
    args.output.mkdir(parents=True, exist_ok=False)
    connection = sqlite3.connect(args.output/'local-regraded-calls.private.sqlite')
    connection.execute('CREATE TABLE CallReview(evaluation_id INTEGER PRIMARY KEY, original_row_json TEXT NOT NULL, original_grade_json TEXT NOT NULL, analysis_json TEXT NOT NULL, changes_json TEXT NOT NULL, blocked_json TEXT NOT NULL)')
    connection.execute('CREATE TABLE OriginalReviewHistory(row_index INTEGER PRIMARY KEY, review_json TEXT NOT NULL)')
    connection.execute('CREATE TABLE ReviewManifest(manifest_json TEXT NOT NULL)')
    results=[]
    for row in snapshot['evaluations']:
        assert row['source_dialer'] == 'vicidial_blue'
        eid=row['evaluation_id'];original=json.loads(row['grading_json']);after=deepcopy(original)
        segments=source_segments(snapshot['recordings'], row['call_group_id'])
        transcript=row.get('transcription_text') or '\n'.join(s.get('text','') for s in segments)
        blocked={};run_paths=[]
        human = manual(row) or row.get('reviewed_by') or row.get('reviewed_at') or any(
            r['evaluation_id']==eid for r in snapshot.get('reviews', []))
        if not human:
            for directory in (args.reviews,args.repair):
                path=directory/f'{eid}.private.json'
                if not path.exists():continue
                run=json.loads(path.read_text());assert run['original_row']==row
                after,_,codes=replay(original,after,run,segments,transcript)
                blocked.update(codes);run_paths.append(str(path))
            for adjudication in adjudications:
                if adjudication['evaluation_id'] != eid:continue
                assert adjudication['expected_source_fingerprint']==snapshot['source_fingerprints'][row['call_group_id']]
                assert adjudication['expected_original_grade_sha256']==hashlib.sha256(row['grading_json'].encode()).hexdigest()
                candidate=adjudication['criterion'];cid=candidate['criterion_id']
                if next(x for x in after['criteria'] if x['criterion_id']==cid)['status']=='review_required':
                    after,_,codes=apply_candidates(after,[candidate],after.get('branch_answers',{}),segments,transcript,
                                                  {cid:adjudication['review']})
                    blocked.update(codes)
        changes=[]
        for old,new in zip(original['criteria'],after['criteria']):
            assert old['criterion_id']==new['criterion_id'] and old['points']==new['points']
            if old['status']!='review_required':assert old==new
            if old['status']!=new['status'] or old.get('points_earned')!=new.get('points_earned'):
                assert old['status']=='review_required'
                changes.append({'criterion_id':new['criterion_id'],'before_status':old['status'],
                                'status':new['status'],'points_before':old.get('points_earned'),
                                'points_earned':new.get('points_earned'),'points':new['points']})
        analysis=aggregate(original,after,changes) if changes else original
        pending={x['criterion_id'] for x in analysis['criteria'] if x['status']=='review_required'}
        blocked={cid:blocked.get(cid,'human_review_preserved' if human else 'independent_transcript_review_still_pending') for cid in pending}
        item={'evaluation_id':eid,'analysis':analysis,'changes':changes,'blocked':blocked,
              'original_grades_and_reviews_preserved':True,'review_inputs':run_paths,'production_write':False}
        (args.output/f'{eid}.private.json').write_text(json.dumps(item,ensure_ascii=False,indent=2))
        connection.execute('INSERT INTO CallReview VALUES(?,?,?,?,?,?)',(eid,json.dumps(row),json.dumps(original),
                           json.dumps(analysis),json.dumps(changes),json.dumps(blocked)))
        results.append(item)
    for index,review in enumerate(snapshot.get('reviews',[])):
        connection.execute('INSERT INTO OriginalReviewHistory VALUES(?,?)',(index,json.dumps(review)))
    summary={'version':VERSION,'calls':len(results),'calls_changed':sum(bool(r['changes']) for r in results),
             'holds_resolved':sum(len(r['changes']) for r in results),
             'results':dict(Counter(r['analysis']['overall_status'] for r in results)),
             'remaining_block_codes':dict(Counter(code for r in results for code in r['blocked'].values())),
             'finalized_calls':[{'evaluation_id':r['evaluation_id'],'result':r['analysis']['overall_status'],
                                'score':r['analysis']['score']} for r in results if r['analysis']['overall_status']!='REVIEW_REQUIRED'],
             'review_records_preserved':len(snapshot.get('reviews',[])),
             'source_sha256':hashlib.sha256(raw).hexdigest(),'production_writes':0,
             'original_grades_and_human_reviews_exactly_preserved':True,'historical_weights_preserved':True}
    connection.execute('INSERT INTO ReviewManifest VALUES(?)',(json.dumps(summary),));connection.commit()
    assert connection.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert connection.execute('SELECT count(*) FROM CallReview').fetchone()[0]==len(snapshot['evaluations'])
    for eid,original_row in connection.execute('SELECT evaluation_id,original_row_json FROM CallReview'):
        assert json.loads(original_row)==next(r for r in snapshot['evaluations'] if r['evaluation_id']==eid)
    restored=[json.loads(r[0]) for r in connection.execute('SELECT review_json FROM OriginalReviewHistory ORDER BY row_index')]
    assert restored==snapshot.get('reviews',[])
    connection.close();assert args.source.read_bytes()==raw
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))


if __name__=='__main__':main()
