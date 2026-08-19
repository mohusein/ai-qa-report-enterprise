"""Approved script rubrics, isolated from the existing IDR rubric."""
from __future__ import annotations

from dataclasses import dataclass

from rubric import evidence_is_verifiable


@dataclass(frozen=True)
class ScriptCriterion:
    key: str
    name: str
    requirement: str
    conditional: str | None = None


SCRIPT_VERSIONS = {
    "DEBT": "DEBT-CONSUMER-RELIEF-2026-08-18-v2",
    "VA": "VA-2026-05-26",
    "MAGNOLIA": "MAGNOLIA-IR-MAG-2025-10-22-v1",
}

RUBRICS = {
    "DEBT": (
        ScriptCriterion("intro", "Introduction and recorded line", "Verify client name; identify agent and Consumer Relief Group; disclose recorded line and state-resident debt-relief purpose."),
        ScriptCriterion("state", "State verification", "Verify the client still resides in the stated state."),
        ScriptCriterion("benefits", "Program benefit statement", "Explain potential 40–50% savings and 24–48 month debt-free timeframe without turning estimates into guarantees."),
        ScriptCriterion("current_company", "Current provider", "Ask who the client is working with."),
        ScriptCriterion("comparison_interest", "Comparison interest", "Ask whether the client wants to compare another debt-relief company."),
        ScriptCriterion("enrolled_unsettled", "Enrolled unsettled debt", "Ask how much enrolled debt remains unsettled."),
        ScriptCriterion("credit_card_debt", "Credit-card debt", "Ask the amount of credit-card debt."),
        ScriptCriterion("unsecured_loans", "Unsecured loans", "Ask unsecured-loan debt and distinguish collateral-backed debt."),
        ScriptCriterion("federal_tax", "Federal tax debt", "Ask the amount of federal tax debt."),
        ScriptCriterion("minimum_payments", "Payment status", "Ask whether minimum payments are current or behind."),
        ScriptCriterion("months_behind", "Months behind", "Ask how many months behind.", "Client is behind on payments."),
        ScriptCriterion("income", "Income confirmation", "Confirm that the client has income."),
        ScriptCriterion("email", "Email address", "Request a good email address."),
    ),
    "VA": (
        ScriptCriterion("intro", "Introduction and recorded line", "Verify client name; identify agent and US Home Advisors; disclose recorded line and mortgage-benefit purpose."),
        ScriptCriterion("loan_type", "Loan type", "Ask what type of loan the client has."),
        ScriptCriterion("veteran", "Veteran status", "Ask whether the client is a veteran.", "Current loan is FHA or Conventional."),
        ScriptCriterion("loan_balance", "Current loan balance", "Ask approximately what is owed on the property."),
        ScriptCriterion("home_value", "Home value", "Ask the estimated home value."),
        ScriptCriterion("other_debt", "Non-mortgage debt", "Ask debt excluding the home loan."),
        ScriptCriterion("equity", "Equity disbursement", "Ask desired equity disbursement if eligible.", "Client may be eligible for equity disbursement."),
        ScriptCriterion("credit", "Credit score", "Ask the estimated credit score."),
        ScriptCriterion("employment", "Employment status", "Ask employment status."),
        ScriptCriterion("property_type", "Property type", "Confirm single-family residence."),
        ScriptCriterion("primary_residence", "Primary residence", "Confirm whether it is the primary residence."),
        ScriptCriterion("payments_12", "Twelve payments", "Verify 12 or more payments on the current loan."),
        ScriptCriterion("late_payments", "Late mortgage payments", "Ask about payments over 30 days late during the last year."),
        ScriptCriterion("bankruptcy", "Bankruptcy or foreclosure", "Ask about bankruptcy or foreclosure during the last two years."),
        ScriptCriterion("email", "Email address", "Request an email for future reference."),
    ),
    "MAGNOLIA": (
        ScriptCriterion("intro", "Introduction and recorded line", "Verify client name; identify agent and Magnolia Bank; disclose recorded line and mortgage-benefit purpose."),
        ScriptCriterion("loan_type", "Loan type", "Ask whether the loan is VA, FHA, or Conventional."),
        ScriptCriterion("military_service", "Military service", "Ask whether the client or spouse served in the military."),
        ScriptCriterion("disability", "Service disability", "Ask whether service resulted in disability.", "Client or spouse served in the military."),
        ScriptCriterion("property_type", "Property type", "Confirm single-family residence."),
        ScriptCriterion("payments_6", "Six payments", "Verify six or more payments on the current loan."),
        ScriptCriterion("callback", "Callback number", "Provide callback number 1-833-800-1440."),
        ScriptCriterion("late_payments", "Late mortgage payments", "Ask about payments over 30 days late during the last year."),
        ScriptCriterion("bankruptcy", "Bankruptcy or foreclosure", "Ask about bankruptcy or foreclosure during the last two years."),
        ScriptCriterion("employment", "Employment status", "Ask employment status."),
        ScriptCriterion("loan_balance", "Current loan balance", "Ask the current loan balance and verify whether it exceeds $100,000."),
        ScriptCriterion("home_value", "Home value", "Ask the estimated home value."),
        ScriptCriterion("other_debt", "Non-mortgage debt", "Ask debt excluding the home loan."),
        ScriptCriterion("equity", "Equity interest", "Ask desired equity amount if the numbers make sense."),
        ScriptCriterion("credit", "Credit score", "Ask the estimated credit score."),
        ScriptCriterion("transition_explanation", "Credit transition", "Explain possible mortgage ineligibility and the debt-relief alternative accurately.", "Credit score is below 600."),
        ScriptCriterion("debt_10000", "$10,000 credit-card debt", "Ask whether credit-card debt is at least $10,000.", "Credit score is below 600."),
        ScriptCriterion("current_program", "Current debt-relief program", "Ask whether the client is using a debt-relief program.", "Credit score is below 600."),
        ScriptCriterion("current_company", "Current provider", "Ask who the client is working with.", "Client is using a debt-relief program."),
        ScriptCriterion("comparison_interest", "Comparison interest", "Ask whether the client wants to compare another debt-relief company.", "Client is using a debt-relief program."),
        ScriptCriterion("minimum_payments", "Minimum payments", "Ask whether minimum payments are current.", "Credit score is below 600."),
        ScriptCriterion("email", "Email address", "Request an email for future reference."),
    ),
}

