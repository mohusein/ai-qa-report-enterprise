"""Local, selective review of saved holds. Never connects to a source database."""
from copy import deepcopy
from dataclasses import replace
import math
import re

VERSION = 'local-blue-remaining-170-v1'
AGENT_ONLY = {'INTRO_IDENTITY', 'RECORDED_LINE', 'STATE_PROGRAM_CONTEXT', 'CURRENT_ENROLLMENT', 'EMAIL',
              'ENROLLED_PROVIDER', 'COMPARE_INTEREST', 'ENROLLED_UNSETTLED_AMOUNT',
              'CREDIT_CARD_AMOUNT', 'MONTHS_BEHIND'}
CONDITIONAL = {
    'ENROLLED_PROVIDER': [('current_enrollment', 'yes')],
    'COMPARE_INTEREST': [('current_enrollment', 'yes')],
    'ENROLLED_UNSETTLED_AMOUNT': [('current_enrollment', 'yes'), ('comparison_interest', 'yes')],
    'CREDIT_CARD_AMOUNT': [('current_enrollment', 'no')],
    'UNSECURED_LOAN_AMOUNT': [('current_enrollment', 'no')],
    'PAYMENT_STATUS': [('current_enrollment', 'no')],
    'MONTHS_BEHIND': [('current_enrollment', 'no'), ('payment_status', 'behind')],
    'INCOME': [('current_enrollment', 'no')],
}


def suffix(cid):
    return cid.split('_', 1)[1]


def normalize_proposals(raw, expected_ids):
    """Keep a malformed individual decision pending without losing unrelated findings."""
    buckets = {cid: [] for cid in expected_ids}
    for item in raw:
        if item.get('criterion_id') not in buckets:
            raise ValueError('Unexpected criterion in model output')
        buckets[item['criterion_id']].append(item)
    result = []
    for cid, values in buckets.items():
        if values and all(value == values[0] for value in values):
            result.append(values[0])
        else:
            result.append({'criterion_id': cid, 'status': 'review_required', 'points_earned': None,
                           'evidence': [], 'rationale': 'Missing or conflicting model decisions remain pending.'})
    return result


def normalize_approvals(raw, expected_ids):
    buckets = {cid: [] for cid in expected_ids}
    for item in raw:
        if item.get('criterion_id') not in buckets:
            raise ValueError('Unexpected semantic-verification criterion')
        buckets[item['criterion_id']].append(item)
    return {cid: values[0] if values and all(value == values[0] for value in values)
            else {'criterion_id': cid, 'supported': False,
                  'reason': 'Missing or conflicting semantic decisions remain pending.'}
            for cid, values in buckets.items()}


def snapshot_profile(profile, grade):
    saved = {x['criterion_id']: x for x in grade['criteria']}
    if set(saved) != {c.criterion_id for c in profile.criteria}:
        raise ValueError('Snapshot criterion IDs differ from approved profile')
    return replace(profile, criteria=tuple(replace(c, points=saved[c.criterion_id]['points'])
                                          for c in profile.criteria))


def branch_applicability(cid, branches):
    requirements = CONDITIONAL.get(suffix(cid))
    if not requirements:
        return True
    values = [branches.get(field, {}).get('value', 'unknown')
              if branches.get(field, {}).get('validation_status') == 'verified' else 'unknown'
              for field, _ in requirements]
    if any(value != 'unknown' and value != expected
           for value, (_, expected) in zip(values, requirements)):
        return False
    if 'unknown' in values:
        return None
    return True


def source_segments(recordings, group):
    import json
    result = []
    members = sorted((r for r in recordings if r['call_group_id'] == group),
                     key=lambda r: (str(r.get('call_started_at') or ''), r['ingestion_id']))
    for r in members:
        raw = json.loads(r.get('transcription_segments_json') or '[]')
        if isinstance(raw, dict):
            raw = raw.get('segments', [])
        for turn in raw:
            result.append({**turn, 'ingestion_id': r['ingestion_id'], 'recording_id': r.get('record_id')})
    return result


