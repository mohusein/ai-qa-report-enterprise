"""Repair explicitly cited reviewed DEBT exchanges; never infer speaker roles."""
import re
from evidence_timestamps import _spoken, locate_reviewed_reply


def _ordinary_index(entry):
    if not isinstance(entry, dict) or any(entry.get(k) is not None for k in ('question_turn_index', 'question_excerpt', 'amount_turn_index')):
        return None
    indexes = [entry[k] for k in ('segment_index', 'turn_index') if entry.get(k) is not None]
    return indexes[0] if len(indexes) == 1 and type(indexes[0]) is int else None


def enrollment_question(text):
    """Recognize the act of asking about present debt-program enrollment."""
    raw = str(text or '').strip()
    text = _spoken(raw)
    if re.search(r"\b(?:you're|you are)\b", text) and not raw.endswith('?'):
        return False
    return bool(re.fullmatch(
        r"(?:(?:okay|ok|and|so|now) )*(?:are you|you're|you are|have you) "
        r"(?:currently |already |still )?(?:(?:enrolled in|using|in|taking advantage of) "
        r"(?:a |any |an existing |another )?debt relief program(?: right now| currently)?|"
        r"enrolled in (?:a |any )?debt relief program yet)", text))


def _enrollment_statement(text):
    if '?' in str(text or ''):
        return None
    text = _spoken(text)
    if re.fullmatch(r"i(?: am|'m) not (?:currently |already )?(?:enrolled in|in|using) (?:a|any) debt relief program", text):
        return 'no'
    if re.fullmatch(r"i(?: am|'m) (?:currently |already |still )?(?:enrolled in|in|using) (?:a|an existing|another) debt relief program", text):
        return 'yes'
    return None


def _enrollment_source_values(text):
    """Read complete source sentences, retaining questions and qualifications."""
    sentences = re.findall(r'[^.!?]+[.!?]?', str(text or ''))
    values = set()
    for index, sentence in enumerate(sentences):
        value = _enrollment_statement(sentence)
        if value is None:
            continue
        # A following qualification/correction cannot be cropped away either.
        following = _spoken(sentences[index + 1]) if index + 1 < len(sentences) else ''
        if re.match(r"(?:if|unless|but|however|actually|except|only|maybe)\b", following):
            continue
        values.add(value)
    return values


def _enrollment_citation_supported(quote, segments):
    """A selected declaration must remain true in its complete stored turn."""
    value = _enrollment_statement(quote.get('excerpt'))
    if value is None:
        return False
    index = quote.get('segment_index', quote.get('turn_index'))
    if type(index) is int:
        end = quote.get('end_segment_index', index)
        if type(end) is not int or not 0 <= index <= end < len(segments):
            return False
        source = ' '.join(str(t.get('text') or '') for t in segments[index:end + 1])
    else:
        from evidence_timestamps import locate_segment_excerpt, _text_order_segments
        ordered = _text_order_segments(segments, '')
        matches = []
        for start, turn in enumerate(segments):
            if not all(turn.get(k) == quote.get(k) for k in ('ingestion_id', 'recording_id', 'speaker_id')):
                continue
            located = locate_segment_excerpt({'segment_index': start, 'excerpt': quote.get('excerpt')}, ordered, None)
            if located:
                end = located[0].get('end_segment_index', start)
                matches.append(' '.join(str(t.get('text') or '') for t in segments[start:end + 1]))
        if len(matches) != 1:
            return False
        source = matches[0]
    return _enrollment_source_values(source) == {value}


def enrollment_question_proof(segments, duration):
    """Use the existing bounded indexed-span locator for split ASR questions."""
    from evidence_timestamps import validate_criterion_evidence, normalize_segments
    from evidence_contract import credit_authorized
    for index, first in enumerate(segments):
        if first.get('speaker_role') != 'agent':
            continue
        texts = []
        previous = None
        for turn in segments[index:index + 8]:
            if any(turn.get(k) != first.get(k) for k in
                   ('speaker_role', 'speaker_id', 'ingestion_id', 'recording_id')):
                break
            timed = normalize_segments([turn], duration)
            if previous and timed and not 0 <= timed[0]['start'] - previous[0]['end'] <= 15:
                break
            previous = timed
            texts.append(str(turn.get('text') or '').strip())
            excerpt = ' '.join(texts)
            if not enrollment_question(excerpt):
                continue
            proof, error = validate_criterion_evidence({'status': 'pass', 'evidence': [
                {'segment_index': index, 'excerpt': excerpt}]}, segments, duration)
            if not error and credit_authorized(proof):
                return proof
    return None


def _contextual_enrollment(question, reply):
    """A customer's current program/account context can answer enrollment."""
    if '?' in str(reply or ''):
        return None
    asked = enrollment_question(question)
    explicit = _enrollment_statement(reply)
    question, reply = _spoken(question), _spoken(reply)
    if explicit:
        return explicit
    if asked:
        if re.fullmatch(r"(?:yes|yeah|yep|yup|yes i am)", reply):
            return 'yes'
        if re.fullmatch(r"(?:no|nope|no i am not|no i'm not)", reply):
            return 'no'
    if (re.search(r"\bhow much\b.*\bunsettled\b.*\b(?:your program|enrolled in (?:your|the) program)\b", question)
            and not re.search(r"\b(?:if|would|could|not|never)\b", question)
            and re.fullmatch(r"(?:(?:okay|ok|well) )*it (?:hasn't|has not) (?:even )?started yet "
                             r"i (?:haven't|have not) made (?:a|my first) payment (?:on it)?(?: or anything)?", reply)):
        return 'yes'
    return None


