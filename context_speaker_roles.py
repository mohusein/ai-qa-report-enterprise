"""Explainable contextual role hypotheses; never grant grading authorization."""
import math
import re

from speaker_roles import _speaker_identity

STAFF = {'agent', 'banker'}
FINANCE = re.compile(r'\b(?:credit cards?|debt|loans?|income|payments?|employed|working|residen\w*|living|enrolled|relief program)\b', re.I)
QUESTION = re.compile(r'\b(?:how much|how many|do you|are you|you (?:still|currently)|is that correct|correct\?|right\?)', re.I)
HANDOFF = re.compile(r'\b(?:bring|get|connect|transfer|pull)\b[^.!?]{0,100}\b(?:specialists?|bankers?|agents?)\b[^.!?]{0,60}\b(?:line|online|on|over)\b', re.I)
GREETING = re.compile(r"^\s*(?:(?:hi|hello|hey|afternoon|good afternoon|good morning)[, ]+)?(?:my name(?: is|'s)|this is|i am|i'm)\s+([A-Za-z]+)\b", re.I)
REPORTED = re.compile(r'\b(?:she said|he said|they said|you said|was asked|told me|asked me)\b', re.I)
ANSWER = re.compile(r"^(?:yes|yeah|yep|no|nope|about\s+\d+|\d+|i(?:'m| am| have| do| don)|my\s+(?:debt|income|loan|payment))\b", re.I)


def _valid(turn):
    start, end = turn.get('start'), turn.get('end')
    return (type(start) in (int, float) and type(end) in (int, float)
            and math.isfinite(start) and math.isfinite(end) and 0 <= start < end)


def infer_context_roles(result, metadata):
    """Add hypotheses separately from speaker_role and acoustic speaker IDs.

    No remaining-voice complement, question-count shortcut, inferred legal
    identity, timestamp repair, or promotion to reviewed/verified attribution.
    Human reviews are authoritative. Collisions block propagation; direct
    contradictory evidence is retained for review without resolving the role.
    """
    turns = result.get('timestamps') or []
    audit = result.get('speaker_attribution') or {}
    if (not turns or audit.get('review_status') == 'reviewed'
            or (audit.get('reviewed_by') and audit.get('method') in {'reviewed_recording', 'reviewed_utterances'})):
        return result
    source_ok = metadata.get('agent_correlation_status') == 'RESOLVED'
    name = str(metadata.get('agent_name') or '').strip()
    first = (name.split(',', 1)[1].strip().split()[0] if ',' in name and name.split(',', 1)[1].strip()
             else name.split()[0] if name else '')
    collision_ids = {x.get('speaker_id') for x in audit.get('identity_collisions', [])}
    anchors = set()
    for turn in turns:
        sid = _speaker_identity(turn)
        text = str(turn.get('text') or '')
        if not sid or not _valid(turn) or sid in collision_ids:
            continue
        if turn.get('speaker_role') == 'agent':
            anchors.add(sid)
        if not source_ok or not first or REPORTED.search(text):
            continue
        intro = GREETING.search(text)
        compact = re.match(r'\s*' + re.escape(first) + r'\s+here\b', text, re.I)
        if (((intro and intro.group(1).casefold() == first.casefold()) or compact)
                and re.search(r'\brecorded\s+line\b', text, re.I)
                and re.search(r'\b(?:with|from|group|company)\b', text, re.I)):
            anchors.add(sid)
    # Competing staff identities are not resolved by counting questions.
    if len(anchors) != 1:
        anchors = set()
    handoffs = [t['start'] for t in turns if _valid(t)
                and _speaker_identity(t) in anchors and HANDOFF.search(str(t.get('text') or ''))]
    boundary = min(handoffs) if handoffs and metadata.get('transfer_status') == 'XFER' else None
    evidence = [[] for _ in turns]

    def propose(i, role, reasons):
        evidence[i].append({'role': role, 'signals': reasons})

    for i, turn in enumerate(turns):
        if not _valid(turn):
            continue
        text = str(turn.get('text') or '').strip()
        sid = _speaker_identity(turn)
        if not text or REPORTED.search(text):
            continue
        if sid in anchors and FINANCE.search(text) and QUESTION.search(text):
            propose(i, 'agent', ['anchored_staff_voice', 'financial_qualification_question'])
        if (sid in anchors and re.search(r"\b(?:my (?:debt )?specialist|i(?:'m| am) (?:a |the )?pre.?qualifier|our (?:debt relief )?program)\b", text, re.I)):
            propose(i, 'agent', ['anchored_staff_voice', 'staff_responsibility'])
        if i:
            previous = turns[i - 1]
            previous_text = str(previous.get('text') or '')
            if (_valid(previous) and _speaker_identity(previous) in anchors
                    and sid and sid != _speaker_identity(previous)
                    and 0 <= turn['start'] - previous['end'] <= 8
                    and FINANCE.search(previous_text) and QUESTION.search(previous_text)
                    and not REPORTED.search(previous_text) and ANSWER.search(text)
                    and (boundary is None or turn['start'] < boundary)):
                propose(i, 'homeowner', ['anchored_staff_question', 'adjacent_distinct_voice_answer', 'financial_context'])
        introduction = GREETING.search(text)
        if (boundary is not None and turn['start'] >= boundary and introduction
                and introduction.group(1).casefold() != first.casefold()
                and re.search(r'\bhow (?:can|may) i help you\b|\bwith\s+[^.!?]{1,50}\bfinancial\b', text, re.I)):
            propose(i, 'banker', ['source_confirmed_handoff', 'direct_named_introduction', 'professional_service_greeting'])

    rows, hypotheses = [], []
    for i, (turn, candidates) in enumerate(zip(turns, evidence)):
        roles = {x['role'] for x in candidates}
        existing = turn.get('speaker_role')
        sid = _speaker_identity(turn)
        conflict = bool(candidates) and (sid in collision_ids or len(roles) != 1
                    or (existing in {'agent', 'homeowner', 'banker'} and existing not in roles))
        # A staff greeting in a voice previously used by a customer needs
        # acoustic review even when the upstream service omitted a collision.
        if 'banker' in roles and sid:
            conflict |= sid in anchors or any(
                _speaker_identity(t) == sid and
                (t.get('speaker_role') in {'homeowner', 'customer'}
                 or any(candidate['role'] == 'homeowner' for candidate in evidence[j]))
                for j, t in enumerate(turns[:i]))
        role = next(iter(roles)) if len(roles) == 1 and not conflict else 'unknown'
        contextual = {'role': role, 'status': 'conflict' if conflict else 'inferred' if candidates else 'insufficient_evidence',
                      'evidence': candidates, 'grading_authorized': False}
        rows.append(dict(turn, contextual_role=contextual))
        hypotheses.append(dict(contextual, utterance_index=i))
    return dict(result, timestamps=rows, speaker_attribution=dict(audit,
                context_role_analysis={'version': 1, 'status': 'inferred_only',
                                       'grading_authorized': False, 'utterances': hypotheses}))
