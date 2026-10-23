"""Repair explicitly cited reviewed DEBT exchanges; never infer speaker roles."""
import re
from evidence_timestamps import _spoken, locate_reviewed_reply


def _ordinary_index(entry):
    if not isinstance(entry, dict) or any(entry.get(k) is not None for k in ('question_turn_index', 'question_excerpt', 'amount_turn_index')):
        return None
    indexes = [entry[k] for k in ('segment_index', 'turn_index') if entry.get(k) is not None]
    return indexes[0] if len(indexes) == 1 and type(indexes[0]) is int else None


def _answer_value(field, question, reply):
    question, reply = _spoken(question), _spoken(reply)
    # Inverted questions and qualified replies are not safe yes/no shortcuts.
    if re.search(r"\b(?:not|never|don't|isn't|aren't|haven't)\b", question):
        return None
    yes = re.fullmatch(r"(?:yes|yeah|yep|yup|yes i am)", reply)
    no = re.fullmatch(r"(?:no|nope|no i am not|no i'm not|no i am not enrolled|i am not (?:currently )?enrolled in (?:a|any) debt relief program)", reply)
    yes = yes or re.fullmatch(r"i am (?:currently )?enrolled in (?:a|any) debt relief program", reply)
    if field == 'current_enrollment':
        if not re.search(r'\b(?:are you|do you)\b.*\b(?:enrolled|taking advantage)\b.*\bdebt\b', question):
            return None
        return 'yes' if yes else 'no' if no else None
    if field == 'comparison_interest':
        if not re.search(r'\b(?:would you|are you)\b.*\binterest(?:ed)?\b.*\bcompar(?:e|ing)\b.*\bproviders?\b', question):
            return None
        return 'yes' if yes else 'no' if no else None
    if field == 'payment_status' and re.search(r'\b(?:payments?|paying|making)\b', question):
        if re.fullmatch(r"i am current on my payments", reply):
            return 'current'
        if re.fullmatch(r"(?:(?:i am|i'm) (?:making|paying) )?(?:more than (?:the )?)?minimum(?: payments)?", reply):
            return 'current'
        if re.fullmatch(r"(?:i am|i'm) behind(?: on (?:my )?payments)?", reply):
            return 'behind'
    return None


def reviewed_branch_answer(field, supplied, segments, duration):
    """Use two exact indexed citations only when the existing reviewed-turn gate passes."""
    entries = supplied.get('evidence')
    if not isinstance(entries, list) or len(entries) != 2:
        return None
    question, reply = entries
    qi, ri = _ordinary_index(question), _ordinary_index(reply)
    if qi is None or ri != qi + 1 or not 0 <= qi < ri < len(segments):
        return None
    if any(entry.get(key) is not None and entry[key] != source.get(key)
           for entry, source in ((question, segments[qi]), (reply, segments[ri]))
           for key in ('ingestion_id', 'recording_id')):
        return None
    if any(s.get('grading_authorized') is False
           or (s.get('contextual_role') or {}).get('grading_authorized') is False
           for s in (segments[qi], segments[ri])):
        return None
    if _spoken(question.get('excerpt')) != _spoken(segments[qi].get('text')):
        return None
    evidence = locate_reviewed_reply({'turn_index': ri, 'question_turn_index': qi,
        'question_excerpt': question.get('excerpt'), 'excerpt': reply.get('excerpt')}, segments, duration)
    if not evidence:
        return None
    value = _answer_value(field, question['excerpt'], reply['excerpt'])
    declared = str(supplied.get('value') or 'unknown').strip().lower()
    if value is None or declared not in (value, 'unknown'):
        return None
    return {'value': value, 'evidence': evidence,
            'rationale': 'Established from the cited complete, independently reviewed question and customer reply.',
            'validation_code': 'reviewed_branch_exchange', 'validation_status': 'verified'}


def source_reply_supports_branch(field, value, evidence):
    """Check every evidence shape; script progression never supplies an answer."""
    supported = []
    for quote in evidence:
        if quote.get('speaker_role') not in {'customer', 'homeowner'} or not quote.get('speaker_id'):
            continue
        if quote.get('role_authorized') is False:
            return False
        context = quote.get('question_context')
        if not context:
            questions = [q for q in evidence if q.get('speaker_role') == 'agent'
                         and q.get('end_seconds', float('inf')) <= quote.get('start_seconds', -1)
                         and 0 <= quote.get('start_seconds', -1) - q.get('end_seconds', float('inf')) <= 15]
            context = max(questions, key=lambda q: q['end_seconds']) if questions else None
        if context:
            source = (quote.get('ingestion_id'), quote.get('recording_id'))
            if (not any(v not in (None, '') for v in source)
                    or source != (context.get('ingestion_id'), context.get('recording_id'))
                    or context.get('speaker_role') != 'agent' or not context.get('speaker_id')
                    or context.get('role_authorized') is False
                    or context['speaker_id'] == quote['speaker_id']):
                return False
            interpreted = _answer_value(field, context.get('excerpt'), quote.get('excerpt'))
        else:
            # A complete independently attributed customer statement may supply
            # its own context. Bare yes/no never does.
            text = _spoken(quote.get('excerpt'))
            interpreted = None
            if field == 'current_enrollment':
                if re.fullmatch(r"i am not (?:currently )?enrolled in (?:a|any) debt relief program", text):
                    interpreted = 'no'
                elif re.fullmatch(r"i am (?:currently )?enrolled in (?:a|any) debt relief program", text):
                    interpreted = 'yes'
            elif field == 'payment_status':
                if re.fullmatch(r"i am behind on my payments", text):
                    interpreted = 'behind'
                elif re.fullmatch(r"i am current on my payments", text):
                    interpreted = 'current'
                elif re.fullmatch(r"i am (?:making|paying) (?:more than )?(?:the )?minimum payments", text):
                    interpreted = 'current'
            if not any(quote.get(k) not in (None, '') for k in ('ingestion_id', 'recording_id')):
                interpreted = None
        supported.append(interpreted == value)
    return bool(supported) and all(supported)
