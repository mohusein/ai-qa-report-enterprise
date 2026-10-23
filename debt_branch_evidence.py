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
    no = re.fullmatch(r"(?:no|nope|no i am not|no i'm not|no i am not enrolled)", reply)
    if field == 'current_enrollment':
        if not re.search(r'\b(?:are you|do you)\b.*\b(?:enrolled|taking advantage)\b.*\bdebt\b', question):
            return None
        return 'yes' if yes else 'no' if no else None
    if field == 'comparison_interest':
        if not re.search(r'\b(?:would you|are you)\b.*\binterest(?:ed)?\b.*\bcompar(?:e|ing)\b.*\bproviders?\b', question):
            return None
        return 'yes' if yes else 'no' if no else None
    if field == 'payment_status' and re.search(r'\b(?:payments?|paying|making)\b', question):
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


def _statement_value(field, statement):
    """Recognize explicit self-reports only; no answer is inferred by absence."""
    statement = _spoken(statement)
    identity = r"i(?: am|'m) "
    if field == 'current_enrollment':
        program = r"enrolled in (?:a |any |the )?debt (?:relief |settlement )?program"
        if re.fullmatch(identity + r"(?:currently )?" + program, statement):
            return 'yes'
        if re.fullmatch(identity + r"(?:not (?:currently )?|currently not )" + program, statement):
            return 'no'
    elif field == 'comparison_interest':
        comparison = r"interested in comparing (?:debt relief )?providers?"
        if re.fullmatch(identity + comparison, statement):
            return 'yes'
        if re.fullmatch(identity + 'not ' + comparison, statement):
            return 'no'
    elif field == 'payment_status':
        if re.fullmatch(identity + r"current on (?:my )?payments", statement):
            return 'current'
        if re.fullmatch(identity + r"behind on (?:my )?payments", statement):
            return 'behind'
        if re.fullmatch(identity + r"(?:making|paying) (?:more than (?:the )?)?minimum payments", statement):
            return 'current'
    return None


def _whole_statement(quote, segments):
    """Do not let an excerpt remove a qualifier from its source sentence."""
    index = quote.get('segment_index')
    candidates = ([segments[index]] if type(index) is int and 0 <= index < len(segments)
                  else segments if index is None else [])
    words = _spoken(quote.get('excerpt'))
    matching = []
    for turn in candidates:
        if (not isinstance(turn, dict)
                or turn.get('speaker_role') != quote.get('speaker_role')
                or turn.get('speaker_id') != quote.get('speaker_id')
                or (turn.get('ingestion_id'), turn.get('recording_id')) !=
                   (quote.get('ingestion_id'), quote.get('recording_id'))):
            continue
        text = str(turn.get('text') or '')
        if f' {words} ' in f' {_spoken(text)} ':
            matching.append(words in [_spoken(sentence) for sentence in re.split(r'[.!?]+', text)])
    return bool(matching) and all(matching)


def source_reply_supports_branch(field, value, evidence, segments):
    """Require customer words establishing this branch, not just a location."""
    interpreted = []
    for quote in evidence:
        if quote.get('speaker_role') not in {'customer', 'homeowner'}:
            continue
        if quote.get('evidence_match_method') in {'source_question_reply', 'reviewed_question_reply'}:
            answer = _answer_value(field, (quote.get('question_context') or {}).get('excerpt'),
                                   quote.get('excerpt'))
            if answer is None:
                return False
        else:
            answer = _statement_value(field, quote.get('excerpt'))
            if answer is not None and not _whole_statement(quote, segments):
                return False
        if answer is not None:
            interpreted.append(answer)
    # Unrelated customer text, a model rationale, and agent statements cannot
    # establish applicability. Contradictory supported answers remain unresolved.
    return bool(interpreted) and all(answer == value for answer in interpreted)
