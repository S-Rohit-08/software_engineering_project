"""Derived, exportable requirement-engineering artefacts."""
from __future__ import annotations

import re

from app.schemas import Category, Project, Requirement


def _source_refs(requirement: Requirement) -> list[dict]:
    return [{
        "document_id": item.document_id,
        "document_name": item.document_name,
        "chunk_id": item.chunk_id,
        "source_url": item.source_url,
        "source_version": item.source_version,
        "effective_date": item.effective_date,
    } for item in requirement.evidence]


def _actor(statement: str) -> str:
    match = re.match(r"^(?:The|A|An)\s+([A-Za-z][A-Za-z /-]{0,40}?)\s+(?:shall|must|should|can|may|will)\b", statement.strip(), re.I)
    if not match:
        return "Actor to be confirmed with stakeholders"
    actor = match.group(1).strip()
    # Infrastructure nouns are not user or stakeholder roles. Avoid promoting
    # phrases such as "payment service" or "core banking platform" to actors.
    if any(term in actor.casefold().split() for term in {"system", "application", "platform", "service", "software"}):
        return "Actor to be confirmed with stakeholders"
    return actor


def _trigger(statement: str) -> str:
    match = re.search(r"\b(when|after|upon|once|if|before)\s+([^,;.]+)", statement, re.I)
    return f"{match.group(1).capitalize()} {match.group(2).strip()}" if match else "Trigger to be confirmed with stakeholders"


def _use_case(requirement: Requirement) -> dict:
    actor = _actor(requirement.statement)
    story_statement = requirement.statement[:1].lower() + requirement.statement[1:]
    return {
        "id": f"UC-{requirement.id.removeprefix('REQ-')}",
        "name": requirement.statement[:100] or "Use case to be named by stakeholders",
        "actors": [actor],
        "trigger": _trigger(requirement.statement),
        "preconditions": requirement.assumptions or ["Preconditions to be confirmed with stakeholders"],
        "main_flow": [requirement.statement] if requirement.statement else ["Main flow to be confirmed with stakeholders"],
        "alternate_flows": ["Failure, rejection, and exception paths to be confirmed with stakeholders"],
        "postconditions": requirement.acceptance_criteria or ["Observable postconditions to be confirmed with stakeholders"],
        "business_justification": requirement.business_justification,
        "user_story": f"As a {actor.lower()}, I want {story_statement} so that {requirement.business_justification}",
        "requirement_id": requirement.id,
        "sources": _source_refs(requirement),
    }


def _stakeholder_workflow(project: Project) -> list[dict]:
    steps = []
    for document in project.documents:
        if document.get("name") not in {"Project context", "Stakeholder interview"}:
            continue
        for chunk in document.get("chunks", []):
            steps.append({
                "sequence": len(steps) + 1,
                "source_document": document.get("name"),
                "source_chunk_id": chunk.get("id"),
                "description": chunk.get("text", ""),
                "review_note": "Project context detail; confirm sequence, branches, and ownership with the process owner.",
            })
    return steps


def _category_requirements(project: Project, category: Category) -> list[dict]:
    return [{
        "requirement_id": item.id,
        "statement": item.statement,
        "acceptance_criteria": item.acceptance_criteria,
        "dependencies": item.dependencies,
        "sources": _source_refs(item),
        "review_status": item.approval_status,
    } for item in project.requirements if category in item.categories]


def build(project: Project) -> dict:
    requirements = project.requirements
    return {
        "srs": {"title": f"Software Requirements Specification: {project.functionality}", "requirements": [item.model_dump(mode="json") for item in requirements]},
        "requirement_history": [item.model_dump(mode="json") for item in project.requirement_history],
        "sdlc_history": [item.model_dump(mode="json") for item in project.sdlc_history],
        "user_stories": [{"id": f"US-{item.id.removeprefix('REQ-')}", "story": f"As a relevant stakeholder, I want {item.statement[:1].lower() + item.statement[1:]} so that {item.business_justification}", "acceptance_criteria": item.acceptance_criteria, "requirement_id": item.id, "sources": _source_refs(item)} for item in requirements],
        "use_cases": [_use_case(item) for item in requirements],
        "process_workflows": _stakeholder_workflow(project),
        "data_requirements": _category_requirements(project, Category.DATA),
        "interface_requirements": _category_requirements(project, Category.INTEGRATION),
        "risk_register": [item.model_dump(mode="json") for item in project.risks],
        "traceability_matrix": [item.model_dump(mode="json") for item in project.traceability],
        "assumptions_and_dependencies": [{"requirement_id": item.id, "assumptions": item.assumptions, "dependencies": item.dependencies, "sources": _source_refs(item)} for item in requirements],
        "open_issues": [item.model_dump(mode="json") for item in project.quality_issues if item.severity in {"High", "Medium"}],
        "compliance_control_matrix": [{"requirement_id": item.id, "mappings": [mapping.model_dump(mode="json") for mapping in item.compliance_mappings]} for item in requirements],
        "clarification_queue": project.clarification_questions,
        "approval_register": [item.model_dump(mode="json") for item in project.approvals],
        "evaluation": project.evaluation.model_dump(mode="json") if project.evaluation else None,
    }