def _enrollment_context_before(segments, reply_index, duration):
    """Find the bounded complete agent question immediately before a reply."""
    from evidence_timestamps import normalize_segments
    reply = segments[reply_index]
    source = (reply.get('ingestion_id'), reply.get('recording_id'))
    if not any(v not in (None, '') for v in source):
        return None
    text = []
    following = normalize_segments([reply], duration)
    voice = None
    for index in range(reply_index - 1, max(-1, reply_index - 9), -1):
        turn = segments[index]
        if (turn.get('speaker_role') != 'agent' or not turn.get('speaker_id')
                or turn.get('speaker_id') == reply.get('speaker_id')
                or voice is not None and turn.get('speaker_id') != voice
                or (turn.get('ingestion_id'), turn.get('recording_id')) != source):
            break
        voice = turn.get('speaker_id')
        timed = normalize_segments([turn], duration)
        if timed and following and not 0 <= following[0]['start'] - timed[0]['end'] <= 15:
            break
        following = timed
        text.insert(0, str(turn.get('text') or '').strip())
        question = ' '.join(text)
        value = _contextual_enrollment(question, reply.get('text'))
        if value is not None:
            return index, question, value
    return None


def contextual_enrollment_answer(segments, duration):
    """Find clear source-authorized customer facts, never staff progression."""
    from evidence_timestamps import validate_criterion_evidence
    from evidence_contract import credit_authorized
    candidates = []
    for index, turn in enumerate(segments):
        if turn.get('speaker_role') not in {'customer', 'homeowner'}:
            continue
        if not any(turn.get(k) not in (None, '') for k in ('ingestion_id', 'recording_id')):
            continue
        values = _enrollment_source_values(turn.get('text'))
        entries = [{'segment_index': index, 'excerpt': turn.get('text')}]
        if not values and index:
            context = _enrollment_context_before(segments, index, duration)
            if context is None:
                continue
            question_index, question_text, value = context
            values = {value}
            # Include short replies in conflict reconciliation only through
            # the existing independently reviewed, timed exchange gate.
            if len(_spoken(turn.get('text')).split()) < 3:
                reviewed = {'turn_index': index, 'question_turn_index': question_index,
                            'question_excerpt': question_text, 'excerpt': turn.get('text')}
                if not locate_reviewed_reply(reviewed, segments, duration):
                    continue
                entries = [reviewed]
            else:
                entries.insert(0, {'segment_index': question_index, 'excerpt': question_text})
        if not values:
            continue
        proof, error = validate_criterion_evidence({'status': 'pass', 'evidence': entries}, segments, duration)
        if error or not credit_authorized(proof):
            continue
        candidates.extend((value, proof['evidence']) for value in values)
    if not candidates:
        return None
    if len({value for value, _ in candidates}) != 1:
        return {'value': 'unknown', 'evidence': [], 'validation_status': 'unresolved',
                'conflicting_customer_evidence': [q for _, quotes in candidates for q in quotes],
                'validation_code': 'conflicting_customer_enrollment_context',
                'rationale': 'Source-authorized customer enrollment statements conflict; review is required.'}
    return {'value': candidates[0][0], 'evidence': [q for _, quotes in candidates for q in quotes],
            'validation_status': 'verified', 'validation_code': 'customer_enrollment_context',
            'rationale': 'Established from source-authorized customer enrollment statements or current-program context; question credit is evaluated separately.'}


def _answer_value(field, question, reply):
    if field == 'current_enrollment':
        if '?' in str(reply or ''):
            return None
        contextual = _contextual_enrollment(question, reply)
        if contextual:
            return contextual
    question, reply = _spoken(question), _spoken(reply)
    # Inverted questions and qualified replies are not safe yes/no shortcuts.
    if re.search(r"\b(?:not|never|don't|isn't|aren't|haven't)\b", question):
        return None
    yes = re.fullmatch(r"(?:yes|yeah|yep|yup|yes i am)", reply)
    no = re.fullmatch(r"(?:no|nope|no i am not|no i'm not|no i am not enrolled|i am not (?:currently )?enrolled in (?:a|any) debt relief program)", reply)
    yes = yes or re.fullmatch(r"i am (?:currently )?enrolled in (?:a|any) debt relief program", reply)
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
        if re.fullmatch(r"i am current on my payments", reply):
            return 'current'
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


def _payment_statement_value(excerpt):
    """Only explicit first-person declarations can stand without question context."""
    if '?' in str(excerpt):
        return None
    text = _spoken(excerpt)
    if re.fullmatch(r"(?:i am|i'm) (?:current|up to date) on my payments", text):
        return 'current'
    if re.fullmatch(r"(?:i am|i'm) (?:making|paying) (?:more than (?:the )?)?minimum(?: payments)?", text):
        return 'current'
    if re.fullmatch(r"(?:i am|i'm) behind on my payments", text):
        return 'behind'
    return None


def source_reply_supports_branch(field, value, evidence, segments=None):
    """Check every evidence shape; script progression never supplies an answer."""
    supported = []
    for quote in evidence:
        if quote.get('speaker_role') not in {'customer', 'homeowner'} or not quote.get('speaker_id'):
            continue
        if quote.get('role_authorized') is False:
            return False
        if (field == 'current_enrollment' and segments is not None
                and _enrollment_statement(quote.get('excerpt')) is not None
                and not _enrollment_citation_supported(quote, segments)):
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
                interpreted = _enrollment_statement(quote.get('excerpt'))
            elif field == 'payment_status':
                interpreted = _payment_statement_value(quote.get('excerpt'))
            if not any(quote.get(k) not in (None, '') for k in ('ingestion_id', 'recording_id')):
                interpreted = None
        supported.append(interpreted == value)
    return bool(supported) and all(supported)
