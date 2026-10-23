"""Describe failed citations using source data, without relocating or approving them."""
from copy import deepcopy


def evidence_repair_context(validated, segments, targets):
    failures = []
    for criterion in validated:
        identifier = criterion.get("criterion_id")
        details = criterion.get("evidence_validation_details")
        if identifier not in targets or not isinstance(details, dict):
            continue
        citation = details.get("failed_excerpt")
        if not isinstance(citation, dict):
            continue
        indexes = set()
        for field in ("segment_index", "turn_index", "question_turn_index", "amount_turn_index"):
            index = citation.get(field)
            if type(index) is int and 0 <= index < len(segments):
                indexes.update(i for i in (index - 1, index, index + 1) if 0 <= i < len(segments))
        source_turns = []
        for index in sorted(indexes):
            source = segments[index]
            if not isinstance(source, dict):
                continue
            source_turns.append({"turn_index": index, **{
                key: deepcopy(source.get(key)) for key in
                ("text", "speaker_id", "speaker_role", "speaker_role_reviewed", "ingestion_id", "recording_id")}})
        failures.append({
            "criterion_id": identifier,
            "failure_code": criterion.get("evidence_validation_code"),
            "failed_excerpt_index": details.get("failed_excerpt_index"),
            "supplied_citation": {key: deepcopy(citation[key]) for key in
                ("excerpt", "segment_index", "turn_index", "question_turn_index", "question_excerpt", "amount_turn_index")
                if key in citation},
            "cited_source_and_adjacent_turns": source_turns,
            "repair_instruction": "Copy the source words literally with their actual index; do not paraphrase a reply. "
            "For a short answer, include its preceding source question. Never borrow an earlier answer "
            "for a later question or change a speaker role to make a citation fit.",
        })
    return failures


def proof_repair_context(state, branches, raw_answers, segments, *, require_customer_facts=True):
    """Explain unresolved semantic proof using only explicitly cited source turns."""
    failures = []
    proposals = []
    if state and state.get('status') == 'review_required':
        proposals.append(('DEBT_STATE_VERIFIED', state.get('rule_validation', {}).get('code')
                          or ('state_confirmation_unresolved' if require_customer_facts else 'agent_question_attribution_unresolved'),
                          state.get('rationale'), state.get('evidence')))
    for field, branch in branches.items():
        if branch.get('value') != 'unknown':
            continue
        supplied = raw_answers.get(field, {}) if isinstance(raw_answers, dict) else {}
        supplied = supplied if isinstance(supplied, dict) else {}
        proposals.append(('BRANCH_' + field, branch.get('validation_code'), branch.get('rationale'),
                          supplied.get('evidence')))
    for identifier, code, reason, evidence in proposals:
        citations = evidence if isinstance(evidence, list) else [evidence] if isinstance(evidence, str) else []
        contexts = []
        for index, citation in enumerate(citations):
            citation = {'excerpt': citation} if isinstance(citation, str) else citation
            if not isinstance(citation, dict):
                continue
            contexts.extend(evidence_repair_context([dict(criterion_id=identifier,
                evidence_validation_code=code, evidence_validation_details=dict(
                    failed_excerpt_index=index, failed_excerpt=citation))], segments, {identifier}))
        failures.append({'criterion_id': identifier, 'proof_kind': 'semantic',
                         'failure_code': code, 'reason': reason,
                         'cited_contexts': contexts,
                         'repair_instruction': 'Use only literal source citations and the stored speaker roles. '
                         + ('A question or staff assertion is not a customer answer. ' if require_customer_facts else
                            'Transfer enquiry credit requires a source-backed agent question, not a customer answer. ')
                         + 'Do not reassign roles, move a reply to another question, or mark attribution as reviewed. '
                         'Retain review_required when the source cannot establish the required proof.'})
    return failures
