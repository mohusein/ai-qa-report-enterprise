from transcript_segments import canonicalize_segments


def test_legacy_segment_retains_text_and_resolves_agent():
    rows = canonicalize_segments([{
        "speaker": "UNKNOWN", "text": "Hello, this is Jane Smith.",
        "start": 46.0, "end": 50.0, "confidence": .91,
    }])
    assert rows == [{
        "speaker_id": "SPEAKER_00", "speaker_role": "agent", "speaker_label": "Agent",
        "text": "Hello, this is Jane Smith.", "start_seconds": 46.0,
        "end_seconds": 50.0, "confidence": .91, "words": [],
    }]


def test_empty_segments_are_not_returned_and_legacy_text_fallbacks_work():
    rows = canonicalize_segments([
        {"speaker": "UNKNOWN", "text": "", "start": 1},
        {"speaker": "A", "content": "Yes, around 250 thousand.", "start": 2, "end": 3},
        {"speaker_id": "B", "utterance": "I will connect you with a banker.",
         "start_seconds": 4, "end_seconds": 5},
    ])
    assert len(rows) == 2
    assert [row["text"] for row in rows] == [
        "Yes, around 250 thousand.", "I will connect you with a banker."
    ]


def test_speaker_roles_and_ids_stay_consistent():
    rows = canonicalize_segments([
        {"speaker": "A", "text": "This is Jane Smith with Magnolia Bank on a recorded line."},
        {"speaker": "B", "text": "Yes, my home is worth around 250 thousand."},
        {"speaker": "A", "text": "I will connect you with a banker now."},
        {"speaker": "C", "text": "I am the mortgage specialist and can go over the options."},
    ])
    roles = {row["speaker_id"]: row["speaker_role"] for row in rows}
    assert roles == {"A": "agent", "B": "homeowner", "C": "banker"}
