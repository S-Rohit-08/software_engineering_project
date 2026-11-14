from __future__ import annotations

import re

from app.schemas import QualityIssue, Requirement


VAGUE = {"fast", "secure", "easy", "appropriate", "efficient", "robust", "user-friendly", "adequate", "clear", "consistent"}
UNDEFINED_TERMS = {"etc", "as needed", "where applicable", "appropriate", "suitable"}


def analyse(requirements: list[Requirement]) -> list[QualityIssue]:
    issues: list[QualityIssue] = []
    for req in requirements:
        statement = req.statement.lower()
        criteria_text = " ".join(req.acceptance_criteria).lower()
        vague_statement = any(word in statement for word in VAGUE)
        vague_criteria = any(word in criteria_text for word in VAGUE)
        if vague_statement:
            issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=req.id, check="Ambiguity", severity="Medium", message="The requirement contains a qualitative term without a measurable threshold.", recommendation="Define an observable metric, limit, or acceptance test."))
        if not req.evidence:
            issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=req.id, check="Missing evidence", severity="High", message="No source evidence is attached.", recommendation="Link an approved source or mark the item as an explicit stakeholder decision."))
        if not req.acceptance_criteria or any("reviewer" in item.lower() for item in req.acceptance_criteria) or vague_criteria:
            detail = "Acceptance criteria contain qualitative wording without a measurable threshold." if vague_criteria else "Acceptance criteria are absent or not yet measurable."
            issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=req.id, check="Lack of testability", severity="Medium", message=detail, recommendation="Add pass/fail criteria, test data, and expected outcome."))
        if any(term in statement for term in UNDEFINED_TERMS):
            issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=req.id, check="Undefined terminology", severity="Medium", message="The requirement contains a term whose meaning or boundary is not defined.", recommendation="Define the term in a glossary or replace it with an observable condition."))
        if len(req.statement.split()) < 7:
            issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=req.id, check="Potential incompleteness", severity="Medium", message="The requirement is too brief to identify actor, condition, and expected outcome.", recommendation="Clarify the actor, trigger, rule, outcome, and exception path with a stakeholder."))
    control_categories = {"Security", "Privacy", "Regulatory"}
    if requirements and not any(control_categories.intersection(category.value for category in req.categories) for req in requirements):
        issues.append(QualityIssue(
            id=f"QI-{len(issues)+1:03d}", check="Missing security or compliance requirements",
            severity="Low", message="No draft requirement is classified as security, privacy, or regulatory.",
            recommendation="Confirm project-level control applicability and add evidence-backed requirements where needed.",
        ))

    for index, first in enumerate(requirements):
        normalized = set(re.findall(r"[a-z]{5,}", first.statement.lower()))
        for second in requirements[index + 1:]:
            other = set(re.findall(r"[a-z]{5,}", second.statement.lower()))
            if normalized and len(normalized & other) / len(normalized | other) > 0.72:
                issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=first.id, check="Duplication", severity="Medium", message=f"Potential overlap with {second.id}.", recommendation="Merge, differentiate scope, or link the requirements."))
            negation_words = {"not", "never", "without", "prohibit"}
            shared = normalized & other
            if shared and bool(negation_words & set(first.statement.lower().split())) != bool(negation_words & set(second.statement.lower().split())):
                issues.append(QualityIssue(id=f"QI-{len(issues)+1:03d}", requirement_id=first.id, check="Potential conflict", severity="High", message=f"Potentially opposing statements detected with {second.id}.", recommendation="Ask the accountable stakeholders to resolve the conflict and record the decision."))
    return issues


def clarification_questions(issues: list[QualityIssue]) -> list[str]:
    """Turn deterministic findings into a small, actionable human-review queue."""
    questions: list[str] = []
    seen: set[tuple[str | None, str]] = set()
    templates = {
        "Ambiguity": "What measurable threshold or observable outcome should replace the qualitative wording?",
        "Potential incompleteness": "Who performs this action, what triggers it, and what happens when it cannot complete?",
        "Lack of testability": "What pass/fail acceptance test, test data, and expected result will verify this requirement?",
        "Missing evidence": "Which approved stakeholder statement, policy, or source document supports this requirement?",
        "Undefined terminology": "How should the undefined term be defined in the project glossary or business rules?",
        "Potential conflict": "Which accountable stakeholder should resolve the conflicting expectations, and what is the decision?",
        "Duplication": "Should the overlapping requirements be merged, separated by scope, or explicitly linked?",
        "Missing security or compliance requirements": "Which security, privacy, and regulatory controls apply to this project, and what approved sources support them?",
    }
    for issue in issues:
        project_level_check = issue.check == "Missing security or compliance requirements"
        key = (None if project_level_check else issue.requirement_id, issue.check)
        if key in seen:
            continue
        seen.add(key)
        prefix = f"{issue.requirement_id}: " if issue.requirement_id else "Project: "
        clarification = issue.recommendation if issue.check == "Ambiguity" else templates.get(issue.check, issue.recommendation)
        questions.append(prefix + clarification)
    return questions
