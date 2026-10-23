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
        original_form = re.search(r'\b(?:are you|do you)\b.*\b(?:enrolled|taking advantage)\b.*\bdebt\b', question)
        program_form = re.search(r'\b(?:are you|do you)\b.*\b(?:using|working with)\b.*\bdebt (?:relief|settlement|management|program)\b', question)
        if not (original_form or program_form):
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
        # A yes/no answer to one payment state has a definite meaning. An
        # either/or current-versus-behind question still cannot use this shortcut.
        if (yes or no) and not re.search(r'\bor\b', question):
            subject = r"\b(?:are you|you're|you are) (?:currently |still )?"
            current = bool(re.search(subject + r'(?:making|paying) (?:your |the )?minimum payments?\b|'
                                     + subject + r'(?:current|up to date) (?:on|with) (?:your |the )?payments?\b', question))
            # A bounded colloquial single question can omit "are". Require
            # the entire form so why/alternative/qualified questions cannot use it.
            current = current or bool(re.fullmatch(
                r"(?:okay )?you (?:currently |still )?(?:making|paying) "
                r"(?:your |the )?(?:current )?minimum payments?"
                r"(?: on (?:the )?[0-9]+(?:[,.][0-9]+)* (?:in (?:the )?)?credit cards?)?", question))
            behind = bool(re.search(subject + r'(?:a little )?behind\b', question))
            if current and not behind:
                # "No" to minimum payments could mean paying more, rather than behind.
                return 'current' if yes else None
            if behind and not current:
                return 'behind' if yes else 'current' if no else None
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


def _payment_statement_value(excerpt):
    """Only explicit first-person declarations can stand without question context."""
    if '?' in str(excerpt):
        return None
    text = _spoken(excerpt)
    if re.fullmatch(r"(?:all )?my payments are (?:current|up to date)", text):
        return 'current'
    if re.fullmatch(r"(?:(?:i am|i'm) ){1,3}(?:making|taking|paying) my payments "
                    r"(?:and )?all my payments are (?:current|up to date)", text):
        return 'current'
    if re.fullmatch(r"(?:i am|i'm) (?:current|up to date) on my payments", text):
        return 'current'
    if re.fullmatch(r"(?:i am|i'm) (?:making|paying) (?:more than (?:the )?)?minimum(?: payments)?", text):
        return 'current'
    if re.fullmatch(r"(?:i am|i'm) behind on my payments", text):
        return 'behind'
    return None


def source_reply_supports_branch(field, value, evidence):
    """A located short reply still has to mean the declared branch answer."""
    if field == 'payment_status':
        proofs = []
        for quote in evidence:
            if quote.get('speaker_role') not in {'customer', 'homeowner'}:
                continue
            if quote.get('evidence_match_method') in {'source_question_reply', 'reviewed_question_reply'}:
                proof = _answer_value(field, (quote.get('question_context') or {}).get('excerpt'),
                                      quote.get('excerpt'))
                if proof is None:
                    return False
            else:
                proof = _payment_statement_value(quote.get('excerpt'))
            if proof is not None:
                proofs.append(proof)
        return bool(proofs) and all(proof == value for proof in proofs)
    replies = [quote for quote in evidence
               if quote.get('evidence_match_method') == 'source_question_reply']
    # Location alone is not evidence that the customer supplied a branch answer.
    # Unknown, agent and specialist voices cannot authorize conditional exclusions.
    if not any(quote.get('speaker_role') in {'customer', 'homeowner'} for quote in evidence):
        return False
    return all(_answer_value(field, (quote.get('question_context') or {}).get('excerpt'),
                             quote.get('excerpt')) == value for quote in replies)
