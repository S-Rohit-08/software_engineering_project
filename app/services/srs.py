"""Build a structured, reviewable Software Requirements Specification."""
from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from app.schemas import Category, Project, Requirement


_FUNCTIONAL = {Category.BUSINESS, Category.STAKEHOLDER, Category.FUNCTIONAL}
_INTERFACES = {Category.INTEGRATION}
_DATA = {Category.DATA}
_QUALITY = set(Category) - _FUNCTIONAL - _INTERFACES - _DATA


def _text(value: object) -> str:
    if value is None:
        return "Not provided"
    if isinstance(value, (list, tuple, set)):
        return "; ".join(_text(item) for item in value) if value else "Not provided"
    result = str(value).strip()
    return result or "Not provided"


def _shade(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def _table(document: Document, headers: list[str], rows: list[list[object]]) -> None:
    if not rows:
        document.add_paragraph("Not provided; confirm with stakeholders whether this section applies.")
        return
    table = document.add_table(rows=1, cols=len(headers))
    table.autofit = True
    table.style = "Table Grid"
    header = table.rows[0]
    marker = OxmlElement("w:tblHeader")
    marker.set(qn("w:val"), "true")
    header._tr.get_or_add_trPr().append(marker)
    for index, label in enumerate(headers):
        cell = header.cells[index]
        cell.text = label
        _shade(cell, "E8EEF4")
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for run in cell.paragraphs[0].runs:
            run.bold = True
            run.font.color.rgb = RGBColor(0, 0, 0)
            run.font.size = Pt(9)
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = _text(value)
            cells[index].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for paragraph in cells[index].paragraphs:
                paragraph.paragraph_format.space_after = Pt(3)
                for run in paragraph.runs:
                    run.font.size = Pt(9)
    document.add_paragraph().paragraph_format.space_after = Pt(2)


def _label(document: Document, label: str, value: object) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(5)
    run = paragraph.add_run(f"{label}: ")
    run.bold = True
    paragraph.add_run(_text(value))


def _configure(document: Document) -> None:
    section = document.sections[0]
    section.top_margin = Inches(0.72)
    section.bottom_margin = Inches(0.72)
    section.left_margin = Inches(0.78)
    section.right_margin = Inches(0.78)
    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(6)
    for name, size in (("Title", 24), ("Subtitle", 11), ("Heading 1", 16), ("Heading 2", 12), ("Heading 3", 10)):
        style = document.styles[name]
        style.font.name = "Aptos Display" if name == "Title" else "Aptos"
        style.font.size = Pt(size)
        style.font.bold = name != "Subtitle"
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.keep_with_next = True
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.add_run("Financial Requirements Assistant · Software Requirements Specification · Draft for review").font.size = Pt(8)


def _sources(requirement: Requirement) -> list[str]:
    return [" / ".join(part for part in (
        item.document_name,
        item.chunk_id,
        f"Version {item.source_version}" if item.source_version else "",
        f"Effective {item.effective_date}" if item.effective_date else "",
        item.source_url or "",
    ) if part) for item in requirement.evidence]


def _requirement_entry(document: Document, requirement: Requirement) -> None:
    categories = ", ".join(category.value for category in requirement.categories)
    document.add_heading(f"{requirement.id} · {categories or 'Unclassified'}", level=3)
    document.add_paragraph(requirement.statement)
    _label(document, "Priority / review status", f"{requirement.priority} / {requirement.approval_status}")
    _label(document, "Acceptance criteria", requirement.acceptance_criteria)
    _label(document, "Business justification", requirement.business_justification)
    if requirement.assumptions:
        _label(document, "Assumptions", requirement.assumptions)
    if requirement.dependencies:
        _label(document, "Dependencies", requirement.dependencies)
    _label(document, "Source evidence", _sources(requirement))


def build_srs(project: Project) -> bytes:
    """Generate a DOCX SRS; unknown project details are called out, never invented."""
    if not project.artefacts:
        raise ValueError("Generate requirements before downloading the SRS document.")

    document = Document()
    _configure(document)
    title = document.add_paragraph(style="Title")
    title.add_run("Software Requirements Specification")
    document.add_paragraph(project.functionality[:180], style="Subtitle")
    document.add_paragraph(f"Document ID: SRS-{project.id}  ·  Version: 0.1 (Draft)  ·  Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    document.add_paragraph("Status: Draft for stakeholder review. Generated content and placeholders require confirmation before baselining.")

    document.add_heading("Document control", level=1)
    _table(document, ["Field", "Value"], [
        ["Project", project.functionality], ["Project ID", project.id], ["Service domain", project.sector],
        ["Jurisdiction context", project.jurisdiction], ["Prepared by", "Financial Requirements Assistant (generated draft)"],
        ["Approval / baseline", "Not approved; obtain stakeholder and authorised reviewer sign-off"],
    ])

    document.add_heading("1. Introduction", level=1)
    document.add_heading("1.1 Purpose", level=2)
    document.add_paragraph("This document specifies the project scope and recorded software requirements, including their priorities, acceptance criteria, assumptions, dependencies, and source traceability. It is a reviewable baseline draft, not an approved specification.")
    document.add_heading("1.2 Scope", level=2)
    document.add_paragraph(project.functionality or "Project scope was not provided; confirm it with stakeholders.")
    document.add_heading("1.3 Intended audience", level=2)
    document.add_paragraph("Business and product stakeholders, analysts, designers, developers, testers, operations staff, and authorised security or compliance reviewers, as applicable.")
    document.add_heading("1.4 Terms, definitions, and abbreviations", level=2)
    _table(document, ["Term", "Definition"], [["SRS", "Software Requirements Specification"], ["TBD", "To be confirmed by accountable stakeholders"]])
    document.add_heading("1.5 References", level=2)
    refs = {}
    for requirement in project.requirements:
        for source in requirement.evidence:
            refs[(source.document_name, source.chunk_id)] = [source.document_name, source.chunk_id, source.source_version or "Not recorded", source.effective_date or "Not recorded", source.source_url or "Not recorded"]
    _table(document, ["Source", "Chunk", "Version", "Effective date", "Location"], list(refs.values()))

    document.add_heading("2. Overall description", level=1)
    document.add_heading("2.1 Product perspective and boundary", level=2)
    document.add_paragraph("The supplied project description defines the available product context. Existing systems, deployment boundaries, and integration boundaries are not assumed unless explicitly stated in that description or in a requirement.")
    document.add_heading("2.2 Product functions", level=2)
    _table(document, ["Requirement", "Function"], [[requirement.id, requirement.statement] for requirement in project.requirements if set(requirement.categories) & _FUNCTIONAL])
    document.add_heading("2.3 User classes and characteristics", level=2)
    actors = sorted({actor for case in project.artefacts.get("use_cases", []) for actor in case.get("actors", []) if actor and "confirm" not in actor.casefold()})
    document.add_paragraph("Recorded roles: " + "; ".join(actors) if actors else "User classes, access roles, and user characteristics were not established; confirm them with stakeholders.")
    document.add_heading("2.4 Operating environment", level=2)
    document.add_paragraph("Not specified in the project record. Confirm supported devices, operating systems, browsers, hosting environment, and network assumptions where applicable.")
    document.add_heading("2.5 Constraints", level=2)
    constraints = [requirement.statement for requirement in project.requirements if set(requirement.categories) & {Category.REGULATORY, Category.SECURITY, Category.PRIVACY}]
    _table(document, ["Requirement", "Recorded constraint"], [[requirement.id, requirement.statement] for requirement in project.requirements if set(requirement.categories) & {Category.REGULATORY, Category.SECURITY, Category.PRIVACY}])
    if not constraints:
        document.add_paragraph("No explicit security, privacy, or regulatory constraints are recorded as requirements. Confirm which constraints apply.")

    document.add_heading("3. Specific requirements", level=1)
    groups = [
        ("3.1 Functional and business requirements", _FUNCTIONAL),
        ("3.2 External interface requirements", _INTERFACES),
        ("3.3 Data requirements", _DATA),
        ("3.4 Quality, security, privacy, and operational requirements", _QUALITY),
    ]
    grouped_ids: set[str] = set()
    for heading, categories in groups:
        document.add_heading(heading, level=2)
        matched = [item for item in project.requirements if set(item.categories) & categories and item.id not in grouped_ids]
        for requirement in matched:
            _requirement_entry(document, requirement)
            grouped_ids.add(requirement.id)
        if not matched:
            document.add_paragraph("No requirements in this section have been recorded. Confirm whether this area applies.")
    ungrouped = [item for item in project.requirements if item.id not in grouped_ids]
    if ungrouped:
        document.add_heading("3.5 Other recorded requirements", level=2)
        for requirement in ungrouped:
            _requirement_entry(document, requirement)

    document.add_heading("4. Data and interface inventories", level=1)
    document.add_heading("4.1 Data entities and handling", level=2)
    _table(document, ["Requirement", "Data requirement", "Acceptance criteria", "Sources"], [[item.id, item.statement, item.acceptance_criteria, _sources(item)] for item in project.requirements if Category.DATA in item.categories])
    document.add_heading("4.2 External interfaces", level=2)
    _table(document, ["Requirement", "Interface requirement", "Acceptance criteria", "Sources"], [[item.id, item.statement, item.acceptance_criteria, _sources(item)] for item in project.requirements if Category.INTEGRATION in item.categories])
    document.add_paragraph("Interface protocols, formats, ownership, and error handling are unspecified unless stated in the listed requirements; confirm missing details before design.")

    document.add_heading("5. Verification and acceptance", level=1)
    document.add_paragraph("Each requirement should be verified against its recorded acceptance criteria. Requirements without measurable criteria, with unresolved findings, or not approved remain open and must not be treated as a baselined acceptance commitment.")
    _table(document, ["Requirement", "Priority", "Review status", "Acceptance criteria"], [[item.id, item.priority, item.approval_status, item.acceptance_criteria] for item in project.requirements])

    document.add_heading("6. Assumptions, dependencies, and open issues", level=1)
    _table(document, ["Requirement", "Assumptions", "Dependencies"], [[item.id, item.assumptions, item.dependencies] for item in project.requirements])
    issues = project.artefacts.get("open_issues", [])
    _table(document, ["Severity", "Requirement", "Finding", "Recommended resolution"], [[item.get("severity"), item.get("requirement_id") or "Project", item.get("message"), item.get("recommendation")] for item in issues])
    if project.clarification_questions:
        document.add_heading("Stakeholder clarifications", level=2)
        for question in project.clarification_questions:
            document.add_paragraph(question, style="List Bullet")
    document.add_heading("6.1 Project details requiring confirmation", level=2)
    _table(document, ["Topic", "Status"], [[topic, "Not specified in supplied context; confirm applicability and value"] for topic in (
        "Supported user roles and access boundaries", "Operating and deployment environment", "External interface protocols and ownership",
        "Performance and capacity targets", "Availability, backup, and recovery targets", "Data retention and deletion rules",
        "Localization and accessibility needs", "Acceptance authority and release constraints",
    )])

    document.add_heading("7. Traceability", level=1)
    trace = [[item.requirement_id, item.source_document, item.source_chunk_id, item.control_ids, item.risk_ids] for item in project.traceability]
    _table(document, ["Requirement", "Source", "Source chunk", "Controls", "Risks"], trace)
    document.add_paragraph("Control mappings, where present, are review suggestions and do not establish legal or regulatory applicability.")

    document.add_heading("8. Baseline and approval", level=1)
    document.add_paragraph("This SRS remains a draft until the accountable stakeholders review the scope, resolve open issues, validate the requirements and acceptance criteria, and record approval. Approved requirements should be versioned and change-controlled.")
    _table(document, ["Reviewer role", "Name", "Decision", "Date / rationale"], [[role, "To be completed", "Pending", "To be completed"] for role in ("Business owner", "Product owner", "Technical lead", "Test lead", "Security / compliance reviewer, if applicable")])

    output = BytesIO()
    document.save(output)
    return output.getvalue()
