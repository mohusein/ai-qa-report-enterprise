"""Recover missing DEBT branch values only from explicit reviewed exchanges."""
import re

from evidence_timestamps import _spoken, locate_reviewed_reply, normalize_segments


def reviewed_branch_answers(segments, duration):
    """No model request, inferred role, missing-answer inference, or fuzzy match."""
    patterns = {
        'current_enrollment': re.compile(
            r'are you (?:currently |already )?enrolled in (?:a |any )?debt (?:relief|settlement) program'),
        'comparison_interest': re.compile(
            r'would you (?:be interested in|like to) compar(?:e|ing) (?:your |the )?(?:current )?(?:program|options|program options)'),
        'payment_status': re.compile(
            r'are you (?:currently )?(?:current|up to date) (?:or|or are you) behind (?:on|with) your payments'),
    }
    yes_no = {'yes': 'yes', 'yeah': 'yes', 'yep': 'yes', 'yes i am': 'yes',
              'no': 'no', 'nope': 'no', "no i'm not": 'no', 'no i am not': 'no'}
    payment = {'current': 'current', "i'm current": 'current', 'i am current': 'current',
               'up to date': 'current', 'behind': 'behind', "i'm behind": 'behind',
               'i am behind': 'behind'}
    usable = {t['_source_index']: t for t in normalize_segments(segments, duration)}
    candidates = {field: [] for field in patterns}
    for index, question in usable.items():
        reply = usable.get(index + 1)
        if reply is None:
            continue
        for field, pattern in patterns.items():
            if not pattern.fullmatch(_spoken(question['text'])):
                continue
            answers = payment if field == 'payment_status' else yes_no
            value = answers.get(_spoken(reply['text']))
            if value is None:
                continue
            evidence = locate_reviewed_reply({
                'turn_index': index + 1, 'question_turn_index': index,
                'question_excerpt': question['text'], 'excerpt': reply['text'],
            }, segments, duration)
            if evidence:
                candidates[field].append({'value': value, 'evidence': evidence,
                    'rationale': 'Explicit answer to a source-bound independently reviewed question.',
                    'recovery_method': 'reviewed_explicit_branch_exchange'})
    recovered = {}
    for field, matches in candidates.items():
        if len({answer['value'] for answer in matches}) == 1:
            # Retain every matching exchange, including provenance, for audit.
            recovered[field] = {**matches[0], 'evidence': [e for m in matches for e in m['evidence']]}
        elif matches:
            recovered[field] = {'value': 'unknown', 'evidence': [],
                'rationale': 'Conflicting reviewed branch answers require review.',
                'recovery_method': 'reviewed_branch_conflict'}
    return recovered
