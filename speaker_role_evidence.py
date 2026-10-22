"""Shared source-bound role evidence for normal ingestion and speaker preview."""
from speaker_roles import bind_customer_identity, recover_source_named_roles
from context_speaker_roles import infer_context_roles


def enrich_speaker_evidence(result, participant):
    """Preserve identity guards; contextual hypotheses never authorize grading."""
    result = recover_source_named_roles(result, participant)
    result = bind_customer_identity(result, participant)
    return infer_context_roles(result, participant)