def clarification_context(candidate, segments):
    """Add an exact intervening staff clarification, without relocating any reply."""
    from evidence_timestamps import _spoken, _source_question_text
    patterns = {
        'UNSECURED_LOAN_AMOUNT': r'\b(?:unsecured|personal|payday|signature) loans?\b',
        'INCOME': r'\bincome\b',
        'CREDIT_CARD_AMOUNT': r'\bcredit[ -]?cards?\b',
    }
    pattern = patterns.get(suffix(candidate['criterion_id']))
    if not pattern:
        return candidate
    repaired = deepcopy(candidate);quotes = []
    for entry in candidate.get('evidence') or []:
        index = entry.get('segment_index')
        if type(index) is int and 0 < index < len(segments):
            reply = segments[index];previous = segments[index-1]
            exact_short = (_spoken(entry.get('excerpt')) == _spoken(reply.get('text'))
                           and len(_spoken(reply.get('text')).split()) < 3)
            # Only bridge the explicitly cited question and a contiguous, same-voice
            # agent clarification. Never look backwards through another answer.
            cited = quotes[-1] if quotes else {}
            qi = cited.get('segment_index')
            if (exact_short and reply.get('speaker_role') in {'customer','homeowner'}
                    and type(qi) is int and 0 <= qi < index-1 and index-qi <= 4
                    and re.search(pattern, _spoken(cited.get('excerpt')))
                    and re.search(pattern, _spoken(previous.get('text')))
                    and _source_question_text(previous.get('text'))
                    and not re.search(r"\b(?:not|never|don't|isn't|aren't)\b", _spoken(previous.get('text')))
                    and all(s.get('speaker_role') == 'agent' and s.get('speaker_id')
                            and s.get('speaker_id') == previous.get('speaker_id')
                            and (s.get('ingestion_id'),s.get('recording_id')) ==
                                (reply.get('ingestion_id'),reply.get('recording_id'))
                            for s in segments[qi:index])):
                quotes.append({'segment_index':index-1,'excerpt':previous['text']})
                repaired.setdefault('citation_context_repairs',[]).append(index-1)
        quotes.append(deepcopy(entry))
    repaired['evidence']=quotes
    return repaired


def apply_candidates(grade, proposals, branches, segments, transcript, approvals):
    from evidence_timestamps import validate_criterion_evidence
    from criterion_credit import finalize_question_credit
    after = deepcopy(grade)
    saved = {x['criterion_id']: x for x in after['criteria']}
    changes, blocked = [], {}
    seen = set()
    protected_conflict = any(
        x['status'] != 'review_required' and suffix(x['criterion_id']) in CONDITIONAL
        and ((x['status'] == 'not_applicable' and branch_applicability(x['criterion_id'], branches) is True)
             or (x['status'] in {'pass', 'fail'} and branch_applicability(x['criterion_id'], branches) is False))
        for x in saved.values())
    order = {cid: index for index, cid in enumerate(saved)}
    for proposed in sorted(proposals, key=lambda x: order.get(x.get('criterion_id'), len(order))):
        cid = proposed.get('criterion_id')
        if cid in seen:
            raise ValueError('Duplicate proposed criterion')
        seen.add(cid)
        original = saved.get(cid)
        if not original or original['status'] != 'review_required':
            raise ValueError('Proposal attempts to change a protected finding')
        status = proposed.get('status')
        if status == 'review_required':
            blocked[cid] = 'transcript_review_still_uncertain'
            continue
        name = suffix(cid)
        applicability = branch_applicability(cid, branches)
        optional = name == 'SAVINGS_TIMELINE'
        if not optional and protected_conflict and name in CONDITIONAL:
            blocked[cid] = 'branch_conflicts_with_protected_finding'
            continue
        if not optional and ((name in CONDITIONAL and applicability is None)
                             or status == 'not_applicable' and applicability is not False
                             or status != 'not_applicable' and applicability is False):
            blocked[cid] = 'unsupported_conditional_applicability'
            continue
        if name == 'DISQUALIFICATION_ACCURACY':
            # A numeric customer fact is not itself a complete eligibility decision.
            # Preserve this hold until the other qualification findings are settled.
            prereqs = [x for x in after['criteria'] if suffix(x['criterion_id']) in
                       {'STATE_VERIFIED', 'CREDIT_CARD_AMOUNT', 'UNSECURED_LOAN_AMOUNT',
                        'INCOME', 'PAYMENT_STATUS', 'BRANCH_ACCURACY', 'DATA_ACCURACY'}]
            enrollment = branches.get('current_enrollment', {})
            comparison = branches.get('comparison_interest', {})
            if (enrollment.get('validation_status') != 'verified'
                    or enrollment.get('value') not in {'yes', 'no'}
                    or enrollment.get('value') == 'yes' and
                    (comparison.get('validation_status') != 'verified' or comparison.get('value') == 'unknown')):
                blocked[cid] = 'qualification_branch_unresolved'
                continue
            if any(x['status'] == 'review_required' for x in prereqs):
                blocked[cid] = 'qualification_prerequisites_unresolved'
                continue
        if name == 'BRANCH_ACCURACY':
            enrollment = branches.get('current_enrollment', {})
            field = 'comparison_interest' if enrollment.get('value') == 'yes' else 'payment_status'
            if (enrollment.get('validation_status') != 'verified'
                    or enrollment.get('value') not in {'yes', 'no'}
                    or branches.get(field, {}).get('validation_status') != 'verified'):
                blocked[cid] = 'script_path_customer_answers_unresolved'
                continue
        if not optional and approvals.get(cid, {}).get('supported') is not True:
            blocked[cid] = 'independent_semantic_review_not_supported'
            continue
        weight = original['points']
        earned = proposed.get('points_earned')
        if status != 'not_applicable' and (
                not isinstance(earned, (int, float)) or isinstance(earned, bool)
                or not math.isfinite(earned) or not 0 <= earned <= weight
                or status == 'fail' and earned != 0 or status == 'pass' and weight > 0 and earned <= 0):
            blocked[cid] = 'invalid_snapshot_points'
            continue
        candidate = deepcopy(original)
        # Remove stale rejection metadata only after a replacement has been independently reviewed.
        for key in ('semantic_validation', 'rule_validation', 'branch_blockers', 'original_evidence',
                    'unverified_evidence', 'evidence_validation_warning', 'evidence_validation_reason',
                    'evidence_validation_code', 'evidence_validation_details'):
            candidate.pop(key, None)
        candidate.update(deepcopy(proposed))
        candidate.update(points=weight, result=status.upper(), reason=proposed.get('rationale', ''))
        if grade['program'] == 'IDRDEBT' and name == 'DISQUALIFICATION_ACCURACY':
            from calibration_profiles.idrdebt import PROFILE
            policy = next(c for c in PROFILE.criteria if c.criterion_id == cid)
            candidate.update(rule=policy.rule, program_rule=policy.rule, local_policy_version=PROFILE.version)
        if name == 'BRANCH_ACCURACY' and status == 'pass' and candidate.get('evidence'):
            # These answers already passed the source/customer-proof branch gate.
            # Include them explicitly rather than rejecting a staff-only path citation
            # merely because its separately validated customer context was omitted.
            context = []
            for field in ('current_enrollment', 'comparison_interest', 'payment_status'):
                answer = branches.get(field, {})
                if answer.get('validation_status') == 'verified':
                    context.extend(deepcopy(answer.get('evidence', [])))
            candidate['evidence'] = list(candidate.get('evidence') or []) + context
            candidate['local_branch_context_included'] = True
        validated, error = validate_criterion_evidence(candidate, segments, None, transcript=transcript)
        if error == 'excerpt_mismatch':
            repaired = clarification_context(candidate, segments)
            if repaired != candidate:
                validated, error = validate_criterion_evidence(repaired, segments, None, transcript=transcript)
        if error:
            blocked[cid] = error
            continue
        evidence = validated.get('evidence') or []
        roles = {q.get('speaker_role') for q in evidence}
        if status != 'not_applicable' and (not roles or not roles <= {'agent', 'customer', 'homeowner', 'banker'}):
            blocked[cid] = 'source_speaker_role_unresolved'
            continue
        if status != 'not_applicable' and (name in AGENT_ONLY and 'agent' not in roles
                or name not in AGENT_ONLY and not roles.intersection({'customer', 'homeowner'})):
            blocked[cid] = 'required_actor_not_in_source_evidence'
            continue
        if status == 'not_applicable':
            validated['points_earned'] = None
        else:
            finalize_question_credit(validated)
        if validated['status'] == 'review_required':
            blocked[cid] = 'credit_validation_unresolved'
            continue
        validated['local_hold_review'] = {'version': VERSION, 'semantic_review': approvals.get(cid),
                                        'original_status': original['status']}
        saved[cid] = validated
        after['criteria'] = [saved[x['criterion_id']] for x in after['criteria']]
        changes.append({'criterion_id': cid, 'status': validated['status'],
                        'points_earned': validated.get('points_earned'), 'points': weight})
    # Never change a known finding or migrate historical weights to current profile weights.
    for original, updated in zip(grade['criteria'], after['criteria']):
        assert original['points'] == updated['points']
        if original['status'] != 'review_required':
            assert original == updated
    after['branch_answers'] = deepcopy(branches)
    return after, changes, blocked


