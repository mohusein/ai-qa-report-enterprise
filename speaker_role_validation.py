"""Offline comparison against independently reviewed audio; never grades or writes a DB."""
import argparse
import hashlib
import json
import math
from pathlib import Path

ROLES = {'agent', 'homeowner', 'banker'}
MISSING = {'', 'unknown', 'unknown speaker', 'unresolved', 'speaker_unknown', 'none', 'null'}


def transcript_digest(candidate):
    # Role fixes and cluster renumbering can be evaluated against the same text/time reference.
    rows = [{k: row.get(k) for k in ('start', 'end', 'text')} for row in candidate.get('timestamps', [])]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def review_template(candidate, audio_sha256):
    return {'schema_version': 1, 'audio_sha256': audio_sha256,
            'transcript_sha256': transcript_digest(candidate), 'review_status': 'pending',
            'reviewed_by': '', 'reviewed_at': '',
            'utterances': [{'utterance_index': i, 'start': row.get('start'), 'end': row.get('end'),
                            'text': row.get('text'), 'participant_id': '', 'expected_role': ''}
                           for i, row in enumerate(candidate.get('timestamps', []))]}


def evaluate(candidate, reference, audio_sha256):
    rows = candidate.get('timestamps', [])
    errors = []
    if not rows:
        errors.append('no_candidate_utterances')
    if not reference or reference.get('review_status') != 'reviewed':
        return {'validated': False, 'errors': ['independent_audio_review_pending'], 'utterances': len(rows)}
    if reference.get('schema_version') != 1:
        errors.append('unsupported_reference_version')
    if not str(reference.get('reviewed_by') or '').strip() or not str(reference.get('reviewed_at') or '').strip():
        errors.append('reviewer_and_review_time_required')
    if reference.get('audio_sha256') != audio_sha256:
        errors.append('reference_audio_mismatch')
    if (candidate.get('speaker_attribution') or {}).get('audio_sha256') != audio_sha256:
        errors.append('candidate_audio_mismatch')
    if reference.get('transcript_sha256') != transcript_digest(candidate):
        errors.append('reference_transcript_mismatch')
    expected = reference.get('utterances') or []
    indexes = [row.get('utterance_index') for row in expected if isinstance(row, dict)]
    if (len(indexes) != len(expected) or len(expected) != len(rows)
            or any(type(i) is not int for i in indexes) or set(indexes) != set(range(len(rows)))):
        errors.append('complete_unique_utterance_review_required')
    if errors:
        return {'validated': False, 'errors': errors, 'utterances': len(rows)}
    expected = sorted(expected, key=lambda row: row['utterance_index'])
    mismatches, unknown, invalid_timing = [], [], []
    clusters, participants = {}, {}
    for i, (actual, reviewed) in enumerate(zip(rows, expected)):
        role, person = reviewed.get('expected_role'), str(reviewed.get('participant_id') or '').strip()
        if role not in ROLES or person.casefold() in MISSING:
            errors.append(f'{i}:reviewed_role_and_participant_required')
            continue
        participants.setdefault(person, set()).add(role)
        supplied = str(actual.get('speaker_role') or 'unknown').casefold()
        supplied = {'customer': 'homeowner', 'client': 'homeowner', 'operator': 'agent'}.get(supplied, supplied)
        sid = str(actual.get('speaker_id') or actual.get('speaker') or '').strip()
        if supplied not in ROLES or sid.casefold() in MISSING:
            unknown.append(i)
        elif supplied != role:
            mismatches.append(i)
        if sid.casefold() not in MISSING:
            clusters.setdefault(sid, set()).add(person)
        start, end = actual.get('start'), actual.get('end')
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start):
            invalid_timing.append(i)
    if not {'agent', 'homeowner'} <= {r.get('expected_role') for r in expected}:
        errors.append('agent_and_customer_review_required')
    if any(len(roles) != 1 for roles in participants.values()):
        errors.append('reviewed_participant_has_conflicting_roles')
    merged = sum(len(people) > 1 for people in clusters.values())
    return {'validated': not (errors or mismatches or unknown or invalid_timing or merged),
            'errors': errors, 'utterances': len(rows), 'role_mismatch_indexes': mismatches,
            'unresolved_indexes': unknown, 'invalid_timing_indexes': invalid_timing,
            'merged_identity_clusters': merged, 'scope': 'this_recording_only'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--audio', required=True, type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--reference', type=Path)
    group.add_argument('--write-template', type=Path)
    args = parser.parse_args()
    candidate = json.loads(args.candidate.read_text(encoding='utf-8-sig'))
    digest = hashlib.sha256()
    with args.audio.open('rb') as audio:
        for block in iter(lambda: audio.read(1024 * 1024), b''):
            digest.update(block)
    if args.write_template:
        # Never replace a person's completed review by accident.
        with args.write_template.open('x', encoding='utf-8') as output:
            json.dump(review_template(candidate, digest.hexdigest()), output, indent=2, ensure_ascii=False)
        print('Pending review template created. No roles have been verified.')
        return 0
    result = evaluate(candidate, json.loads(args.reference.read_text(encoding='utf-8-sig')), digest.hexdigest())
    print(json.dumps(result))
    return 0 if result['validated'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
