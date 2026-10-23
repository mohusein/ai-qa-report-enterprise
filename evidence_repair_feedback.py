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
        })
    return failures
