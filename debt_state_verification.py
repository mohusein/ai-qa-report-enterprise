"""Require customer confirmation rather than a question or handoff assertion."""
import re

from evidence_timestamps import (_spoken, normalize_segments, locate_source_reply,
                                 locate_excerpt, locate_segment_excerpt, _text_order_segments)


STATES = set("alabama;alaska;arizona;arkansas;california;colorado;connecticut;delaware;florida;georgia;hawaii;idaho;illinois;indiana;iowa;kansas;kentucky;louisiana;maine;maryland;massachusetts;michigan;minnesota;mississippi;missouri;montana;nebraska;nevada;new hampshire;new jersey;new mexico;new york;north carolina;north dakota;ohio;oklahoma;oregon;pennsylvania;rhode island;south carolina;south dakota;tennessee;texas;utah;vermont;virginia;washington;west virginia;wisconsin;wyoming;district of columbia".split(';'))
QUESTION = re.compile(
    r"(?:(?:are you|you're|you are) (?:still |currently )?(?:(?:living|residing) )?in |"
    r"(?:do you|you) (?:still |currently )?(?:live|reside) in |"
    r"are you (?:still |currently )?a resident of )(.+?)(?: correct| right)?$"
)
AFFIRMATIVE = re.compile(r"(?:yes|yeah|yep|yup|correct|that's correct|that is correct|right|yes i am|i am|yes i do|i do)")


def _pending(item, code, reason):
    return {**item, 'status': 'review_required', 'result': 'REVIEW_REQUIRED',
            'points_earned': None, 'rationale': reason, 'reason': reason,
            'rule_validation': {'status': 'unresolved', 'code': code},
            'model_decision': {k: item.get(k) for k in ('status', 'rationale', 'evidence', 'points_earned')}}


def validate_state_decision(item, metadata, duration):
    """No role reassignment, guessed replies, location updates, or omission failures."""
    if item.get('status') not in {'pass', 'partial', 'fail'}:
        return item
    segments = metadata.get('timestamp_segments') or []
    # Reuse the existing text-order fallback without exposing ordinal coordinates as timestamps.
    locator_segments = _text_order_segments(segments) if item.get('timestamp_verified') is False else segments
    locator_duration = None if item.get('timestamp_verified') is False else duration
    usable = {s['_source_index']: s for s in normalize_segments(locator_segments, locator_duration)}
    proofs = []
    quotes = item.get('evidence') or []
    if item.get('evidence_verified') is True:
        for quote in quotes:
            match = QUESTION.fullmatch(_spoken(quote.get('excerpt')))
            if not match or match[1] not in STATES or quote.get('speaker_role') != 'agent':
                continue
            question = (locate_segment_excerpt(quote, locator_segments, locator_duration)
                        if quote.get('segment_index') is not None
                        else locate_excerpt(quote.get('excerpt'), locator_segments, locator_duration))
            if len(question) != 1:
                continue
            indexes = [i for i, turn in usable.items()
                       if turn['end'] == question[0]['end_seconds']
                       and (turn['speaker_id'], turn['ingestion_id'], turn['recording_id']) ==
                           (quote.get('speaker_id'), quote.get('ingestion_id'), quote.get('recording_id'))]
            if len(indexes) != 1:
                continue
            reply = usable.get(indexes[0] + 1)
            if reply is None:
                continue
            located = locate_source_reply({'segment_index': reply['_source_index'], 'excerpt': reply['text']},
                                          quote, locator_segments, locator_duration)
            # The model must have cited the whole customer answer as well.
            if not located or not any(
                    _spoken(q.get('excerpt')) == _spoken(reply['text'])
                    and q.get('segment_index', reply['_source_index']) == reply['_source_index']
                    and q.get('turn_index', reply['_source_index']) == reply['_source_index']
                    and q.get('speaker_role') in {'customer', 'homeowner'}
                    and (q.get('speaker_id'), q.get('ingestion_id'), q.get('recording_id')) ==
                        (reply['speaker_id'], reply['ingestion_id'], reply['recording_id'])
                    for q in quotes):
                continue
            answer = _spoken(reply['text'])
            state = match[1]
            statement = re.fullmatch(
                r"(?:(?:yes|yeah) )?i (?:still |currently )?(?:live|reside|am living|am residing|am) in "
                + re.escape(state), answer)
            if not (AFFIRMATIVE.fullmatch(answer) or statement):
                return _pending(item, 'state_confirmation_unresolved',
                    'The cited customer reply does not clearly confirm the state. '
                    'Disinterest is not a state denial, and a negative answer requires verification of the current state and any needed record update.')
            proofs.append(state)
    if not proofs or len(set(proofs)) != 1:
        return _pending(item, 'state_confirmation_unresolved',
            'Current state requires a cited, unambiguous customer confirmation tied to the agent question. '
            'A question alone or a third-person handoff statement cannot establish residence.')
    if item.get('status') not in {'pass', 'partial'}:
        return _pending(item, 'state_decision_conflict',
            'The cited customer confirmation conflicts with the submitted state-verification decision. Review before awarding or deducting points.')
    # Preserve the submitted earned points; this check validates meaning, not a new score.
    return item
