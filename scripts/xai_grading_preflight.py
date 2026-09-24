"""Dedicated xAI grading transport; all scoring stays in Python."""
import config


class XAIGradingOutputError(ValueError):
    """An incompatible response must stop processing without saving a grade."""


def create_client():
    from openai import OpenAI
    if not config.XAI_API_KEY:
        raise RuntimeError("QA_PROVIDER=xai requires XAI_API_KEY")
    if config.XAI_BASE_URL != "https://api.x.ai/v1":
        raise RuntimeError("Unsupported xAI grading endpoint")
    # Disable SDK retries so authentication, credit and model-access failures
    # reach the operation controller immediately. Never use OPENAI_API_KEY.
    return OpenAI(api_key=config.XAI_API_KEY, base_url=config.XAI_BASE_URL,
                  max_retries=0, timeout=180)


def response_format(criterion_ids):
    ids = list(criterion_ids)
    return {"type": "json_schema", "json_schema": {
        "name": "calibration_judgments", "strict": True,
        "schema": {
            "type": "object", "additionalProperties": False,
            "required": ["criteria", "summary"],
            "properties": {
                "summary": {"type": "string"},
                "criteria": {"type": "array", "minItems": len(ids), "maxItems": len(ids),
                    "items": {"type": "object", "additionalProperties": False,
                        "required": ["criterion_id", "status", "evidence", "rationale"],
                        "properties": {
                            "criterion_id": {"type": "string", "enum": ids},
                            "status": {"type": "string", "enum": ["pass", "fail", "partial", "not_applicable", "review_required"]},
                            "rationale": {"type": "string"},
                            "evidence": {"type": "array", "items": {
                                "type": "object", "additionalProperties": False,
                                "required": ["excerpt"], "properties": {"excerpt": {"type": "string"}},
                            }},
                        },
                    },
                },
            },
        },
    }}


def validate_response(candidate, criterion_ids):
    """Reject score injection, missing/duplicate criteria, and malformed evidence."""
    if not isinstance(candidate, dict) or set(candidate) != {"criteria", "summary"}:
        raise XAIGradingOutputError("xai_incompatible_top_level_schema")
    if not isinstance(candidate["summary"], str) or not isinstance(candidate["criteria"], list):
        raise XAIGradingOutputError("xai_incompatible_response_types")
    supplied = []
    for item in candidate["criteria"]:
        if not isinstance(item, dict) or set(item) != {"criterion_id", "status", "evidence", "rationale"}:
            raise XAIGradingOutputError("xai_incompatible_criterion_schema")
        if not isinstance(item["criterion_id"], str) or item["status"] not in {"pass", "fail", "partial", "not_applicable", "review_required"}:
            raise XAIGradingOutputError("xai_invalid_criterion_judgment")
        if not isinstance(item["rationale"], str) or not isinstance(item["evidence"], list):
            raise XAIGradingOutputError("xai_invalid_evidence_schema")
        if any(not isinstance(e, dict) or set(e) != {"excerpt"} or not isinstance(e["excerpt"], str) for e in item["evidence"]):
            raise XAIGradingOutputError("xai_invalid_evidence_schema")
        supplied.append(item["criterion_id"])
    if len(supplied) != len(set(supplied)) or set(supplied) != set(criterion_ids):
        raise XAIGradingOutputError("xai_missing_or_duplicate_criteria")
    return candidate
