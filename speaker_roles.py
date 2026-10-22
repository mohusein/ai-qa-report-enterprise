"""Bind customer roles to source identity and an explicit identity confirmation."""
import re


def _confirms_named_identity(text, name, *, identity_question):
    """Accept complete confirmations, never a positive-sounding prefix."""
    text = re.sub(r'\s+', ' ', str(text).replace('\u2019', "'")).strip(' \t\r\n.,!?')
    named = r"(?:(?:yes|yeah|yep)[, ]+)?(?:this is|i am|i'm)\s+" + re.escape(name)
    if re.fullmatch(named, text, re.I):
        return True
    if re.fullmatch(r"(?:(?:yes|yeah|yep)[, ]+)?(?:speaking|that'?s me)", text, re.I):
        return True
    # "Yes" to "May I speak with Daniel?" can mean permission to get him,
    # rather than confirmation that the answering voice is Daniel.
    return bool(identity_question and re.fullmatch(
        r"(?:yes|yeah|yep)(?:[, ]+who(?:'s| is) (?:calling|talking|this))?", text, re.I))


def _speaker_identity(turn):
    """Use the same acoustic identity for guards, anchors and propagation."""
    value = turn.get('speaker_id') or turn.get('speaker')
    if not isinstance(value, str):
        return ''
    value = value.strip()
    return '' if value.casefold() in {
        'unknown', 'unresolved', 'unknown speaker', 'speaker_unknown', 'none', 'null',
    } else value


def bind_customer_identity(result, metadata):
    """A third voice must not erase an independently confirmed customer identity."""
    turns = result.get('timestamps', [])
    name = str(metadata.get('lead_first_name') or '').strip()
    if not name:
        name = str(metadata.get('customer_name') or '').split(' ')[0].strip()
    if not name:
        return result
    question = re.compile(r"\s*(?:(?:hi|hello|hey)[,.!\s]+)?(?:is this|am i speaking (?:to|with)|may i speak (?:to|with))\s+" + re.escape(name) + r"[?.!\s]*", re.I)
    identity_question = re.compile(r'\b(?:is this|am i speaking (?:to|with))\s+' + re.escape(name) + r'\b', re.I)
    anchors = []
    ordered = sorted(turns, key=lambda turn: turn['start'])
    for index, turn in enumerate(ordered[:-1]):
        if turn.get('speaker_role') != 'agent' or not question.fullmatch(turn.get('text', '')):
            continue
        answer = ordered[index + 1]
        sid = _speaker_identity(answer)
        if (not sid or not _speaker_identity(turn)
                or sid == _speaker_identity(turn)
                or answer.get('speaker_role') not in {None, 'unknown', 'homeowner', 'customer'}
                or not 0 <= answer['start'] - turn['end'] <= 8
                or not _confirms_named_identity(answer.get('text', ''), name,
                    identity_question=bool(identity_question.search(turn.get('text', ''))))):
            continue
        anchors.append({'speaker_id': sid, 'start': answer['start'], 'end': answer['end'],
                        'source': 'source_customer_name_and_identity_confirmation'})
    identities = {anchor['speaker_id'] for anchor in anchors}
    if len(identities) != 1:
        return result
    customer = next(iter(identities))
    # Never overwrite independently established staff roles or collision exclusions.
    audit = result.get('speaker_attribution') or {}
    if customer in {row.get('speaker_id') for row in audit.get('identity_collisions', [])}:
        return result
    if any(_speaker_identity(turn) == customer and turn.get('speaker_role') in {'agent', 'banker'} for turn in turns):
        return result
    mapped = [dict(turn, speaker_id=customer, speaker_role='homeowner', speaker='CUSTOMER', speaker_label='Customer')
              if _speaker_identity(turn) == customer else dict(turn) for turn in turns]
    proof = dict(audit, roles={**audit.get('roles', {}), customer: 'homeowner'},
                 customer_identity_anchors=anchors)
    return dict(result, timestamps=mapped, speaker_attribution=proof)



def recover_source_named_roles(result, metadata):
    """Retry source-bound mapping only when the service left all roles unknown.

    Reviewed/supplied roles and collision exclusions remain authoritative. This
    does not establish human verification or infer roles from speaking order.
    """
    turns = result.get('timestamps') or []
    audit = result.get('speaker_attribution') or {}
    if (not turns or metadata.get('agent_correlation_status') != 'RESOLVED'
            or audit.get('status') == 'verified' or audit.get('review_status') == 'reviewed'
            or audit.get('identity_collisions')):
        return result
    from metadata_speaker_roles import map_metadata_roles
    technical = [dict(turn, speaker=_speaker_identity(turn) or 'UNKNOWN') for turn in turns]
    mapped, proof = map_metadata_roles(technical, metadata, audit)
    if not proof.get('roles'):
        return result
    aliases = {'customer': 'homeowner', 'client': 'homeowner', 'operator': 'agent'}
    for original, proposed in zip(turns, mapped):
        role = aliases.get(original.get('speaker_role'), original.get('speaker_role'))
        # Partial prior mapping must agree with the independent source proof.
        # A reviewed unknown is also intentional: never fill it automatically.
        if ((role not in {None, 'unknown'} and role != proposed['speaker_role'])
                or (original.get('speaker_role_reviewed') is True
                    and role != proposed['speaker_role'])):
            return result
    merged = [dict(proposed, **{k: original[k] for k in
                  ('speaker_role', 'speaker', 'speaker_label') if k in original})
              if original.get('speaker_role') not in {None, 'unknown'} else proposed
              for original, proposed in zip(turns, mapped)]
    return dict(result, timestamps=merged, speaker_attribution=proof)
