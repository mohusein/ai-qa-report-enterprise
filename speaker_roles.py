"""Bind customer roles to source identity and an explicit identity confirmation."""
import re


def bind_customer_identity(result, metadata):
    """A third voice must not erase an independently confirmed customer identity."""
    turns = result.get('timestamps', [])
    name = str(metadata.get('lead_first_name') or '').strip()
    if not name:
        name = str(metadata.get('customer_name') or '').split(' ')[0].strip()
    if not name:
        return result
    question = re.compile(r'\b(?:is this|am i speaking (?:to|with)|may i speak (?:to|with))\s+' + re.escape(name) + r'\b', re.I)
    affirmative = re.compile(r'^\s*(?:yes|yeah|yep|speaking|this is|that\W*s me)\b', re.I)
    anchors = []
    ordered = sorted(turns, key=lambda turn: turn['start'])
    for index, turn in enumerate(ordered[:-1]):
        if turn.get('speaker_role') != 'agent' or not question.search(turn.get('text', '')):
            continue
        answer = ordered[index + 1]
        sid = answer.get('speaker_id') or answer.get('speaker')
        if (not sid or sid.upper() in {'UNKNOWN', 'UNRESOLVED'}
                or sid == turn.get('speaker_id')
                or answer.get('speaker_role') not in {None, 'unknown', 'homeowner', 'customer'}
                or not 0 <= answer['start'] - turn['end'] <= 8
                or not affirmative.search(answer.get('text', ''))):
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
    if any(turn.get('speaker_id') == customer and turn.get('speaker_role') in {'agent', 'banker'} for turn in turns):
        return result
    mapped = [dict(turn, speaker_role='homeowner', speaker='CUSTOMER', speaker_label='Customer')
              if turn.get('speaker_id') == customer else dict(turn) for turn in turns]
    proof = dict(audit, roles={**audit.get('roles', {}), customer: 'homeowner'},
                 customer_identity_anchors=anchors)
    return dict(result, timestamps=mapped, speaker_attribution=proof)
