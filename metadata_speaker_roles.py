"""Bind an acoustic cluster to the assigned Vicidial agent's spoken identity."""
import re
MAPPING_VERSION = 'vicidial-participant-v3.4'
_NON_NAMES = {'a', 'an', 'the', 'her', 'him', 'she', 'he', 'me', 'you', 'our', 'your', 'my', 'very', 'not', 'what', 'why', 'how', 'it', 'this', 'that'}


def transfer_handoff(text):
    """An explicit staff handoff, never qualification-question behavior."""
    return re.search(r'\b(?:bring|get|connect|transfer|pull)\b[^.!?]{0,100}\b(?:specialists?|bankers?|agents?)\b[^.!?]{0,60}\b(?:line|online|on|over)\b', text, re.I)


def professional_introductions(turns):
    """Retain spans for first-person staff introductions and recorded disclosure.

    Adjacent pieces can be joined only for the same acoustic cluster and a
    <=2 second gap. Different identities and UNKNOWN never join.
    """
    anchors = []
    for index, turn in enumerate(turns):
        if turn['speaker'] == 'UNKNOWN':
            continue
        span = [turn]
        if index + 1 < len(turns):
            following = turns[index + 1]
            if following['speaker'] == turn['speaker'] and 0 <= following['start'] - turn['end'] <= 2:
                span.append(following)
        text = ' '.join(t['text'] for t in span).replace('\u2019', "'")
        named = re.search(r"\b(?:my name(?: is|'s)|this is)\s+([A-Za-z]+)(?:\s+[A-Za-z]+)?\b", text, re.I)
        affiliation = re.search(r"\b(?:i(?:'m| am)\s+(?:calling\s+(?:you\s+)?)?(?:with|from|at)|this is\s+[A-Za-z]+(?:\s+[A-Za-z]+)?\s+(?:with|from|at))\s+[^.!?]{2,90}", text, re.I)
        recorded = re.search(r'\b(?:recorded|recording|record)\s+line\b|\b(?:all\s+)?calls?\s+(?:are|is)\s+recorded\b', text, re.I)
        if affiliation and recorded:
            prefix = re.split(r'[.!?]', text[:affiliation.start()])[-1]
            if re.search(r'\b(?:said|says|told|you|your|he|she|they)\b', prefix, re.I):
                continue
            anchors.append(dict(speaker_id=turn['speaker'], quote=text, start=turn['start'], end=span[-1]['end'],
                                event='recorded_professional_introduction', spoken_name=named.group(1) if named else None))
    return anchors