def aggregate(original, after, changes):
    from final_result import determine_final_result, pass_rate_credit
    criteria = after['criteria']
    ids = {x['criterion_id'] for x in criteria}
    extra = [deepcopy(x) for x in original.get('review_flags', [])
             if (x.get('criterion_id') or x.get('key')) not in ids]
    for flag in after.get('review_flags', []):
        if (flag.get('criterion_id') or flag.get('key')) not in ids and flag not in extra:
            extra.append(deepcopy(flag))
    reviews = extra + [x for x in criteria if x['status'] == 'review_required']
    applicable = [x for x in criteria if x['status'] != 'not_applicable' and x['points'] > 0]
    earned = sum(x.get('points_earned') or 0 for x in applicable)
    available = sum(x['points'] for x in applicable)
    score = round(earned / available * 100, 2) if not reviews and available else None
    overall = 'REVIEW_REQUIRED' if reviews or not available else determine_final_result(score)
    if changes and 'approved_deployment' in after:
        after['prior_approved_deployment'] = after.pop('approved_deployment')
    after.update(score=score, overall_status=overall, pass_rate_credit=pass_rate_credit(overall),
                 review_required=overall == 'REVIEW_REQUIRED', review_flags=reviews,
                 passed_requirements=[x for x in criteria if x['status'] == 'pass'],
                 not_applicable_requirements=[x for x in criteria if x['status'] == 'not_applicable'],
                 critical_failures=[x for x in criteria if x['status'] == 'fail' and x.get('severity') == 'critical'],
                 points_earned=earned, points_available=available, grading_version=VERSION,
                 summary=f'Local transcript review: {overall}; {earned:g}/{available:g} points; {len(reviews)} holds.',
                 local_hold_review={'version': VERSION, 'changes': changes, 'local_only': True})
    return after
