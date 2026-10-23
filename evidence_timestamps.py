"""Validate grading evidence against real stored transcription segments."""
from __future__ import annotations

import re
from typing import Any, Iterable
import math
from evidence_contract import apply_location_contract, evidence_nodes, hold



def _spoken(value: object) -> str:
    text: str = str(value or "")

    text = re.sub(
        r"^\s*(?:speaker\s+[^:]+|agent|customer|homeowner|"
        r"banker|unknown speaker)\s*:\s*",
        "",
        text,
        flags=re.I,
    )

    tokens: list[str] = re.findall(
        r"[0-9]+(?:[,.][0-9]+)*|[a-z']+",
        text.casefold(),
    )

    return " ".join(tokens)


def format_timestamp(start: float, end: float) -> str:
    def clock(value: float) -> str:
        seconds: int = max(0, int(value))
        hours, seconds = divmod(seconds, 3600)
        minutes, seconds = divmod(seconds, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
    return f"{clock(start)}–{clock(end)}"


def normalize_segments(
    raw_segments: Iterable[dict],
    duration: object = None,
) -> list[dict]:
    maximum_duration: float | None = None

    try:
        if duration not in (None, "") and not isinstance(duration, bool):
            maximum_duration = float(duration)
    except (TypeError, ValueError, OverflowError):
        maximum_duration = None

    if maximum_duration is not None:
        if not math.isfinite(maximum_duration) or maximum_duration < 0:
            maximum_duration = None

    normalized: list[dict] = []

    for source_index, raw in enumerate(raw_segments or []):
        if isinstance(raw, dict):
            text: str = str(raw.get("text") or "").strip()

            if text:
                start: float | None = None
                end: float | None = None

                raw_start: Any = raw.get("start")
                if raw_start is None:
                    raw_start = raw.get("start_seconds")

                raw_end: Any = raw.get("end")
                if raw_end is None:
                    raw_end = raw.get("end_seconds")

                numeric_bounds: bool = (
                    not isinstance(raw_start, bool)
                    and not isinstance(raw_end, bool)
                )

                if numeric_bounds:
                    try:
                        start = float(raw_start)
                        end = float(raw_end)
                    except (TypeError, ValueError, OverflowError):
                        start = None
                        end = None

                if start is not None and end is not None:
                    valid_bounds: bool = (
                        math.isfinite(start)
                        and math.isfinite(end)
                        and start >= 0
                        and end > start
                        and (
                            maximum_duration is None
                            or end <= maximum_duration + 0.5
                        )
                    )

                    if valid_bounds:
                        speaker: str = str(
                            raw.get("speaker_label")
                            or raw.get("speaker")
                            or ""
                        ).strip()

                        if (
                            not speaker
                            or speaker.upper() in {"UNKNOWN", "NONE", "NULL"}
                        ):
                            speaker = "Unknown Speaker"

                        normalized.append({
                            "_source_index": source_index,
                            "start": start,
                            "end": end,
                            "text": text,
                            "speaker": speaker,
                            "speaker_id": raw.get("speaker_id"),
                            "speaker_role": raw.get("speaker_role"),
                            "confidence": raw.get("confidence"),
                            "ingestion_id": raw.get("ingestion_id"),
                            "recording_id": raw.get("recording_id"),
                            "recording_start_seconds": raw.get(
                                "recording_start_seconds", start
                            ),
                        })

    return normalized


def locate_excerpt(
    excerpt: object,
    segments: list[dict],
    duration: object = None,
    *,
    _allow_short_agent_turn: bool = False,
    _anchor_source_index: int | None = None,
) -> list[dict]:
    """Locate one unambiguous quote using stored segment bounds."""
    words: list[str] = _spoken(excerpt).split()
    if not words:
        return []

    # Short excerpts must be explicit monetary amounts.
    amount: re.Match[str] | None = re.fullmatch(
        r"(?:"
        r"\$\s*\d+(?:,\d{3})*(?:\.\d+)?"
        r"(?:\s*(?:k|thousand))?"
        r"|"
        r"\d+(?:,\d{3})*(?:\.\d+)?\s*(?:k|thousand)"
        r")",
        str(excerpt).strip(),
        flags=re.I,
    )
    if len(words) < 3 and amount is None and not _allow_short_agent_turn:
        return []

    usable: list[dict] = normalize_segments(segments, duration)
    tokens: list[list[str]] = [
        _spoken(segment["text"]).split()
        for segment in usable
    ]
    matches: dict[
        tuple[tuple[int, int], tuple[int, int]],
        list[dict],
    ] = {}

    for first in range(len(usable)):
        combined: list[str] = []
        owners: list[tuple[int, int]] = []

        last: int = first
        window_limit: int = min(first + 8, len(usable))
        window_valid: bool = True

        while last < window_limit and window_valid:
            segment: dict = usable[last]

            if last > first:
                previous: dict = usable[last - 1]
                source: tuple[Any, Any] = (
                    segment.get("ingestion_id"),
                    segment.get("recording_id"),
                )
                previous_source: tuple[Any, Any] = (
                    previous.get("ingestion_id"),
                    previous.get("recording_id"),
                )

                window_valid = (
                    source == previous_source
                    and any(value not in (None, "") for value in source)
                    and (
                        segment["_source_index"]
                        == previous["_source_index"] + 1
                    )
                    and segment["start"] >= previous["start"]
                )

            if window_valid:
                combined.extend(tokens[last])
                owners.extend(
                    (last, position)
                    for position in range(len(tokens[last]))
                )

                for position in range(len(combined) - len(words) + 1):
                    if combined[position:position + len(words)] == words:
                        first_token: tuple[int, int] = owners[position]
                        last_token: tuple[int, int] = owners[
                            position + len(words) - 1
                        ]
                        key: tuple[tuple[int, int], tuple[int, int]] = (
                            first_token,
                            last_token,
                        )

                        if (_anchor_source_index is not None
                                and usable[first_token[0]]["_source_index"] != _anchor_source_index):
                            continue

                        # Larger windows can rediscover the same occurrence.
                        if key not in matches:
                            matches[key] = usable[
                                first_token[0]:last_token[0] + 1
                            ]

                            if len(matches) > 1:
                                return []

            last += 1

    if not matches:
        return []

    selected: list[dict] = next(iter(matches.values()))

    speakers: set[str] = {
        segment["speaker"] for segment in selected
    }

    speaker_ids: set[Any] = {
        segment.get("speaker_id") for segment in selected
    }

    speaker_roles: set[Any] = {
        segment.get("speaker_role") or "unknown"
        for segment in selected
    }

    if (
        len(speakers) > 1
        or len(speaker_ids) > 1
        or len(speaker_roles) > 1
    ):
        return []

    confidences: list[float] = []

    for segment in selected:
        confidence: float | None = None

        try:
            confidence = float(segment.get("confidence"))
        except (TypeError, ValueError, OverflowError):
            confidence = None

        if confidence is not None:
            if math.isfinite(confidence):
                confidences.append(confidence)

    start: float = min(segment["start"] for segment in selected)
    end: float = max(segment["end"] for segment in selected)

    seek: float | None
    try:
        seek = float(selected[0].get("recording_start_seconds"))
    except (TypeError, ValueError, OverflowError):
        seek = None

    if seek is not None:
        if not math.isfinite(seek) or seek < 0:
            seek = None

    return [{
        "start_seconds": start,
        "end_seconds": end,
        "timestamp": format_timestamp(start, end),
        "speaker": next(iter(speakers)),
        "speaker_id": next(iter(speaker_ids)),
        "speaker_role": next(iter(speaker_roles)),
        "confidence": min(confidences) if confidences else None,
        "excerpt": str(excerpt).strip(),
        "ingestion_id": selected[0].get("ingestion_id"),
        "recording_id": selected[0].get("recording_id"),
        "seek_seconds": seek,
    }]

def locate_segment_excerpt(entry: dict, segments: list[dict], duration: object) -> list[dict]:
    """Locate complete indexed short turns independently of role authority."""
    index = entry.get("segment_index")
    if type(index) is not int or not 0 <= index < len(segments):
        return []
    source = segments[index]
    if not isinstance(source, dict):
        return []
    usable = normalize_segments([source], duration)
    if any(entry.get(k) is not None and entry[k] != source.get(k)
           for k in ("ingestion_id", "recording_id")):
        return []
    short_whole_turn = bool(usable
        and any(usable[0].get(k) not in (None, "") for k in ("ingestion_id", "recording_id"))
        and _spoken(entry.get("excerpt")) == _spoken(usable[0]["text"]))
    located = locate_excerpt(entry.get("excerpt"), [source], duration)
    relaxed_short = not located and short_whole_turn
    if relaxed_short:
        located = locate_excerpt(entry.get("excerpt"), [source], duration,
                                 _allow_short_agent_turn=True)
    # A bare short customer turn has location, but no established answer context.
    location_only = (relaxed_short and len(_spoken(entry.get("excerpt")).split()) < 3
                     and (not usable or usable[0]["speaker_role"] != "agent"))
    if located:
        return [{**quote, "segment_index": index, "location_only": location_only} for quote in located]
    # An explicit index anchors the beginning of a literal quote, not a search
    # for a similar quote elsewhere. Permit bounded consecutive segments of the
    # same stored voice and recording when a sentence straddles a boundary.
    if not usable or not usable[0]["speaker_id"]:
        return []
    first = usable[0]
    source_key = (first["ingestion_id"], first["recording_id"])
    if not any(value not in (None, "") for value in source_key):
        return []
    window = [source]
    previous = first
    for raw in segments[index + 1:index + 8]:
        following = normalize_segments([raw], duration)
        if not following:
            break
        turn = following[0]
        if ((turn["ingestion_id"], turn["recording_id"]) != source_key
                or (turn["speaker"], turn["speaker_id"], turn["speaker_role"]) !=
                   (first["speaker"], first["speaker_id"], first["speaker_role"])
                or not 0 <= turn["start"] - previous["end"] <= 15):
            break
        window.append(raw)
        previous = turn
    if len(window) == 1:
        return []
    located = locate_excerpt(entry.get("excerpt"), window, duration,
                             _anchor_source_index=0)
    if not located:
        return []
    quote = located[0]
    endings = [offset for offset, turn in enumerate(normalize_segments(window, duration))
               if turn["end"] == quote["end_seconds"]]
    if len(endings) != 1:
        return []
    return [{**quote, "segment_index": index, "end_segment_index": index + endings[0]}]


def _amount_tokens(value: object) -> tuple[str, ...]:
    """Whole numeric turns only; normalize grouping, never arithmetic or units."""
    if not isinstance(value, str):
        return ()
    number = r"(?:\d{1,3}(?:\s*,\s*\d{3})+|\d{4,})(?:\.\d{1,2})?"
    chunk = rf"\$?\s*({number})"
    if not re.fullmatch(rf"\s*{chunk}(?:[.?!\s]+{chunk})*[.?!\s]*", value):
        return ()
    return tuple(re.sub(r"[\s,]", "", match.group(1))
                 for match in re.finditer(chunk, value))


def _reviewed_amount_context(index: int, usable: dict[int, dict],
                             segments: list[dict]) -> list[dict]:
    """Return source question/customer/optional echo, without assigning meaning."""
    current = usable.get(index)
    previous = usable.get(index - 1)
    if current is None or previous is None:
        return []
    if current["speaker_role"] == "agent":
        # An echo is agent evidence, not independent customer confirmation.
        if previous["speaker_role"] not in {"customer", "homeowner"}:
            return []
        context = _reviewed_amount_context(index - 1, usable, segments)
        if not context:
            return []
        if current["speaker_id"] != context[0]["speaker_id"]:
            return []
        amounts = _amount_tokens(current["text"])
        customer_amounts = _amount_tokens(previous["text"])
        if (len(customer_amounts) != 1 or not amounts
                or any(amount != customer_amounts[0] for amount in amounts)):
            return []
    elif current["speaker_role"] in {"customer", "homeowner"}:
        question = _spoken(previous["text"])
        if (previous["speaker_role"] != "agent"
                or len(_amount_tokens(current["text"])) != 1
                or not re.search(r"\bhow much\b.*\b(?:debt|balance|owe|loan)\b", question)):
            return []
        context = [previous]
    else:
        return []
    source = (current["ingestion_id"], current["recording_id"])
    if (segments[index].get("speaker_role_reviewed") is not True
            or segments[index - 1].get("speaker_role_reviewed") is not True
            or not any(v not in (None, "") for v in source)
            or source != (previous["ingestion_id"], previous["recording_id"])
            or not current["speaker_id"] or not previous["speaker_id"]
            or current["speaker_id"] == previous["speaker_id"]
            or not 0 <= current["start"] - previous["end"] <= 15):
        return []
    return context + [current]


def locate_reviewed_amount(entry: dict, segments: list[dict], duration: object) -> list[dict]:
    """Locate an unambiguous complete numeric turn in a reviewed debt exchange."""
    requested = _amount_tokens(entry.get("excerpt"))
    if not requested:
        return []
    usable = {s["_source_index"]: s for s in normalize_segments(segments, duration)}
    explicit = "amount_turn_index" in entry
    if explicit and type(entry["amount_turn_index"]) is not int:
        return []
    matches = []
    for index, turn in usable.items():
        if explicit and index != entry["amount_turn_index"]:
            continue
        if _amount_tokens(turn["text"]) != requested:
            continue
        context = _reviewed_amount_context(index, usable, segments)
        if context:
            matches.append(context)
    if len(matches) != 1:
        return []
    context = matches[0]
    def evidence(turn):
        return {"start_seconds": turn["start"], "end_seconds": turn["end"],
                "timestamp": format_timestamp(turn["start"], turn["end"]),
                "speaker": turn["speaker"], "speaker_id": turn["speaker_id"],
                "speaker_role": turn["speaker_role"], "confidence": turn["confidence"],
                "excerpt": turn["text"], "ingestion_id": turn["ingestion_id"],
                "recording_id": turn["recording_id"],
                "seek_seconds": turn["recording_start_seconds"]}
    return [{**evidence(context[-1]), "amount_turn_index": context[-1]["_source_index"],
             "evidence_match_method": "reviewed_debt_amount_turn",
             "amount_context": [evidence(turn) for turn in context[:-1]]}]



def locate_indexed_reviewed_amount(entry: dict, segments: list[dict], duration: object) -> list[dict]:
    """Route an explicitly indexed numeric reply through the debt-amount checks."""
    index = entry.get("turn_index")
    question = entry.get("question_turn_index")
    if (type(index) is not int or type(question) is not int
            or question < 0 or index != question + 1):
        return []
    matched = locate_reviewed_amount({"excerpt": entry.get("excerpt"),
        "amount_turn_index": index}, segments, duration)
    if not matched:
        return []
    evidence = matched[0]
    context = evidence["amount_context"]
    if (evidence["speaker_role"] not in {"homeowner", "customer"}
            or len(context) != 1 or not isinstance(entry.get("question_excerpt"), str)
            or _spoken(entry["question_excerpt"]) != _spoken(context[0]["excerpt"])):
        return []
    return matched


def locate_reviewed_amount_leadin(entry: dict, question_entry: dict, reply_entry: dict,
                                  segments: list[dict], duration: object) -> list[dict]:
    """Locate a complete agent lead-in using the following indexed debt exchange."""
    if "amount_turn_index" in reply_entry:
        if any(key in reply_entry for key in ("turn_index", "question_turn_index", "question_excerpt")):
            return []
        matched = locate_reviewed_amount(reply_entry, segments, duration)
        question_index = reply_entry["amount_turn_index"] - 1 if matched else -1
    else:
        matched = locate_indexed_reviewed_amount(reply_entry, segments, duration)
        question_index = reply_entry.get("question_turn_index")
    if (not matched or matched[0]["speaker_role"] not in {"customer", "homeowner"}
            or len(matched[0]["amount_context"]) != 1):
        return []
    usable = {s["_source_index"]: s for s in normalize_segments(segments, duration)}
    leadin, question = usable.get(question_index - 1), usable.get(question_index)
    if leadin is None or question is None:
        return []
    if (segments[question_index - 1].get("speaker_role_reviewed") is not True
            or leadin["speaker_role"] != "agent"
            or leadin["speaker_id"] != question["speaker_id"]
            or (leadin["ingestion_id"], leadin["recording_id"]) !=
               (question["ingestion_id"], question["recording_id"])
            or not 0 <= question["start"] - leadin["end"] <= 15
            or _spoken(entry.get("excerpt")) != _spoken(leadin["text"])
            or _spoken(question_entry.get("excerpt")) != _spoken(question["text"])):
        return []
    context = matched[0]["amount_context"][0]
    return [{**context, "start_seconds": leadin["start"], "end_seconds": leadin["end"],
             "timestamp": format_timestamp(leadin["start"], leadin["end"]),
             "speaker": leadin["speaker"], "confidence": leadin["confidence"],
             "excerpt": leadin["text"], "seek_seconds": leadin["recording_start_seconds"],
             "evidence_match_method": "reviewed_debt_question_leadin"}]


def _review_result(
    item: dict,
    message: str,
    error_code: str,
    evidence_type: str = "INVALID",
) -> tuple[dict, str]:
    """Return an unresolved decision; retain partial locations separately."""
    result: dict = {
        **item,
        "original_evidence": item.get("original_evidence", item.get("evidence")),
        "pre_validation_status": item.get("pre_validation_status", item.get("status", item.get("result"))),
        "status": "review_required",
        "result": "REVIEW_REQUIRED",
        "points_earned": None,
        "unverified_evidence": item.get("evidence"),
        "evidence": [],
        "evidence_type": evidence_type,
        "evidence_verified": False,
        "evidence_validation_reason": message,
        "evidence_validation_code": error_code,
    }
    hold(result, "omission_coverage" if error_code == "unverified_omission" else "quote_location_mismatch", message)
    apply_location_contract(result, complete=False)
    return result, error_code


def locate_reviewed_reply(entry: dict, segments: list[dict], duration: object) -> list[dict]:
    """Bind a complete reply to an adjacent question; never infer a role or answer.

    Review flags belong to trusted input segments, not model-supplied evidence.
    Indexes refer to the original input, so filtering invalid segments cannot
    accidentally move a quote onto a different turn.
    """
    reply_index = entry.get("turn_index")
    question_index = entry.get("question_turn_index")
    if (type(reply_index) is not int or type(question_index) is not int
            or question_index < 0 or not 1 <= reply_index - question_index <= 8):
        return []
    usable = {s["_source_index"]: s for s in normalize_segments(segments, duration)}
    reply, question = usable.get(reply_index), usable.get(question_index)
    if reply is None or question is None:
        return []
    if (segments[reply_index].get("speaker_role_reviewed") is not True
            or segments[question_index].get("speaker_role_reviewed") is not True):
        return []
    # A reviewed question may span bounded adjacent ASR turns. Every part
    # belongs to the same trusted agent voice and immutable source.
    question_turns = [usable.get(i) for i in range(question_index, reply_index)]
    if any(turn is None for turn in question_turns):
        return []
    if any(turn['speaker_role'] != 'agent'
           or turn['speaker_id'] != question['speaker_id']
           or (turn['ingestion_id'], turn['recording_id']) != (question['ingestion_id'], question['recording_id'])
           or segments[turn['_source_index']].get('speaker_role_reviewed') is not True
           or segments[turn['_source_index']].get('grading_authorized') is False
           or (segments[turn['_source_index']].get('contextual_role') or {}).get('grading_authorized') is False
           for turn in question_turns):
        return []
    if any(not 0 <= right['start'] - left['end'] <= 15
           for left, right in zip(question_turns, question_turns[1:])):
        return []
    question = {**question, 'text': ' '.join(turn['text'].strip() for turn in question_turns),
                'end': question_turns[-1]['end']}
    source = (reply.get("ingestion_id"), reply.get("recording_id"))
    if (not any(v not in (None, "") for v in source)
            or source != (question.get("ingestion_id"), question.get("recording_id"))):
        return []
    if (question.get("speaker_role") != "agent"
            or reply.get("speaker_role") not in {"homeowner", "customer"}
            or not question.get("speaker_id") or not reply.get("speaker_id")
            or question["speaker_id"] == reply["speaker_id"]
            or not 0 <= reply["start"] - question["end"] <= 15):
        return []
    # Whole-turn equality avoids selecting a question's embedded 'yes/no',
    # a repeated amount, or a fragment of a longer, qualified answer.
    quote = entry.get("excerpt")
    question_quote = entry.get("question_excerpt")
    if (not isinstance(quote, str) or not _spoken(quote)
            or _spoken(quote) != _spoken(reply["text"])
            or not isinstance(question_quote, str)
            or _spoken(question_quote) != _spoken(question["text"])
            or len(_spoken(question_quote).split()) < 3
            or not question["text"].rstrip().endswith("?")):
        return []
    def evidence(turn, text):
        return {
            "start_seconds": turn["start"], "end_seconds": turn["end"],
            "timestamp": format_timestamp(turn["start"], turn["end"]),
            "speaker": turn["speaker"], "speaker_id": turn["speaker_id"],
            "speaker_role": turn["speaker_role"], "confidence": turn["confidence"],
            "excerpt": text.strip(), "ingestion_id": turn["ingestion_id"],
            "recording_id": turn["recording_id"],
            "seek_seconds": turn["recording_start_seconds"],
            "turn_index": turn["_source_index"],
            "evidence_match_method": "reviewed_question_reply",
        }
    question_context = evidence(question, question_quote)
    if reply_index > question_index + 1:
        question_context['end_segment_index'] = reply_index - 1
    return [{**evidence(reply, quote), "question_turn_index": question_index,
             "question_excerpt": question_quote.strip(),
             "question_context": question_context}]



def locate_reviewed_question(entry: dict, segments: list[dict], duration: object) -> list[dict]:
    """Accept an explicitly indexed question only within a verified reply exchange."""
    index = entry.get("turn_index")
    if type(index) is not int or entry.get("question_turn_index") != index:
        return []
    if type(entry.get("question_turn_index")) is not int:
        return []
    usable = {s["_source_index"]: s for s in normalize_segments(segments, duration)}
    following = usable.get(index + 1)
    if following is None:
        return []
    # Reuse all reviewed-role, source, adjacency, timing and whole-turn checks.
    # This question is evidence for the agent's words, never a customer answer.
    matched = locate_reviewed_reply({"turn_index": index + 1,
        "question_turn_index": index, "question_excerpt": entry.get("question_excerpt"),
        "excerpt": following["text"]}, segments, duration)
    if not matched or _spoken(entry.get("excerpt")) != _spoken(entry.get("question_excerpt")):
        return []
    return [{**matched[0]["question_context"], "question_turn_index": index,
             "question_excerpt": entry["question_excerpt"],
             "evidence_match_method": "reviewed_question_turn"}]


def locate_reply_after_quote(entry: dict, previous: dict, segments: list[dict],
                             duration: object) -> list[dict]:
    """Accept existing excerpt-only output only with a uniquely quoted question.

    The model must already supply the preceding question as evidence. The
    server supplies indexes from that exact match, never guesses them from
    the reply or from a criterion's expected answer.
    """
    question_quote = previous.get("excerpt")
    if not isinstance(question_quote, str) or not question_quote.rstrip().endswith("?"):
        return []
    located = locate_excerpt(question_quote, segments, duration)
    if not located:
        return []
    question = located[0]
    usable = normalize_segments(segments, duration)
    candidates = [s for s in usable if s["start"] == question["start_seconds"]
                  and s["end"] == question["end_seconds"]
                  and s["speaker_id"] == question["speaker_id"]
                  and s["ingestion_id"] == question["ingestion_id"]
                  and s["recording_id"] == question["recording_id"]]
    if len(candidates) != 1:
        return []
    turn = candidates[0]
    index = turn["_source_index"]
    return locate_reviewed_reply({**entry, "turn_index": index + 1,
        "question_turn_index": index, "question_excerpt": turn["text"]}, segments, duration)


def _source_question_text(text: object) -> bool:
    """Transcription punctuation is optional for an explicit confirmation tag."""
    if not isinstance(text, str):
        return False
    if text.rstrip().endswith("?"):
        return True
    spoken = _spoken(text)
    return bool(re.search(r"\byou(?:'re| are| have| do| live| still live)\b.+\b(?:correct|right)$", spoken)
                and len(spoken.split()) >= 5)


def locate_source_reply(entry: dict, previous: dict, segments: list[dict],
                        duration: object) -> list[dict]:
    """Locate a whole reply using a supplied question and stored source roles.

    Ordinary live transcripts do not carry human-review flags. Those flags
    are not needed to locate words; never manufacture reviewed attribution.
    The reviewed-index path remains separate and retains its stricter checks.
    """
    question_quote = previous.get("excerpt")
    if not _source_question_text(question_quote):
        return []
    located = (locate_segment_excerpt(previous, segments, duration)
               if previous.get("segment_index") is not None
               else locate_excerpt(question_quote, segments, duration))
    if len(located) != 1:
        return []
    quote = located[0]
    usable = {s["_source_index"]: s for s in normalize_segments(segments, duration)}
    # The question may span a validated same-voice segment range. Use its
    # final source turn for adjacency; retain the full located question context.
    end_index = quote.get("end_segment_index", quote.get("segment_index"))
    questions = [s for s in usable.values()
                 if s["end"] == quote["end_seconds"]
                 and (s["_source_index"] == end_index if end_index is not None
                      else s["start"] == quote["start_seconds"])
                 and s["recording_id"] == quote["recording_id"]
                 and s["ingestion_id"] == quote["ingestion_id"]]
    if len(questions) != 1:
        return []
    question = questions[0]
    index = question["_source_index"] + 1
    reply = usable.get(index)
    if entry.get("segment_index") is not None:
        if type(entry["segment_index"]) is not int or entry["segment_index"] != index:
            return []
    if reply is None:
        return []
    source = (question["ingestion_id"], question["recording_id"])
    if (not any(v not in (None, "") for v in source)
            or source != (reply["ingestion_id"], reply["recording_id"])
            or question["speaker_role"] != "agent"
            or reply["speaker_role"] not in {"customer", "homeowner"}
            or not question["speaker_id"] or not reply["speaker_id"]
            or question["speaker_id"] == reply["speaker_id"]
            or not _source_question_text(question["text"])
            or not 0 <= reply["start"] - question["end"] <= 15
            or not _spoken(entry.get("excerpt"))
            or _spoken(entry["excerpt"]) != _spoken(reply["text"])):
        return []
    return [{"start_seconds": reply["start"], "end_seconds": reply["end"],
             "timestamp": format_timestamp(reply["start"], reply["end"]),
             "speaker": reply["speaker"], "speaker_id": reply["speaker_id"],
             "speaker_role": reply["speaker_role"], "confidence": reply["confidence"],
             "excerpt": entry["excerpt"].strip(), "segment_index": index,
             "ingestion_id": reply["ingestion_id"], "recording_id": reply["recording_id"],
             "seek_seconds": reply["recording_start_seconds"],
             "question_context": quote,
             "evidence_match_method": "source_question_reply"}]


def _validate_timed_criterion_evidence(
    item: dict,
    segments: list[dict],
    duration: object = None,
) -> tuple[dict, str | None]:
    """Verify quoted text, not the semantic correctness of a grading decision."""
    item = {**item, "model_credit": item.get("model_credit", {
        k: item.get(k) for k in ("status", "rationale", "points_earned")})}
    # A partial result's displayable subset is not a new complete citation set.
    # Recheck every original citation until the caller explicitly submits a new
    # evidence decision without the partial-validation state.
    if (item.get('evidence_location_status') == 'partial'
            and item.get('evidence_verified') is False and item.get('unverified_evidence')):
        item['evidence'] = item.get('original_evidence') or (
            list(item.get('evidence') or []) + list(item['unverified_evidence']))
    status: str = str(
        item.get("status") or item.get("result") or "review_required"
    ).strip().lower().replace(" ", "_")
    allowed_statuses: set[str] = {
        "pass", "partial", "fail", "not_applicable", "review_required",
    }
    if status not in allowed_statuses:
        return _review_result(
            item, f"Unsupported criterion status: {status}", "invalid_status",
        )

    reason: str = str(
        item.get("rationale") or item.get("reason") or ""
    ).strip()
    if status == "not_applicable" and not reason:
        return _review_result(
            item,
            "A not-applicable decision requires a rationale "
            "explaining why the criterion does not apply.",
            "missing_applicability_reason",
        )

    raw_evidence: Any = item.get("evidence")
    excerpts: list[dict] = []
    if raw_evidence is None:
        pass
    elif isinstance(raw_evidence, str):
        if raw_evidence.strip():
            excerpts.append({"excerpt": raw_evidence.strip()})
    elif isinstance(raw_evidence, list):
        for raw_entry in raw_evidence:
            if not isinstance(raw_entry, dict):
                return _review_result(
                    item, "Each evidence entry must be an excerpt object.",
                    "invalid_evidence_format",
                )
            quote: Any = raw_entry.get("excerpt")
            if not isinstance(quote, str) or not quote.strip():
                return _review_result(
                    item, "Each evidence entry requires a nonempty string excerpt.",
                    "invalid_evidence_format",
                )
            excerpts.append({**raw_entry, "excerpt": quote.strip()})
    else:
        return _review_result(
            item, "Evidence must be a string or an array of excerpt objects.",
            "invalid_evidence_format",
        )

    # A model may copy a complete question and reply into one excerpt. Keep
    # each voice's source attribution rather than rejecting the mixed quote
    # or labelling the customer's words as the agent's.
    expanded: list[dict] = []
    usable = normalize_segments(segments, duration)
    for entry in excerpts:
        candidates = []
        if not any(entry.get(k) is not None for k in (
                "turn_index", "question_turn_index", "question_excerpt",
                "amount_turn_index", "segment_index")):
            for question, reply in zip(usable, usable[1:]):
                if reply["_source_index"] != question["_source_index"] + 1:
                    continue
                if _spoken(entry["excerpt"]) != _spoken(question["text"] + " " + reply["text"]):
                    continue
                q = {**entry, "excerpt": question["text"], "segment_index": question["_source_index"]}
                a = {**entry, "excerpt": reply["text"], "segment_index": reply["_source_index"]}
                candidates.append((q, a))
        if len(candidates) == 1 and locate_source_reply(
                candidates[0][1], candidates[0][0], segments, duration):
            expanded.extend(candidates[0])
        else:
            expanded.append(entry)
    excerpts = expanded

    evidence: list[dict] = []
    for index, entry in enumerate(excerpts):
        anchored = any(entry.get(k) is not None for k in ("turn_index", "question_turn_index", "question_excerpt"))
        amount_anchored = entry.get("amount_turn_index") is not None
        segment_anchored = entry.get("segment_index") is not None
        ordinary_turn = (entry.get("turn_index") is not None
                         and entry.get("question_turn_index") is None
                         and entry.get("question_excerpt") is None
                         and not amount_anchored and not segment_anchored)
        if ordinary_turn:
            # The input prompt supplies turn_index for every stored segment.
            # A standalone index locates an ordinary quote, never a reviewed reply.
            # All existing text, bounds, short-reply and source checks still apply.
            located = locate_segment_excerpt(
                {**entry, "segment_index": entry["turn_index"]}, segments, duration,
            )
        elif sum((anchored, amount_anchored, segment_anchored)) > 1:
            located: list[dict] = []
        elif segment_anchored:
            located = locate_segment_excerpt(entry, segments, duration)
        elif amount_anchored:
            located = locate_reviewed_amount(entry, segments, duration)
        elif anchored:
            located = (locate_reviewed_question(entry, segments, duration)
                       or locate_reviewed_reply(entry, segments, duration)
                       or locate_indexed_reviewed_amount(entry, segments, duration))
        else:
            located = locate_excerpt(entry["excerpt"], segments, duration)
        # Prefer source-bound question/reply authority over bare short-turn location.
        ordinary_indexed = ordinary_turn or (segment_anchored and not anchored and not amount_anchored)
        if ordinary_indexed:
            source_index = entry.get('segment_index') if segment_anchored else entry.get('turn_index')
            reviewed_amount = locate_reviewed_amount(
                {**entry, 'amount_turn_index': source_index}, segments, duration)
            if reviewed_amount:
                located = reviewed_amount
        if index > 0 and ordinary_indexed:
            previous = excerpts[index - 1]
            contextual = locate_source_reply(
                {**entry, "segment_index": source_index},
                {**previous, "segment_index": previous.get("segment_index") if previous.get("segment_index") is not None else previous.get("turn_index")},
                segments, duration)
            if contextual:
                located = contextual
        if not located and not anchored and not amount_anchored and not segment_anchored and index > 0:
            located = locate_reply_after_quote(entry, excerpts[index - 1], segments, duration)
        if not located and not anchored and not amount_anchored and index > 0:
            located = locate_source_reply(entry, excerpts[index - 1], segments, duration)
        if not located and not anchored and not amount_anchored and not segment_anchored:
            located = locate_reviewed_amount(entry, segments, duration)
        if (not located and not anchored and not amount_anchored and not segment_anchored
                and index + 2 < len(excerpts)):
            located = locate_reviewed_amount_leadin(
                entry, excerpts[index + 1], excerpts[index + 2], segments, duration,
            )
        if located and any(entry.get(k) is not None and any(q.get(k) != entry[k] for q in located)
                           for k in ('ingestion_id', 'recording_id')):
            located = []
        if not located:
            rejected, code = _review_result(
                item,
                "Evidence excerpt could not be uniquely validated against "
                "stored timestamped transcript segments.",
                "excerpt_mismatch",
            )
            rejected["evidence_validation_details"] = {
                "failed_excerpt_index": index, "failed_excerpt": entry,
                "validated_excerpts": evidence,
            }
            rejected["evidence"] = evidence
            rejected["unverified_evidence"] = excerpts[index:]
            apply_location_contract(rejected, complete=False)
            return rejected, code
        for quote in evidence_nodes(located):
            matching_source = [s for s in usable
                if (s['ingestion_id'], s['recording_id']) == (quote.get('ingestion_id'), quote.get('recording_id'))
                and s['start'] >= quote['start_seconds'] and s['end'] <= quote['end_seconds']]
            quote['role_authorized'] = bool(matching_source) and all(
                s['speaker_role'] in {'agent', 'customer', 'homeowner', 'banker'}
                and s['speaker_id'] and str(s['speaker_id']).strip().lower() not in {'unknown', 'none', 'null', 'unresolved'}
                and segments[s['_source_index']].get('grading_authorized') is not False
                and (segments[s['_source_index']].get('contextual_role') or {}).get('grading_authorized') is not False
                for s in matching_source)
        evidence.extend(located)

    if status in {"pass", "partial"} and not evidence:
        return _review_result(
            item,
            "A positive criterion result requires verified transcript evidence.",
            "missing_positive_evidence",
        )

    if status == "fail" and not evidence:
        omission_item: dict = {
            **item,
            "reason": reason,
            "rationale": reason or "No supporting evidence was supplied.",
        }
        return _review_result(
            omission_item,
            "An omission failure requires a separate check of "
            "criterion applicability and recording completeness.",
            "unverified_omission",
            evidence_type="ABSENCE",
        )

    result: dict = {
        **item,
        "status": status,
        "result": status.upper(),
        "evidence": evidence,
        "evidence_type": "PRESENT" if evidence else "NONE",
        "evidence_verified": bool(evidence),
        "reason": reason,
    }
    # Clear stale validation errors if this item was successfully revalidated.
    result.pop("evidence_validation_reason", None)
    result.pop("evidence_validation_code", None)
    result.pop("evidence_validation_details", None)
    result.pop("unverified_evidence", None)
    # Rebuild validation-derived holds; do not reuse caller authority metadata.
    result["hold_reasons"] = [r for r in item.get("hold_reasons", [])
                              if r.get("code") not in {"quote_location_mismatch", "role_uncertainty", "model_uncertainty"}]
    apply_location_contract(result)
    return result, None


def _text_order_segments(segments: list[dict], transcript: str = "") -> list[dict]:
    """Adapt stored turn order to the locators, without inferring audio timing.

    Ordinals are private locator coordinates, never timestamps in saved evidence.
    Keep empty/invalid turns in place so source indexes and adjacency stay intact.
    """
    source = segments or ([{"text": transcript}] if transcript.strip() else [])
    return [
        {**turn, "start": index * 2, "end": index * 2 + 1,
         "start_seconds": index * 2, "end_seconds": index * 2 + 1,
         "recording_start_seconds": None}
        if isinstance(turn, dict) else {}
        for index, turn in enumerate(source)
    ]


def _without_timing(value):
    if isinstance(value, list):
        return [_without_timing(entry) for entry in value]
    if isinstance(value, dict):
        return {key: _without_timing(entry) for key, entry in value.items()
                if key not in {"start", "end", "start_seconds", "end_seconds",
                               "timestamp", "seek_seconds", "recording_start_seconds"}}
    return value


def validate_criterion_evidence(
    item: dict, segments: list[dict], duration: object = None, *, transcript: str = "",
) -> tuple[dict, str | None]:
    """Require source text and provenance; audio timing is optional metadata."""
    timed, error = _validate_timed_criterion_evidence(item, segments, duration)
    # Validate against ALL stored text, including turns with invalid clock bounds.
    # This also prevents a valid timestamp from hiding a duplicate untimed quote.
    textual, text_error = _validate_timed_criterion_evidence(
        item, _text_order_segments(segments, transcript), None,
    )
    if text_error:
        if error and _without_timing(timed.get('evidence')) == _without_timing(textual.get('evidence')):
            return timed, error
        details = textual.get("evidence_validation_details")
        if details:
            details["validated_excerpts"] = _without_timing(details["validated_excerpts"])
        textual['evidence'] = _without_timing(textual.get('evidence', []))
        if textual['evidence']:
            textual.update(evidence_source='transcript_text', timestamp_verified=False,
                           timestamp_warning='Transcript verified; timestamp unavailable.')
        return textual, text_error
    if not error and timed.get("evidence") == textual.get("evidence") == []:
        return timed, None
    if not error and _without_timing(timed.get('evidence')) == _without_timing(textual.get('evidence')):
        timed.pop("timestamp_warning", None)
        timed.update(evidence_source="stored_segments", timestamp_verified=True)
        return timed, None
    textual["evidence"] = _without_timing(textual["evidence"])
    textual.update(
        evidence_source="transcript_text", timestamp_verified=False,
        timestamp_warning="Transcript verified; timestamp unavailable.",
    )
    return textual, None


def validate_criteria(
    criteria: Iterable[dict],
    segments: list[dict],
    duration: object = None,
    *, transcript: str = "",
) -> tuple[list[dict], list[str]]:
    """Validate each criterion and collect actionable error codes."""
    validated: list[dict] = []
    errors: list[str] = []

    for item in criteria or []:
        if isinstance(item, dict):
            value: dict
            error: str | None

            value, error = validate_criterion_evidence(
                item, segments, duration, transcript=transcript
            )
            validated.append(value)

            if error:
                identifier: str = str(
                    item.get("criterion_id")
                    or item.get("key")
                    or "unknown"
                )
                errors.append(f"{identifier}:{error}")
        else:
            errors.append("unknown:invalid_criterion_format")

    return validated, errors
