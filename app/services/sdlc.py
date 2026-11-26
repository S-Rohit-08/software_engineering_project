from __future__ import annotations

import re

from app.schemas import Category, Project, Requirement, SdlcFactor, SdlcOption, SdlcRecommendation, WorkflowPhase


# Shared factors use a 1–5 scale. Unknown factors are excluded from comparison.
# The model profiles encode general method characteristics from the project's
# stated selection criteria; they are an explicit baseline pending expert
# elicitation, not empirically trained or expert-calibrated parameters.
_FACTOR_LABELS = {
    "stability": ("Requirement stability", "Unstable / changing", "Stable / fixed"),
    "clarity": ("Requirement clarity", "Unclear / incomplete", "Clear / specified"),
    "failure_impact": ("Consequence of failure", "Low impact", "Very high impact"),
    "risk_uncertainty": ("Risk and uncertainty", "Well understood / low uncertainty", "High uncertainty needing repeated risk analysis"),
    "complexity": ("Technical complexity", "Low / standalone", "High / integrated"),
    "prototype_need": ("Need for prototyping", "Little need", "Strong need"),
    "schedule_pressure": ("Schedule pressure", "Flexible", "Urgent / time-boxed"),
    "feedback": ("Stakeholder feedback availability", "Unavailable / infrequent", "Available / frequent"),
    "verification": ("Verification and validation rigor", "Ordinary testing", "Formal requirement-linked V&V"),
    "delivery_cadence": ("Delivery cadence", "One planned release", "Continuous / frequent releases"),
    "modularity": ("Scope modularity", "Tightly coupled", "Independent deliverable increments"),
}

# Suitability profiles share the same factors. Equal factor weights are used
# until qualified reviewers provide defensible weights (for example through
# pairwise comparison); unknown evidence never receives an assumed score.
_MODEL_PROFILES: dict[str, dict[str, int]] = {
    "Waterfall": {"stability": 5, "clarity": 5, "failure_impact": 3, "risk_uncertainty": 1, "complexity": 3, "prototype_need": 1, "schedule_pressure": 2, "feedback": 2, "verification": 3, "delivery_cadence": 1, "modularity": 2},
    "V-Shape": {"stability": 5, "clarity": 5, "failure_impact": 5, "risk_uncertainty": 2, "complexity": 3, "prototype_need": 1, "schedule_pressure": 2, "feedback": 2, "verification": 5, "delivery_cadence": 1, "modularity": 2},
    "Prototyping": {"stability": 2, "clarity": 1, "failure_impact": 3, "risk_uncertainty": 3, "complexity": 3, "prototype_need": 5, "schedule_pressure": 3, "feedback": 5, "verification": 2, "delivery_cadence": 3, "modularity": 2},
    "RAD": {"stability": 2, "clarity": 3, "failure_impact": 2, "risk_uncertainty": 2, "complexity": 2, "prototype_need": 3, "schedule_pressure": 5, "feedback": 5, "verification": 2, "delivery_cadence": 4, "modularity": 5},
    "Spiral": {"stability": 2, "clarity": 2, "failure_impact": 5, "risk_uncertainty": 5, "complexity": 5, "prototype_need": 5, "schedule_pressure": 2, "feedback": 3, "verification": 4, "delivery_cadence": 3, "modularity": 3},
    "Incremental": {"stability": 3, "clarity": 4, "failure_impact": 3, "risk_uncertainty": 3, "complexity": 4, "prototype_need": 2, "schedule_pressure": 3, "feedback": 3, "verification": 3, "delivery_cadence": 4, "modularity": 5},
    "Agile": {"stability": 1, "clarity": 2, "failure_impact": 2, "risk_uncertainty": 2, "complexity": 3, "prototype_need": 3, "schedule_pressure": 3, "feedback": 5, "verification": 2, "delivery_cadence": 4, "modularity": 3},
    "DevSecOps": {"stability": 3, "clarity": 3, "failure_impact": 4, "risk_uncertainty": 4, "complexity": 4, "prototype_need": 2, "schedule_pressure": 3, "feedback": 3, "verification": 5, "delivery_cadence": 5, "modularity": 4},
    "Agile–V-Model hybrid": {"stability": 3, "clarity": 4, "failure_impact": 5, "risk_uncertainty": 4, "complexity": 4, "prototype_need": 2, "schedule_pressure": 3, "feedback": 4, "verification": 5, "delivery_cadence": 4, "modularity": 3},
}

_MODEL_SUITABILITY = {
    "Waterfall": "Stable, well-specified scope planned through sequential stages and a controlled release.",
    "V-Shape": "Stable, well-specified scope where each specification stage has corresponding verification and validation.",
    "Prototyping": "Unclear user needs or interfaces that should be explored through prototypes and stakeholder feedback.",
    "RAD": "Time-boxed delivery with available users and modular scope that can be developed rapidly.",
    "Spiral": "High uncertainty, technical complexity, or failure impact that needs repeated risk analysis and risk-reduction cycles.",
    "Incremental": "Scope that can be divided into independently valuable, testable releases.",
    "Agile": "Evolving requirements supported by frequent stakeholder feedback and iterative delivery.",
    "DevSecOps": "Frequent or continuous delivery where automated security and operational assurance are central.",
    "Agile–V-Model hybrid": "Evolving scope combined with formal verification, validation, and assurance gates.",
}


