"""Location is independent of speaker authority and scoring support."""


def hold(item, code, message):
    reasons = [r for r in item.get('hold_reasons', []) if r.get('code') != code]
    item['hold_reasons'] = reasons + [{'code': code, 'message': message}]
    return item


def evidence_nodes(quotes):
    """Include source context on which a quote's authority depends."""
    for quote in quotes:
        yield quote
        question = quote.get('question_context')
        if isinstance(question, dict):
            yield from evidence_nodes([question])
        amount = quote.get('amount_context')
        if isinstance(amount, list):
            yield from evidence_nodes(amount)


def apply_location_contract(item, *, complete=True):
    quotes = item.get('evidence') or []
    authority = bool(quotes) and all(
        q.get('speaker_role') in {'agent', 'customer', 'homeowner', 'banker'}
        and q.get('speaker_id') and str(q['speaker_id']).strip().lower() not in {'unknown', 'none', 'null', 'unresolved'}
        and q.get('role_authorized') is not False for q in evidence_nodes(quotes))
    context_supported = all(q.get('location_only') is not True for q in quotes)
    item.update(evidence_contract_version=2,
                evidence_location_status='located' if quotes and complete else 'partial' if quotes else 'missing',
                role_authority_status='established' if authority else 'unresolved',
                decision_support_status='model_decision' if complete and authority and context_supported
                    and item.get('status') in {'pass', 'partial', 'fail'} else 'unresolved')
    if quotes and not authority:
        hold(item, 'role_uncertainty', 'Quotes are located, but source speaker authority is unresolved. Points remain pending.')
        item.update(status='review_required', result='REVIEW_REQUIRED', points_earned=None)
    elif quotes and not context_supported:
        hold(item, 'model_uncertainty', 'The complete short turn is located, but its meaning requires supported exchange context. Points remain pending.')
        item.update(status='review_required', result='REVIEW_REQUIRED', points_earned=None)
    if item.get('status') == 'review_required' and not item.get('hold_reasons'):
        hold(item, 'model_uncertainty', 'The saved or model decision requires review. Located words do not resolve that decision.')
    return item


def credit_authorized(item):
    # Legacy records are not silently reinterpreted during read-only projection.
    return item.get('evidence_contract_version') != 2 or (
        item.get('role_authority_status') == 'established'
        and item.get('evidence_location_status') == 'located'
        and item.get('evidence_verified') is True
        and item.get('decision_support_status') in {'model_decision', 'rule_verified'})