# Read-only compatibility for historical rows and regrade tooling. New routing
# and persisted results always use MAGNOLIA.
SCRIPT_VERSIONS["MAGVA"] = SCRIPT_VERSIONS["MAGNOLIA"]
RUBRICS["MAGVA"] = RUBRICS["MAGNOLIA"]


def rubric_prompt(program: str) -> str:
    criteria = RUBRICS[program]
    lines = []
    for item in criteria:
        condition = f" Conditional: {item.conditional}" if item.conditional else ""
        lines.append(f"- {item.key}: {item.name}. {item.requirement}{condition}")
    return "\n".join(lines)


def score_script(program: str, raw_results: object, transcript: str) -> dict:
    supplied = {
        str(item.get("key")): item for item in (raw_results or [])
        if isinstance(item, dict) and item.get("key")
    }
    results, earned, available = [], 0, 0
    for criterion in RUBRICS[program]:
        item = supplied.get(criterion.key, {})
        status = str(item.get("status") or "fail").strip().lower().replace(" ", "_")
        if status == "partial":
            status = "pass"
        if status == "unclear_audio":
            status = "not_applicable"
        if status not in {"pass", "fail", "not_applicable"}:
            status = "fail"
        evidence = str(item.get("evidence") or "").strip()
        verified = evidence_is_verifiable(evidence, transcript)
        if status == "pass" and not verified:
            status = "fail"
        if status != "not_applicable":
            available += 1
            earned += int(status == "pass")
        results.append({
            "key": criterion.key, "name": criterion.name, "status": status,
            "evidence": evidence if verified else "", "evidence_verified": verified,
            "rationale": str(item.get("rationale") or "").strip(),
            "conditional": criterion.conditional,
        })
    return {
        "criteria": results,
        "score": round(earned / available * 100) if available else 0,
        "points_earned": earned, "points_available": available,
        "script_version": SCRIPT_VERSIONS[program],
    }


def apply_hangup_reachability(program: str, scoring: dict, call_end: dict) -> dict:
    """Exclude only questions demonstrably not reached after a customer hangup."""
    results = [dict(item) for item in scoring["criteria"]]
    completed_indexes = [
        index for index, item in enumerate(results)
        if item["status"] == "pass" and item.get("evidence_verified")
    ]
    last_index = max(completed_indexes) if completed_indexes else None
    last_step = results[last_index]["key"] if last_index is not None else None
    call_end["last_completed_script_step"] = last_step

    confirmed_customer_hangup = (
        call_end.get("call_end_reason") == "CUSTOMER_HANGUP"
        and float(call_end.get("hangup_confidence") or 0) >= 0.8
    )
    if confirmed_customer_hangup:
        # The opening remains gradeable even when no script step was completed.
        cutoff = last_index if last_index is not None else 0
        for index, item in enumerate(results):
            if index > cutoff and item["status"] == "fail":
                item["status"] = "NOT_REACHED_CUSTOMER_HANGUP"
                item["rationale"] = (
                    "The customer disconnected before the agent reasonably reached this step."
                )
                item["evidence"] = ""
                item["evidence_verified"] = False

    earned = sum(item["status"] == "pass" for item in results)
    available = sum(
        item["status"] in {"pass", "fail"} for item in results
    )
    updated = dict(scoring)
    updated.update({
        "criteria": results,
        "score": round(earned / available * 100) if available else 0,
        "points_earned": earned,
        "points_available": available,
        "last_completed_script_step": last_step,
        "flags": [call_end["agent_termination_flag"]]
        if call_end.get("agent_termination_flag") else [],
    })
    return updated