def _requirement_ids(requirements: list[Requirement], categories: set[Category]) -> list[str]:
    return [requirement.id for requirement in requirements if categories & set(requirement.categories)]


def _factor(name: str, score: int, value: str, rationale: str, requirement_ids: list[str] | None = None) -> SdlcFactor:
    return SdlcFactor(name=name, score=score, value=value, rationale=rationale, requirement_ids=requirement_ids or [])


def _fit_score(values: dict[str, int], known: set[str], profile: dict[str, int]) -> int:
    """Equal-weight profile similarity; 0–100 is relative fit, not probability."""
    if not known:
        return 50
    mean_distance = sum(abs(values[key] - profile[key]) / 4 for key in known) / len(known)
    return round(100 * (1 - mean_distance))


def _matched_evidence(text: str, patterns: tuple[str, ...]) -> tuple[re.Match | None, int | None]:
    """Return one explicit evidence match and its factor score; otherwise unknown."""
    for score, pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            prefix = text[max(0, match.start() - 45):match.start()]
            if re.search(r"\b(no|not|without|never|rarely|hardly)\b[^.!?;]{0,40}$", prefix, re.IGNORECASE):
                continue
            return match, score
    return None, None


def _rule_assessment(text: str) -> dict[str, dict]:
    """Conservative evidence-only fallback used when LLM factor extraction fails."""
    patterns = {
        "stability": ((1, r"\b(frequent(?:ly)? changing|changes every|evolving requirements|rapidly changing)\b"), (5, r"\b(stable requirements|rarely change|fixed requirements|finali[sz]ed|unchangeable)\b")),
        "clarity": ((1, r"\b(unclear|uncertain|not specified|incomplete requirements|requirements are vague|unknown requirements)\b"), (5, r"\b(fully specified|clearly defined|clearly documented|requirements are clear|scope.{0,30}fixed|acceptance criteria.{0,30}defined|finali[sz]ed)\b")),
        "failure_impact": ((1, r"\b(non[- ]critical|minor inconvenience|low impact|use the existing (?:booklet|manual|paper process)|existing (?:booklet|manual) is available as a fallback|temporarily unavailable.{0,60}(?:use|using) the existing.{0,30}(?:booklet|manual|paper process))\b"), (5, r"\b(serious consequences|severe consequences|serious harm|life[- ]threatening|financial loss|critical service|major outage)\b")),
        "risk_uncertainty": ((1, r"\b(low uncertainty|well[- ]understood risks?|proven technology|well[- ]known solution|routine risks?)\b"), (5, r"\b(uncertaint(?:y|ies)|unknowns?|unproven technology|emerging risks?|repeated risk analysis|ongoing risk assessment|identify and address potential problems|evaluate potential risks?)\b")),
        "complexity": ((1, r"\b(small[, ]+standalone|simple standalone|no external integrations|no external system connections)\b"), (5, r"\b(multiple integrations|complex integration|enterprise[- ]wide|national scale|millions of|thousands of)\b")),
        "prototype_need": ((1, r"\b(no prototype|no prototyping|no experimental features)\b"), (5, r"\b(prototype|prototyping|technical uncertainty|unproven technology|uncertain interface)\b")),
        "schedule_pressure": ((1, r"\b(flexible schedule|no deadline|no schedule constraint)\b"), (5, r"\b(urgent|time[- ]boxed|tight deadline|launch within|deliver within|by the end of)\b")),
        "feedback": ((1, r"\b(no stakeholder feedback|stakeholders unavailable|no user feedback)\b"), (5, r"\b(weekly feedback|frequent feedback|available for feedback|regular user feedback|stakeholders participate)\b")),
        "verification": ((1, r"\b(no formal verification|informal testing only)\b"), (5, r"\b(formal verification|verification and validation|requirement[- ]linked tests|test each requirement|independent verification|formal sign[- ]off)\b")),
        "delivery_cadence": ((1, r"\b(one|single) planned release\b"), (5, r"\b(continuous delivery|continuous deployment|daily releases|frequent releases)\b")),
        "modularity": ((1, r"\b(tightly coupled|inseparable components|single indivisible release)\b"), (5, r"\b(independent modules|independently deliverable|modular scope|separate increments|phased releases)\b")),
    }
    result = {}
    for key, choices in patterns.items():
        match, score = _matched_evidence(text, choices)
        result[key] = {"score": score, "evidence": match.group(0) if match else "", "rationale": "Rule-based fallback; confirm this factor with the project team." if match else "No explicit supporting text found; excluded from model ranking."}
    return result


