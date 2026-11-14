"""Versioned financial-sector baseline and jurisdiction-scoped reference material.

The cross-jurisdictional entries below are engineering control themes, not laws.
Jurisdiction-specific regulatory summaries are added only where curated sources
are available and are clearly marked for human applicability review.
"""
from __future__ import annotations

from app.services.documents import chunk_text


FINANCIAL_BASELINE = (
    {
        "id": "KB-FIN-ACCESS", "name": "Financial control baseline — identity and access",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: define identity proofing where relevant, authentication, "
            "least-privilege authorization, privileged access review, separation of duties, session protection, "
            "and auditable access changes. Select controls based on the institution, product, threat model, and "
            "applicable jurisdiction. This is not a regulation or legal interpretation."
        ),
    },
    {
        "id": "KB-FIN-DATA", "name": "Financial control baseline — data protection",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: classify sensitive financial and personal data; minimise "
            "collection; define purpose, consent where applicable, retention, deletion, encryption, masking, "
            "key management, and controlled data exports. Record evidence for data handling decisions. Applicable "
            "privacy obligations depend on jurisdiction and must be confirmed by an authorised reviewer."
        ),
    },
    {
        "id": "KB-FIN-AUDIT", "name": "Financial control baseline — audit and traceability",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: preserve attributable, time-stamped, tamper-evident records "
            "for material decisions, transactions, privileged actions, approvals, and configuration changes. Define "
            "review, retention, access, and export requirements for audit evidence. Retention periods and legal "
            "duties must be supplied or confirmed for the applicable institution and jurisdiction."
        ),
    },
    {
        "id": "KB-FIN-RESILIENCE", "name": "Financial control baseline — service resilience",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: specify service availability, recovery objectives, backups, "
            "reconciliation after interruption, incident response, capacity, dependency failure handling, and tested "
            "business continuity procedures. Set measurable targets with accountable service owners; do not infer "
            "targets or regulatory obligations from this summary."
        ),
    },
    {
        "id": "KB-FIN-TRANSACTION", "name": "Financial control baseline — transaction integrity",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: define transaction authorization, idempotency, limits, "
            "duplicate prevention, ledger consistency, settlement or reconciliation, exception handling, reversal, "
            "and customer or operator notifications. Payment, lending, insurance, investment, and banking products "
            "have different requirements; confirm the applicable product rules and controls."
        ),
    },
    {
        "id": "KB-FIN-THIRDPARTY", "name": "Financial control baseline — integrations and third parties",
        "authority": "Prototype engineering baseline", "jurisdiction": "Cross-jurisdictional",
        "version": "1.0", "text": (
            "Financial system engineering baseline: inventory external and legacy dependencies, define interface "
            "authentication, data-sharing limits, timeout and retry behavior, failure isolation, vendor ownership, "
            "monitoring, and evidence needed to review service-provider risks. Institution policy and applicable "
            "outsourcing rules must be provided or confirmed by authorised reviewers."
        ),
    },
)

INDIA_RBI_SOURCES = (
    {
        "id": "KB-RBI-KYC-2024", "name": "India · RBI KYC Directions summary",
        "authority": "Reserve Bank of India", "jurisdiction": "India", "effective_date": "2016-02-25",
        "version": "Updated 2024-11-06",
        "source_url": "https://www.rbi.org.in/commonman/Upload/English/Notification/PDFs/MD18KYCF6E92C82E1E1419D87323E3869BC9F13.pdf",
        "text": (
            "Approved reference summary: Reserve Bank of India Know Your Customer (KYC) Directions, 2016, updated "
            "6 November 2024. For applicable regulated entities, assess customer due diligence, identity verification, "
            "KYC record handling, Central KYC Records Registry obligations where applicable, and review or audit "
            "evidence. Confirm regulated-entity scope, product applicability, retention obligations, and the current "
            "direction with authorised compliance or legal reviewers."
        ),
    },
    {
        "id": "KB-RBI-ITG-2023", "name": "India · RBI IT Governance Directions summary",
        "authority": "Reserve Bank of India", "jurisdiction": "India", "effective_date": "2024-04-01",
        "version": "Directions issued 2023-11-07",
        "source_url": "https://systemhealth.rbi.org.in/Scripts/BS_ViewMasDirections.aspx_id%3D12562%283%29.html",
        "text": (
            "Approved reference summary: RBI Information Technology Governance, Risk, Controls and Assurance Practices "
            "Directions, 2023, effective 1 April 2024. For applicable regulated entities, analyse IT governance, risk "
            "management, assurance, access controls, audit evidence, incident management, business continuity and "
            "disaster recovery. Confirm entity scope and materiality with authorised compliance and security owners."
        ),
    },
    {
        "id": "KB-RBI-DPSC-2021", "name": "India · RBI Digital Payment Security Controls summary",
        "authority": "Reserve Bank of India", "jurisdiction": "India", "effective_date": "2021-02-18",
        "version": "Master Direction 2021",
        "source_url": "https://systemhealth.rbi.org.in/Scripts/BS_ViewMasDirections.aspx_id%3D12032%283%29.html",
        "text": (
            "Approved reference summary: RBI Master Direction on Digital Payment Security Controls, 2021. For payment "
            "workflows, assess strong authentication, fraud-risk management, secure application lifecycle, transaction "
            "reconciliation, logging, incident handling and relevant security testing. Confirm whether this direction "
            "or a more specific direction applies to the regulated entity, payment channel, and third parties."
        ),
    },
)


def _as_documents(sources: tuple[dict, ...]) -> list[dict]:
    documents = []
    for source in sources:
        document = {key: value for key, value in source.items() if key != "text"}
        document["chunks"] = [chunk.__dict__ for chunk in chunk_text(source["text"])]
        documents.append(document)
    return documents


def approved_documents(jurisdiction: str = "Cross-jurisdictional") -> list[dict]:
    """Return baseline summaries, plus India sources only when India is selected."""
    documents = _as_documents(FINANCIAL_BASELINE)
    if jurisdiction.strip().casefold() == "india":
        documents.extend(_as_documents(INDIA_RBI_SOURCES))
    return documents


def jurisdiction_sources(jurisdiction: str = "India") -> list[dict]:
    """Return the human-reviewable jurisdiction source register."""
    if jurisdiction.strip().casefold() != "india":
        return []
    return [{key: value for key, value in item.items() if key != "text"} for item in INDIA_RBI_SOURCES]
