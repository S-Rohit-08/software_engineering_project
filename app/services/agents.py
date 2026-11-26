"""The staged multi-agent workflow used by FinReq Studio.

Specialised agents extract requirements, assess compliance/risk, derive
artefacts, and recommend an SDLC. They never approve requirements or make a
legal determination; those decisions remain with human reviewers.
"""
from __future__ import annotations

from app.schemas import Project, Requirement, SdlcRecommendation
from app.services.generator import generate_evidence_drafts
from app.services.quality import analyse, clarification_questions
from app.services.sdlc import recommend
from app.services.compliance import analyse as analyse_compliance
from app.services.artefacts import build as build_artefacts
from app.services.evaluation import measure
from app.services.llm import enabled as llm_enabled
from app.services.llm import extract_sdlc_factors, explain_sdlc_recommendation, review_financial_risks, review_requirement_quality


class RequirementsAgent:
    """Extracts, classifies, and quality-checks evidence-grounded requirements."""

    name = "Requirements Agent"
    responsibility = "Requirement extraction, classification, traceability, and quality review"

    def run(self, project: Project, evidence: list[dict], requirements: list[Requirement] | None = None) -> list[Requirement]:
        project.requirements = requirements or generate_evidence_drafts(project.functionality, evidence)
        project.quality_issues = analyse(project.requirements)
        project.clarification_questions = clarification_questions(project.quality_issues)
        return project.requirements


class QualityAnalysisAgent:
    """Adds LLM quality findings to deterministic requirement checks."""

    name = "Quality Analysis Agent"
    responsibility = "LLM review for ambiguity, completeness, conflicts, and testability"

    def run(self, project: Project) -> bool:
        if not llm_enabled():
            return False
        try:
            project_context_entries = [
                chunk.get("text", "")
                for document in project.documents if document.get("name") in {"Project context", "Stakeholder interview"}
                for chunk in document.get("chunks", [])
            ]
            project_context = (
                f"Functionality: {project.functionality}; sector: {project.sector}; "
                f"jurisdiction: {project.jurisdiction}; project context: {' | '.join(project_context_entries)}"
            )
            model_issues = review_requirement_quality(project.requirements, project_context)
        except (RuntimeError, ValueError, TypeError, KeyError):
            return False
        seen = {(item.requirement_id, item.check.casefold(), item.message.casefold()) for item in project.quality_issues}
        for issue in model_issues:
            key = (issue.requirement_id, issue.check.casefold(), issue.message.casefold())
            if key not in seen:
                project.quality_issues.append(issue)
                seen.add(key)
        project.clarification_questions = clarification_questions(project.quality_issues)
        return True


class ComplianceRiskAgent:
    """Maps financial-sector controls and raises reviewable risk entries."""

    name = "Compliance & Risk Agent"
    responsibility = "Financial control mapping, risk register generation, and traceability"

    def run(self, project: Project) -> bool:
        project.risks, project.traceability = analyse_compliance(project.requirements, project.jurisdiction)
        if not llm_enabled():
            return False
        try:
            llm_risks = review_financial_risks(project.requirements)
        except (RuntimeError, ValueError, TypeError, KeyError):
            return False
        existing = {(risk.requirement_id, risk.category) for risk in project.risks}
        for risk in llm_risks:
            key = (risk.requirement_id, risk.category)
            if key in existing:
                # Keep the deterministic rule's severity and ID, but use the
                # model's requirement-specific explanation and mitigation.
                baseline = next(item for item in project.risks if (item.requirement_id, item.category) == key)
                baseline.rationale = risk.rationale or baseline.rationale
                baseline.mitigation = risk.mitigation or baseline.mitigation
                continue
            project.risks.append(risk)
            existing.add(key)
        for record in project.traceability:
            record.risk_ids = [risk.id for risk in project.risks if risk.requirement_id == record.requirement_id]
        return True


class DocumentationAgent:
    """Produces derived artefacts without inventing uncited requirements."""

    name = "Documentation Agent"
    responsibility = "SRS, user-story, use-case, traceability, risk, and open-issue artefacts"

    def run(self, project: Project) -> None:
        project.evaluation = measure(project)
        project.artefacts = build_artefacts(project)


class GovernanceSdlcAgent:
    """Assesses risk/control signals and produces a transparent SDLC advisory."""

    name = "Governance & SDLC Agent"
    responsibility = "Risk and control assessment, SDLC ranking, and approval-gate planning"

    def __init__(self) -> None:
        self.llm_assisted = False
        self.factor_extraction_llm_assisted = False
        self.factor_extraction_fallback_reason = ""

    def run(self, project: Project) -> SdlcRecommendation:
        self.factor_extraction_llm_assisted = False
        self.factor_extraction_fallback_reason = ""
        self.llm_assisted = False
        project_context = "\n".join(
            chunk.get("text", "")
            for document in project.documents if document.get("name") in {"Project context", "Stakeholder interview"}
            for chunk in document.get("chunks", [])
        )
        assessment = None
        if llm_enabled():
            try:
                assessment = extract_sdlc_factors(project_context or project.functionality, project.requirements)
                self.factor_extraction_llm_assisted = True
            except (RuntimeError, ValueError, TypeError, KeyError) as exc:
                # Fall back to conservative source-matching rules; scoring will
                # explicitly label those factors and exclude unknowns.
                self.factor_extraction_fallback_reason = f"{type(exc).__name__}: {str(exc)[:220]}"
                assessment = None
        else:
            self.factor_extraction_fallback_reason = "LLM provider is not configured; using evidence-matched rule fallback."
        project.sdlc = recommend(project.requirements, project, assessment)
        if llm_enabled():
            try:
                self.llm_assisted = explain_sdlc_recommendation(project.sdlc, project.requirements)
            except (RuntimeError, ValueError, TypeError, KeyError):
                pass
        return project.sdlc
