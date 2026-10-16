from transcript_segments import canonicalize_segments


def test_legacy_segment_retains_text_without_inventing_a_speaker():
    rows = canonicalize_segments([{
        "speaker": "UNKNOWN", "text": "Hello, this is Jane Smith.",
        "start": 46.0, "end": 50.0, "confidence": .91,
    }])
    assert rows == [{
        "speaker_id": "", "speaker_role": "unknown", "speaker_label": "Unknown speaker",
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
        {"start": 0, "end": 1, "speaker_role": "agent", "speaker": "A", "text": "This is Jane Smith with Magnolia Bank on a recorded line."},
        {"start": 1, "end": 2, "speaker_role": "homeowner", "speaker": "B", "text": "Yes, my home is worth around 250 thousand."},
        {"start": 0, "end": 1, "speaker_role": "agent", "speaker": "A", "text": "I will connect you with a banker now."},
        {"start": 3, "end": 4, "speaker_role": "banker", "speaker": "C", "text": "I am the mortgage specialist and can go over the options."},
    ])
    roles = {row["speaker_id"]: row["speaker_role"] for row in rows}
    assert roles == {"A": "agent", "B": "homeowner", "C": "banker"}
