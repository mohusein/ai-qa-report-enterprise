"""Shared source-bound role evidence for normal ingestion and speaker preview."""
from speaker_roles import bind_customer_identity, recover_source_named_roles
from context_speaker_roles import infer_context_roles


def enrich_speaker_evidence(result, participant):
    """Preserve identity guards; contextual hypotheses never authorize grading."""
    result = recover_source_named_roles(result, participant)
    result = bind_customer_identity(result, participant)
    return infer_context_roles(result, participant)


def refresh_stored_source_roles(segments, metadata):
    """Reapply current source identity after correlation backfills, without STT.

    Work per recording before timeline concatenation: acoustic IDs are local,
    and a role from one recording must never leak to another recording.
    """
    from transcript_segments import canonicalize_segments
    canonical = canonicalize_segments(segments)
    turns = [dict(t, start=t['start_seconds'], end=t['end_seconds'],
                  speaker=t['speaker_id'] or 'UNKNOWN') for t in canonical]
    audit = metadata.get('speaker_attribution')
    result = recover_source_named_roles({'timestamps': turns,
        'speaker_attribution': audit if isinstance(audit, dict) else {}}, metadata)
    refreshed = canonicalize_segments(result['timestamps'])
    changed = any(a['speaker_role'] != b['speaker_role'] for a, b in zip(canonical, refreshed))
    if not changed:
        return canonical, None
    # Render labels from the new source-backed roles, not stale Unknown labels.
    for before, after in zip(canonical, refreshed):
        if before['speaker_role'] != after['speaker_role']:
            after['speaker_label'] = {'agent': 'Agent', 'homeowner': 'Customer',
                                      'banker': 'Banker'}.get(after['speaker_role'], 'Unknown speaker')
    return refreshed, {'method': result['speaker_attribution']['method'],
                       'roles': result['speaker_attribution']['roles'],
                       'human_review_created': False}