def map_metadata_roles(turns, metadata, attribution):
    """No numeric/order convention or grading-model role inference is used.

    An explicit self-introduction must match an independently supplied agent
    name. For exactly two acoustic identities the other participant is the
    customer. Transfers and unidentified additional voices stay unresolved.
    """
    name = str(metadata.get('agent_name') or '').strip()
    first = name.split(',', 1)[1].strip().split()[0] if ',' in name and name.split(',', 1)[1].strip() else (name.split()[0] if name else '')
    voices = {t['speaker'] for t in turns if t.get('speaker') != 'UNKNOWN'}
    anchors = []
    for t in turns:
        if t.get('speaker') == 'UNKNOWN' or not first:
            continue
        # Normalize punctuation only; no fuzzy names or unverified aliases.
        normalized = t['text'].replace('\u2019', "'")
        matches = re.finditer(r"\b(?:my name(?: is|'s)|this is|i am|i'm)\s+" + re.escape(first) + r"\b", normalized, re.I)
        for match in matches:
            prefix = re.split(r'[.!?]', normalized[:match.start()])[-1].strip()
            if re.search(r'\b(?:said|says|told|you|your|he|she|they|repeat|heard)\b', prefix, re.I):
                continue
            if prefix and not re.fullmatch(r'(?:(?:so[, ]+)?(?:hi|hello|hey)\b[^.!?]{0,50}|(?:(?:again|yes|well|okay|sir|ma.am)[, ]*)+)', prefix, re.I):
                continue
            anchors.append(dict(speaker_id=t['speaker'], quote=match.group(),
                                start=t['start'], end=t['end']))
        # A compact recorded-line introduction can omit "my name is".
        # Require a resolved source account, exact assigned first name, and
        # a direct opening; reported names and unverified aliases do not bind.
        compact = re.match(r'\s*(?:(?:hi|hello|hey)[, ]+)?' + re.escape(first)
                           + r'\s+here\b', normalized, re.I)
        if (compact and metadata.get('agent_username')
                and metadata.get('agent_correlation_status') == 'RESOLVED'
                and re.search(r'\brecorded\s+line\b', normalized, re.I)):
            anchors.append(dict(speaker_id=t['speaker'], quote=compact.group().strip(),
                                start=t['start'], end=t['end']))
    agents = {a['speaker_id'] for a in anchors}
    method = 'vicidial_named_self_introduction'
    professional_anchors = []
    if metadata.get('agent_username') and metadata.get('agent_correlation_status') == 'RESOLVED':
        # Account names and spoken business aliases can differ. An explicit
        # first-person professional introduction on a recorded line identifies
        # the staff role, without claiming that an alias verifies a legal name.
        # Never use qualification questions or answer content as role guesses.
        professional_anchors = professional_introductions(turns)
        # A resolved account does not verify a spoken alias or bind a mono
        # acoustic identity. Generic professional introductions may establish
        # incoming staff only after the independently anchored operator hands
        # off a source-confirmed transfer. No original-operator fallback.
    roles = {}
    if len(agents) > 1 and metadata.get('transfer_status') == 'XFER':
        operators = set()
        for t in turns:
            if t['speaker'] not in agents:
                continue
            handoff = transfer_handoff(t['text'])
            if handoff:
                operators.add(t['speaker'])
                anchors.append(dict(speaker_id=t['speaker'],quote=handoff.group(),start=t['start'],end=t['end'],event='announced_transfer'))
        if len(operators)==1:
            agents=operators
    if len(agents) == 1:
        agent = next(iter(agents))
        roles[agent] = 'agent'
        if metadata.get('transfer_status') == 'XFER':
            handoffs = [t for t in turns if t['speaker']==agent and transfer_handoff(t['text'])]
            announced_at=min((t['start'] for t in handoffs), default=float('inf'))
            first_seen={sid:min(t['start'] for t in turns if t['speaker']==sid) for sid in voices}
            if handoffs and metadata.get('agent_correlation_status')=='RESOLVED':
                announced_at=min(t['start'] for t in handoffs)
                first_seen={sid:min(t['start'] for t in turns if t['speaker']==sid) for sid in voices}
                for t in turns:
                    if t['speaker']==agent or t['speaker']=='UNKNOWN' or first_seen[t['speaker']]<announced_at:
                        continue
                    named=re.search(r"\b(?:my name(?: is|'s)|this is)\s+[A-Za-z]+",t['text'],re.I)
                    affiliation=re.search(r"\bi(?:'m| am)\s+(?:with|from|at|a)\s+(?:[A-Za-z&]+\s+){1,3}(?:financial|debt relief|consumer relief)\b",t['text'],re.I)
                    if named and affiliation:
                        professional_anchors.append(dict(speaker_id=t['speaker'],quote=named.group()+'; '+affiliation.group(),start=t['start'],end=t['end'],event='post_transfer_staff_introduction'))
            for anchor in professional_anchors:
                sid = anchor['speaker_id']
                if sid != agent and first_seen[sid]>=announced_at and anchor['start']>=announced_at:
                    roles[sid] = 'banker'
                    anchors.append(anchor)
                    method = 'vicidial_staff_transfer_self_identification'
        remaining = voices - set(roles)
        if len(remaining) == 1:
            roles[next(iter(remaining))] = 'homeowner'
    mapped = [dict(t, speaker_id=t['speaker'], speaker_role=roles.get(t['speaker'], 'unknown'),
                   speaker='AGENT' if roles.get(t['speaker']) in {'agent','banker'} else 'CUSTOMER' if roles.get(t['speaker']) == 'homeowner' else t['speaker'])
              for t in turns]
    resolved = bool(mapped) and 'agent' in roles.values() and 'homeowner' in roles.values() and all(t['speaker_role'] != 'unknown' for t in mapped)
    collisions = []
    if metadata.get('transfer_status')=='XFER' and 'agent' in roles.values():
        operator={sid for sid,role in roles.items() if role=='agent'}
        handoffs=[t for t in turns if t['speaker'] in operator and transfer_handoff(t['text'])]
        if handoffs:
            boundary=min(t['start'] for t in handoffs)
            for t in turns:
                if t['start']<boundary:
                    continue
                business=re.search(r'\b(?:with|from|at)\s+(?:[A-Za-z&]+\s+){1,4}(?:financial|debt relief|consumer relief)\b',t['text'],re.I)
                professional = next((a for a in professional_anchors if a['speaker_id'] == t['speaker'] and a['start'] == t['start']), None)
                business = business or professional
                recorded=re.search(r'\b(?:recorded|recording)\b',t['text'],re.I)
                named=re.search(r"\b(?:my name(?: is|'s)|this is)\s+[A-Za-z]+",t['text'],re.I)
                operator_identity=any(a['speaker_id']==t['speaker'] and a['start']==t['start'] for a in anchors)
                # Incoming staff can also be merged into the original agent's
                # cluster. A different explicit name plus business affiliation
                # is contradictory identity evidence even though both are staff.
                incoming_name = re.search(r"\b(?:my name(?: is|'s)|this is)\s+([A-Za-z]+)", t['text'], re.I)
                intro_prefix = re.split(r'[.!?]', t['text'][:incoming_name.start()])[-1].strip() if incoming_name else ''
                direct_intro = (not intro_prefix or re.fullmatch(r'(?:hi|hello|hey)\b[^.!?]{0,50}', intro_prefix, re.I))
                different_name = incoming_name and direct_intro and incoming_name.group(1).casefold() not in _NON_NAMES and incoming_name.group(1).casefold() != first.casefold()
                # A directly named service greeting after the handoff is also
                # contradictory evidence in the customer's cluster. Withhold
                # attribution; this cue never assigns a specialist identity.
                service_greeting = different_name and re.search(
                    r'\bhow\s+(?:can|may)\s+i\s+help\s+you\b', t['text'], re.I)
                reused_customer = roles.get(t['speaker']) == 'homeowner' and ((business and (recorded or named)) or operator_identity or service_greeting)
                reused_operator = roles.get(t['speaker']) == 'agent' and different_name
                if reused_customer or reused_operator:
                    collisions.append(dict(speaker_id=t['speaker'],start=t['start'],quote=t['text']))
            if collisions:
                # A reused cluster is not a single physical identity. Keep
                # established pre-handoff customer evidence, but never label
                # the incoming specialist as CUSTOMER just to complete mapping.
                bad={c['speaker_id'] for c in collisions}
                mapped=[dict(t,speaker='UNRESOLVED',speaker_role='unknown')
                        if t['speaker_id'] in bad and t['start']>=boundary else t for t in mapped]
                resolved=False
        else:
            # Source confirms a transfer but its handoff time is unavailable.
            # Two direct self-introductions in the operator cluster cannot be
            # separated temporally. Withhold the whole contradictory cluster.
            for t in turns:
                if t['speaker'] not in operator:
                    continue
                for match in re.finditer(r"\b(?:my name(?: is|'s)|this is)\s+([A-Za-z]+)", t['text'], re.I):
                    prefix = re.split(r'[.!?]', t['text'][:match.start()])[-1].strip()
                    direct = not prefix or re.fullmatch(r'(?:hi|hello|hey)\b[^.!?]{0,50}', prefix, re.I)
                    reported = re.search(r'\b(?:said|says|told|you|your|he|she|they)\b', prefix, re.I)
                    if direct and not reported and match.group(1).casefold() not in _NON_NAMES and match.group(1).casefold() != first.casefold():
                        collisions.append(dict(speaker_id=t['speaker'], start=t['start'], quote=t['text'],
                                               reason='conflicting_direct_names_without_handoff_boundary'))
            if collisions:
                bad = {c['speaker_id'] for c in collisions}
                mapped = [dict(t, speaker='UNRESOLVED', speaker_role='unknown') if t['speaker_id'] in bad else t for t in mapped]
                resolved = False
    proof = dict(attribution, status='verified' if resolved else 'partial',
                 mapping_version=MAPPING_VERSION,
                 method=method, review_status='verified_participant_metadata',
                 agent_username=metadata.get('agent_username'), agent_name=name,
                 anchors=anchors, roles=roles, identity_collisions=collisions,
                 evidence=('Assigned Vicidial agent name matched explicit self-introduction in acoustic cluster; sole-unassigned-participant complement only.'
                           if method=='vicidial_named_self_introduction' else
                           'Source metadata resolves the assigned staff account; staff clusters explicitly self-identify professionally on a recorded line. Additional staff require source-confirmed transfer and explicit professional identity; only one remaining participant may be CUSTOMER. Spoken aliases do not establish legal identities.'))
    return mapped, proof