def _assessment_to_factors(assessment: dict[str, dict], requirements: list[Requirement]) -> tuple[dict[str, int], set[str], list[SdlcFactor]]:
    values: dict[str, int] = {}
    known: set[str] = set()
    displayed: list[SdlcFactor] = []
    for key, (name, low_label, high_label) in _FACTOR_LABELS.items():
        entry = assessment.get(key, {})
        score = entry.get("score")
        evidence = str(entry.get("evidence", "")).strip()
        rationale = str(entry.get("rationale", "")).strip()
        # An LLM rating without an exact source quote is treated as unknown.
        if isinstance(score, bool) or not isinstance(score, int) or score not in range(1, 6) or not evidence:
            score = 3
            value = "Not evidenced"
            rationale = rationale or "No validated supporting evidence was found; this factor is excluded from ranking."
        else:
            values[key] = int(score)
            known.add(key)
            value = low_label if score <= 2 else high_label if score >= 4 else "Moderate"
            rationale = f"Evidence: ‘{evidence}’. {rationale}" if rationale else f"Evidence: ‘{evidence}’."
        linked_ids = _requirement_ids(requirements, {Category.SECURITY, Category.PRIVACY, Category.REGULATORY, Category.AUDIT}) if key in {"failure_impact", "verification"} else []
        displayed.append(_factor(name, int(score), value, rationale, linked_ids))
    return values, known, displayed


def recommend(
    requirements: list[Requirement],
    project: Project | None = None,
    factor_assessment: dict[str, dict] | None = None,
) -> SdlcRecommendation:
    """Rank model profiles using evidence-backed, equally weighted project factors."""
    project_text = " ".join(
        [project.functionality if project else ""]
        + [chunk.get("text", "") for doc in (project.documents if project else [])
           if doc.get("name") in {"Project context", "Stakeholder interview"}
           for chunk in doc.get("chunks", [])]
        + [req.statement for req in requirements]
        + [source.excerpt for req in requirements for source in req.evidence if not source.document_id.startswith("KB-")]
    )
    assessment = factor_assessment if factor_assessment is not None else _rule_assessment(project_text)
    factor_values, known_factors, factors = _assessment_to_factors(assessment, requirements)
    options = [
        SdlcOption(name=name, score=_fit_score(factor_values, known_factors, profile), suitability=_MODEL_SUITABILITY[name])
        for name, profile in _MODEL_PROFILES.items()
    ]
    options.sort(key=lambda option: (-option.score, option.name))
    choice = options[0].name
    margin = options[0].score - options[1].score if len(options) > 1 else 0
    if not known_factors:
        summary = "No SDLC decision factors were supported by explicit evidence, so all models have the same neutral relative score."
    else:
        summary = f"The ranking compares {len(known_factors)} evidence-backed factors with equal weight; factors without validated evidence are excluded."
    if margin < 5:
        summary += " The top options are close, so the ranking is inconclusive and needs reviewer judgment."
    else:
        summary += f" {choice} is the best profile match in this comparison."
    return SdlcRecommendation(
        recommended_sdlc=choice,
        factors=factors,
        options=options,
        justification=summary + " Scores are relative fit points, not probabilities or measured accuracy; approve the model only after project review.",
        workflow=[
            WorkflowPhase(phase="Validate requirements", activities=["Resolve quality issues and stakeholder conflicts", "Confirm stability, schedule, change, and failure-impact assumptions", "Confirm regulatory and policy applicability with authorised reviewers", "Prioritise and baseline requirements with source traceability"], roles=["Business analyst", "Product owner", "Compliance officer", "Customer representative"], deliverables=["Validated requirements", "Source traceability matrix", "SDLC factor assessment"], gate="Business and compliance reviewers confirm project assumptions and requirement baseline"),
            WorkflowPhase(phase="Plan the model", activities=["Review ranked SDLC options", "Threat-model sensitive data, identities, interfaces, and financial transactions", "Plan risk analysis and control ownership", "Map requirements to verification evidence and define stage or iteration gates"], roles=["Project manager", "Architect", "Security officer", "Compliance officer", "Risk owner"], deliverables=["Approved SDLC decision", "Threat model", "Risk register", "Verification and compliance plan"], gate="Project manager, architect, security, and compliance reviewers approve the plan"),
            WorkflowPhase(phase="Develop and validate", activities=["Build planned scope", "Test requirements against measurable acceptance criteria", "Run security, privacy, access-control, and transaction-integrity checks where applicable", "Review resilience, audit evidence, stakeholder feedback, and open risks"], roles=["Developers", "QA", "Security officer", "Operations", "Customer representative"], deliverables=["Working increment or verified stage", "Test and security evidence", "Updated traceability matrix", "Resolved issue record"], gate="Quality, security, and business owners accept evidence before progression"),
            WorkflowPhase(phase="Release and learn", activities=["Confirm required compliance and security approvals", "Release approved scope with rollback and monitoring plans", "Monitor operational and control outcomes", "Reassess requirement changes, incidents, and risks"], roles=["Operations", "Product owner", "Project manager", "Security officer", "Compliance officer"], deliverables=["Release and approval record", "Monitoring and rollback plan", "Updated SDLC assessment"], gate="Documented security and compliance approval is required before production release"),
        ],
    )
