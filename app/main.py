from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.schemas import AgentRun, ApprovalDecision, Project
from app.services.agents import ComplianceRiskAgent, DocumentationAgent, GovernanceSdlcAgent, QualityAnalysisAgent, RequirementsAgent
from app.services.compliance import catalogue as control_catalogue
from app.services.documents import chunk_text, extract_text, mask_sensitive
from app.services.generator import generate_evidence_drafts
from app.services.knowledge import approved_documents
from app.services.llm import PROMPT_VERSION, enabled as llm_enabled, generate_requirements as generate_llm_requirements
from app.services.rag import RagConfigurationError, VectorStore, local_llm_configured, provider_configured
from app.services.srs import build_srs
from app.services.storage import ProjectStore

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / ".env")
AUTH_ROLES = {"admin", "business_analyst", "product_owner", "security_officer", "compliance_officer", "risk_manager", "project_manager", "architect", "auditor", "operations"}

def _load_auth_users() -> list[dict[str, str]]:
    raw = os.getenv("FINREQ_AUTH_USERS", "").strip()
    if not raw:
        return []
    try:
        users = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("FINREQ_AUTH_USERS must be a JSON array of user records.") from exc
    if not isinstance(users, list) or not users:
        raise RuntimeError("FINREQ_AUTH_USERS must be a non-empty JSON array.")
    validated = []
    seen_names = set()
    seen_hashes = set()
    for user in users:
        if not isinstance(user, dict):
            raise RuntimeError("Each FINREQ_AUTH_USERS entry must be an object.")
        name, role, digest = user.get("username"), user.get("role"), user.get("token_sha256")
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise RuntimeError("Each configured user needs a username of 1–100 characters.")
        if not isinstance(role, str) or role not in AUTH_ROLES:
            raise RuntimeError(f"Configured user {name!r} has an unsupported role.")
        if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest.lower()):
            raise RuntimeError(f"Configured user {name!r} needs a SHA-256 token hash.")
        digest = digest.lower()
        if name in seen_names or digest in seen_hashes:
            raise RuntimeError("Configured usernames and access tokens must be unique.")
        seen_names.add(name)
        seen_hashes.add(digest)
        validated.append({"username": name, "role": role, "token_sha256": digest})
    return validated

AUTH_USERS = _load_auth_users()
store = ProjectStore()
vector_store = VectorStore()
requirements_agent = RequirementsAgent()
quality_analysis_agent = QualityAnalysisAgent()
compliance_risk_agent = ComplianceRiskAgent()
documentation_agent = DocumentationAgent()
governance_sdlc_agent = GovernanceSdlcAgent()
MAX_UPLOAD_BYTES = 5_000_000
MAX_TOTAL_UPLOAD_BYTES = 20_000_000
MAX_UPLOAD_COUNT = 10
MAX_INDEXED_CHUNKS = 500
MAX_EXTRACTED_SOURCE_CHARS = 350_000
MAX_STAKEHOLDER_INPUT_CHARS = 20_000

def _infer_jurisdiction(context: str) -> str:
    supported = (
        ("India", r"\b(?:india|indian|rbi|reserve bank of india)\b"),
        ("United States", r"\b(?:united states|u\.?s\.?a?\.?|american)\b"),
        ("United Kingdom", r"\b(?:united kingdom|u\.?k\.?|britain|british)\b"),
        ("European Union", r"\b(?:european union|e\.?u\.?)\b"),
    )
    for jurisdiction, pattern in supported:
        if re.search(pattern, context, re.IGNORECASE):
            return jurisdiction
    return "Cross-jurisdictional"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.getenv("APP_ENV", "development").casefold() == "production":
        if not AUTH_USERS:
            raise RuntimeError("Production mode requires configured FINREQ_AUTH_USERS.")
        if not os.getenv("APP_DATA_ENCRYPTION_KEY"):
            raise RuntimeError("Production mode requires APP_DATA_ENCRYPTION_KEY for project data and source text.")
    print("\n" + "=" * 56)
    print("  Financial Requirements Assistant is running")
    print("  App:      http://127.0.0.1:8000")
    print("  API docs: http://127.0.0.1:8000/docs")
    print("  RAG:      ChromaDB + OpenAI-compatible embeddings")
    print("  Storage:  local JSON project data and ChromaDB vectors")
    print("  Stop:     press Ctrl+C")
    print("=" * 56 + "\n")
    yield
    print("Financial Requirements Assistant stopped.")


app = FastAPI(title="Financial Requirements Assistant", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def _security_headers(response):
    response.headers["Cache-Control"] = "no-store" if response.headers.get("content-type", "").startswith("application/json") else "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; connect-src 'self'; form-action 'self'; "
        "frame-ancestors 'none'; font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data:; object-src 'none'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com"
    )
    return response


@app.middleware("http")
async def authenticate_api_and_scope_projects(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/auth/status":
        return _security_headers(await call_next(request))
    if AUTH_USERS:
        supplied = request.headers.get("x-api-key", "")
        supplied_hash = hashlib.sha256(supplied.encode("utf-8")).hexdigest()
        identity = next((user for user in AUTH_USERS if hmac.compare_digest(supplied_hash, user["token_sha256"])), None)
        if identity is None:
            return _security_headers(JSONResponse({"detail": "Valid API access token required."}, status_code=401))
        identity = {"username": identity["username"], "role": identity["role"]}
    elif os.getenv("APP_ENV", "development").casefold() == "production":
        return _security_headers(JSONResponse({"detail": "Authentication is not configured."}, status_code=503))
    else:
        identity = {"username": "Local developer", "role": "admin"}
    request.state.identity = identity
    if identity["role"] == "auditor" and request.method not in {"GET", "HEAD"}:
        return _security_headers(JSONResponse({"detail": "Auditor access is read-only."}, status_code=403))
    segments = path.strip("/").split("/")
    if len(segments) >= 3 and segments[1] == "projects":
        try:
            project = store.get(segments[2])
        except KeyError:
            project = None
        if project is not None and AUTH_USERS:
            is_owner = project.owner_id == identity["username"]
            is_unowned_admin = project.owner_id is None and identity["role"] == "admin"
            if not (is_owner or is_unowned_admin or identity["role"] == "admin"):
                return _security_headers(JSONResponse({"detail": "Project not found."}, status_code=404))
    return _security_headers(await call_next(request))


def _require_role(identity: dict[str, str], required: set[str]) -> None:
    if identity["role"] == "admin" and not AUTH_USERS:
        return
    if identity["role"] not in required:
        raise HTTPException(403, "Your configured role cannot record this approval.")


def _required_requirement_approvers(requirement) -> set[str]:
    roles = {"business_analyst", "product_owner"}
    categories = {category.value for category in requirement.categories}
    if categories.intersection({"Security", "Privacy"}):
        roles.add("security_officer")
    if "Regulatory" in categories:
        roles.add("compliance_officer")
    if requirement.risk_level == "High":
        roles.add("risk_manager")
    return roles


def audit(project: Project, action: str, detail: str) -> None:
    project.audit_log.append({"at": datetime.now(timezone.utc).isoformat(), "action": action, "detail": detail})


def record_agent_run(
    project: Project, agent: str, responsibility: str, status: str, output: str, *, model_used: bool = False,
) -> None:
    if model_used:
        provider = "Local Ollama" if local_llm_configured() else "OpenAI-compatible endpoint"
        model = os.getenv("LLM_MODEL", "qwen3:1.7b" if local_llm_configured() else "gpt-4o-mini")
        prompt_version = PROMPT_VERSION
    else:
        provider, model, prompt_version = "Deterministic rules", "Financial Requirements rules v1", None
    project.agent_runs.append(AgentRun(
        agent=agent, responsibility=responsibility, status=status, output=output,
        provider=provider, model=model, prompt_version=prompt_version,
        at=datetime.now(timezone.utc),
    ))
    audit(project, "agent_completed", f"{agent}: {output}")


@app.get("/")
def home() -> FileResponse:
    return FileResponse(ROOT / "templates" / "index.html")


@app.get("/api/auth/status")
def auth_status() -> JSONResponse:
    return JSONResponse({"auth_required": bool(AUTH_USERS), "development_open_mode": not bool(AUTH_USERS)})


@app.get("/api/auth/session")
def auth_session(request: Request) -> JSONResponse:
    identity = request.state.identity
    return JSONResponse({"username": identity["username"], "role": identity["role"]})


@app.get("/api/rag/status")
def rag_status() -> JSONResponse:
    return JSONResponse({
        **vector_store.configuration(),
        "embedding_provider_configured": provider_configured(),
        "generation_mode": "LLM generation with citation validation" if llm_enabled() else "Evidence-only drafts until a local model or API is configured",
    })


@app.get("/api/knowledge-base/controls")
def control_knowledge_base(jurisdiction: str = "Cross-jurisdictional") -> JSONResponse:
    """Return control prompts and jurisdiction-scoped sources for human review."""
    return JSONResponse({
        "jurisdiction": jurisdiction,
        "sources": control_catalogue(jurisdiction),
        "notice": "Control themes are advisory. Confirm institutional policy, source currency, scope, and legal applicability with authorised reviewers.",
    })


@app.get("/api/knowledge-base/rbi", include_in_schema=False)
def rbi_knowledge_base() -> JSONResponse:
    """Compatibility route for clients that still request the India/RBI register."""
    return control_knowledge_base("India")


@app.post("/api/projects")
async def create_project(
    request: Request,
    functionality: str = Form(...),
    stakeholder_input: str = Form("{}"),
    sector: str = Form("Banking"),
    jurisdiction: str = Form("Cross-jurisdictional"),
    files: list[UploadFile] = File(default=[]),
    source_metadata: str = Form("[]"),
) -> JSONResponse:
    functionality = mask_sensitive(functionality.strip())
    if len(functionality) < 3:
        raise HTTPException(422, "Enter project context of at least three characters.")
    try:
        answers = json.loads(stakeholder_input)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "Stakeholder answers could not be processed.") from exc
    if not isinstance(answers, dict):
        raise HTTPException(422, "Stakeholder answers must be a structured set of responses.")
    answers = {str(question): str(answer).strip() for question, answer in answers.items() if str(answer).strip()}
    if sum(len(question) + len(answer) for question, answer in answers.items()) > MAX_STAKEHOLDER_INPUT_CHARS:
        raise HTTPException(413, "Project context exceeds the 20,000-character limit.")
    uploads = [upload for upload in files if upload.filename]
    try:
        metadata_rows = json.loads(source_metadata)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "Source metadata could not be processed.") from exc
    if metadata_rows == [] and uploads:
        metadata_rows = [{} for _ in uploads]
    if not isinstance(metadata_rows, list) or len(metadata_rows) != len(uploads) or any(not isinstance(row, dict) for row in metadata_rows):
        raise HTTPException(422, "Provide one source metadata record for each uploaded document.")
    if len(uploads) > MAX_UPLOAD_COUNT:
        raise HTTPException(413, f"Upload no more than {MAX_UPLOAD_COUNT} source documents at a time.")
    if not answers and not uploads:
        raise HTTPException(422, "Enter project context or upload a supporting document.")
    # Index only allowlisted reference summaries by default. They give every
    # project an auditable RBI baseline without treating them as legal advice.
    if len(sector.strip()) > 80 or len(jurisdiction.strip()) > 100:
        raise HTTPException(422, "Sector or jurisdiction exceeds the supported length.")
    sector = sector.strip() or "Financial services"
    jurisdiction = jurisdiction.strip() or "Cross-jurisdictional"
    if jurisdiction.casefold() == "cross-jurisdictional":
        jurisdiction = _infer_jurisdiction(functionality)
    documents = approved_documents(jurisdiction)
    knowledge_document_count = len(documents)
    project_source_count = 0
    total_upload_bytes = 0
    total_source_chars = 0
    if answers:
        context_chunks = []
        for question, answer in answers.items():
            masked_text = mask_sensitive(f"{question}: {answer}")
            for sentence in re.split(r"(?<=[.!?])\s+", masked_text):
                for chunk in chunk_text(sentence):
                    context_chunks.append({"id": f"chunk-{len(context_chunks) + 1:03d}", "text": chunk.text})
        context_document_name = "Project context" if set(answers) == {"Project context"} else "Stakeholder interview"
        documents.append({"id": "DOC-001", "name": context_document_name, "chunks": context_chunks})
        project_source_count += 1
    for index, upload in enumerate(uploads):
        # Read one byte beyond the limit to detect oversized uploads without
        # loading the entire file into application memory.
        content = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{upload.filename} exceeds the 5 MB per-file limit.")
        total_upload_bytes += len(content)
        if total_upload_bytes > MAX_TOTAL_UPLOAD_BYTES:
            raise HTTPException(413, "Uploaded source documents exceed the 20 MB combined project limit.")
        try:
            text = mask_sensitive(extract_text(upload.filename, content, max_chars=MAX_EXTRACTED_SOURCE_CHARS))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            # Malformed or encrypted PDF/DOCX containers should be reported as
            # invalid input rather than leaking parser details as a server error.
            raise HTTPException(422, f"{upload.filename} could not be read as a valid supported document.") from exc
        total_source_chars += len(text)
        if total_source_chars > MAX_EXTRACTED_SOURCE_CHARS:
            raise HTTPException(413, "Extracted source text exceeds the 350,000-character combined project limit.")
        if not text.strip():
            raise HTTPException(422, f"{upload.filename} contains no extractable text.")
        metadata = metadata_rows[index]
        version = str(metadata.get("version", "")).strip()
        effective_date = str(metadata.get("effective_date", "")).strip()
        source_url = str(metadata.get("source_url", "")).strip()
        if len(version) > 100:
            raise HTTPException(422, "Source version must be 100 characters or fewer.")
        if effective_date:
            try:
                date.fromisoformat(effective_date)
            except ValueError as exc:
                raise HTTPException(422, "Effective dates must use YYYY-MM-DD.") from exc
        if source_url:
            parsed_url = urlparse(source_url)
            if parsed_url.scheme != "https" or not parsed_url.netloc or parsed_url.username or parsed_url.password or len(source_url) > 2048:
                raise HTTPException(422, "Source URLs must be valid HTTPS links without embedded credentials.")
        safe_name = upload.filename.replace("\\", "/").split("/")[-1]
        safe_name = "".join(char for char in safe_name if ord(char) >= 32 and ord(char) != 127)[:200] or "Uploaded source"
        doc_id = f"DOC-{project_source_count + 1:03d}"
        chunks = [chunk.__dict__ for chunk in chunk_text(text)]
        documents.append({"id": doc_id, "name": safe_name, "version": version or None,
                          "effective_date": effective_date or None, "source_url": source_url or None,
                          "jurisdiction": jurisdiction, "chunks": chunks})
        project_source_count += 1
    if sum(len(document.get("chunks", [])) for document in documents) > MAX_INDEXED_CHUNKS:
        raise HTTPException(413, f"Project sources exceed the {MAX_INDEXED_CHUNKS}-chunk indexing limit. Use a smaller or more focused source set.")
    project = Project(id=uuid4().hex[:12], owner_id=request.state.identity["username"], functionality=functionality, sector=sector, jurisdiction=jurisdiction, created_at=datetime.now(timezone.utc), documents=documents)
    try:
        indexed_chunks = vector_store.index(project.id, documents)
    except RagConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    audit(project, "sources_recorded", f"Indexed {knowledge_document_count} financial control reference summary source(s) for {jurisdiction}, plus {len(answers)} masked project-context entry(ies) and {len(uploads)} uploaded document(s).")
    audit(project, "rag_indexed", f"Indexed {indexed_chunks} source chunk(s) in ChromaDB.")
    try:
        store.save(project)
    except Exception as exc:
        # Do not leave an unreachable Chroma collection if project metadata
        # could not be persisted after successful indexing.
        try:
            vector_store.delete_project(project.id)
        except RagConfigurationError:
            pass
        raise HTTPException(503, "Project metadata could not be saved; cleanup of indexed source data was attempted.") from exc
    return JSONResponse({
        "project_id": project.id,
        "documents": [{"id": doc["id"], "name": doc["name"], "chunks": len(doc["chunks"]), "source_type": "Approved reference summary" if doc["id"].startswith("KB-") else "Project source", "version": doc.get("version"), "source_url": doc.get("source_url")} for doc in documents],
        "rag": {**vector_store.configuration(), "indexed_chunks": indexed_chunks},
    })


@app.get("/api/projects/{project_id}/retrieval")
def retrieve_evidence(project_id: str, query: str | None = None) -> JSONResponse:
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    search_query = (query or project.functionality).strip()
    if len(search_query) < 3:
        raise HTTPException(422, "Enter a retrieval query of at least three characters.")
    try:
        evidence = vector_store.retrieve(project.id, search_query)
    except RagConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    return JSONResponse({"query": search_query, "matches": evidence, "count": len(evidence)})


@app.post("/api/projects/{project_id}/requirements")
def generate_requirements(project_id: str) -> JSONResponse:
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    try:
        retrieved_evidence = vector_store.retrieve(project.id, project.functionality)
    except RagConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not retrieved_evidence:
        raise HTTPException(422, "No retrievable evidence was found in the uploaded documents.")
    # Similarity search alone can omit project context when the query is
    # broad, so always include its chunks directly.
    context_evidence = []
    for document in project.documents:
        if document.get("name") not in {"Project context", "Stakeholder interview"}:
            continue
        for chunk in document.get("chunks", []):
            context_evidence.append({
                "document_id": document["id"], "document_name": document["name"],
                "id": chunk["id"], "text": chunk["text"], "relevance": 1.0,
                "source_url": document.get("source_url"), "source_version": document.get("version"),
                "effective_date": document.get("effective_date"),
            })
    evidence_by_id = {f"{item['document_id']}:{item['id']}": item for item in retrieved_evidence}
    evidence_by_id.update({f"{item['document_id']}:{item['id']}": item for item in context_evidence})
    evidence = list(evidence_by_id.values())
    # Built-in controls can inform later human review, but requirement drafts
    # must always describe the user's project rather than generic KB content.
    project_evidence = [item for item in evidence if not item["document_id"].startswith("KB-")]
    project_context = f"Sector: {project.sector}\nJurisdiction: {project.jurisdiction}"
    prior_revisions = {item.id: item.revision for item in project.requirements}
    generation_mode = "evidence-only"
    generation_warning = None
    if llm_enabled():
        try:
            generated_requirements = generate_llm_requirements(project.functionality, evidence, project_context)
            # Preserve source-backed behavior the model omitted. Project
            # context is indexed as separate chunks, so uncovered details
            # can be returned as conservative drafts for quality/conflict review.
            model_covered_sources = {
                (source.document_id, source.chunk_id)
                for requirement in generated_requirements for source in requirement.evidence
            }
            for candidate in generate_evidence_drafts(project.functionality, project_evidence):
                if not candidate.evidence:
                    continue
                source = candidate.evidence[0]
                if (source.document_id, source.chunk_id) in model_covered_sources:
                    continue
                candidate.id = f"REQ-{len(generated_requirements) + 1:03d}"
                generated_requirements.append(candidate)
                model_covered_sources.add((source.document_id, source.chunk_id))
            generation_mode = "LLM-assisted"
        except (RuntimeError, ValueError) as exc:
            generated_requirements = generate_evidence_drafts(project.functionality, project_evidence)
            audit(project, "llm_fallback", str(exc))
            generation_warning = "LLM provider failed; drafts use project evidence only. Check provider availability before relying on these results."
    else:
        generated_requirements = generate_evidence_drafts(project.functionality, project_evidence)
    for requirement in generated_requirements:
        requirement.revision = prior_revisions.get(requirement.id, 0) + 1
    project.requirement_history.extend(project.requirements)
    if project.sdlc is not None:
        project.sdlc_history.append(project.sdlc)
    project.requirements = requirements_agent.run(project, evidence, generated_requirements)
    project.sdlc = None
    record_agent_run(
        project, requirements_agent.name, requirements_agent.responsibility, "Waiting for human review",
        f"Generated {len(project.requirements)} {generation_mode} RAG-grounded draft requirement(s) and found {len(project.quality_issues)} quality issue(s)."
        + (f" WARNING: {generation_warning}" if generation_warning else ""),
        model_used=generation_mode == "LLM-assisted",
    )
    quality_llm_used = quality_analysis_agent.run(project)
    record_agent_run(
        project, quality_analysis_agent.name, quality_analysis_agent.responsibility, "Waiting for human review",
        f"{'LLM-assisted' if quality_llm_used else 'Rule-based fallback'} review recorded {len(project.quality_issues)} quality finding(s).",
        model_used=quality_llm_used,
    )
    risk_llm_used = compliance_risk_agent.run(project)
    record_agent_run(
        project, compliance_risk_agent.name, compliance_risk_agent.responsibility, "Waiting for human review",
        f"{ 'LLM-assisted' if risk_llm_used else 'Rule-based fallback'}: mapped {sum(len(item.compliance_mappings) for item in project.requirements)} financial control suggestion(s) and raised {len(project.risks)} reviewable risk entr{'y' if len(project.risks) == 1 else 'ies'}.",
        model_used=risk_llm_used,
    )
    documentation_agent.run(project)
    record_agent_run(
        project, documentation_agent.name, documentation_agent.responsibility, "Waiting for human review",
        "Generated exportable SRS, user-story, use-case, risk, compliance, traceability, and open-issue artefacts.",
        model_used=False,
    )
    store.save(project)
    return JSONResponse(project.model_dump(mode="json"))


@app.post("/api/projects/{project_id}/requirements/{requirement_id}/approval")
def update_approval(project_id: str, requirement_id: str, request: Request, status: str = Form(...)) -> JSONResponse:
    if status not in {"Approved", "Rejected", "Needs review", "Draft"}:
        raise HTTPException(422, "Invalid approval status.")
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    requirement = next((item for item in project.requirements if item.id == requirement_id), None)
    if not requirement:
        raise HTTPException(404, "Requirement not found.")
    identity = request.state.identity
    required_roles = _required_requirement_approvers(requirement)
    if status == "Draft":
        _require_role(identity, {"business_analyst"})
    else:
        _require_role(identity, required_roles)
    if status == "Approved" and requirement.approval_status == "Rejected":
        raise HTTPException(409, "Return the rejected requirement to review before approving it again.")
    if status != "Draft":
        project.approvals.append(ApprovalDecision(
            id=f"APR-{uuid4().hex[:8].upper()}", subject_type="Requirement", subject_id=requirement_id, subject_revision=requirement.revision,
            decision=status, reviewer=identity["username"], reviewer_role=identity["role"],
            rationale="Requirement review decision recorded by authenticated reviewer.", at=datetime.now(timezone.utc),
        ))
    if status == "Approved":
        approved_roles = {decision.reviewer_role for decision in project.approvals
                          if decision.subject_type == "Requirement" and decision.subject_id == requirement_id
                          and decision.subject_revision == requirement.revision and decision.decision == "Approved"}
        if identity["role"] == "admin" and not AUTH_USERS:
            approved_roles.update(required_roles)
        requirement.approval_status = "Approved" if required_roles.issubset(approved_roles) else "Needs review"
    else:
        requirement.approval_status = status
    documentation_agent.run(project)
    audit(project, "requirement_approval_updated", f"{requirement_id} marked {requirement.approval_status} by {identity['username']} ({identity['role']}).")
    store.save(project)
    approved_roles = {decision.reviewer_role for decision in project.approvals
                      if decision.subject_type == "Requirement" and decision.subject_id == requirement_id
                      and decision.subject_revision == requirement.revision and decision.decision == "Approved"}
    if identity["role"] == "admin" and not AUTH_USERS and requirement.approval_status == "Approved":
        approved_roles.update(required_roles)
    return JSONResponse({"requirement": requirement.model_dump(mode="json"),
                         "required_roles": sorted(required_roles),
                         "approved_roles": sorted(approved_roles),
                         "pending_roles": sorted(required_roles - approved_roles)})


@app.post("/api/projects/{project_id}/sdlc")
def sdlc_analysis(project_id: str) -> JSONResponse:
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    if not project.requirements:
        raise HTTPException(422, "Generate requirements before SDLC analysis.")
    previous_sdlc_revision = max(project.sdlc_revision, project.sdlc.revision if project.sdlc else 0)
    if project.sdlc is not None:
        project.sdlc_history.append(project.sdlc)
    project.sdlc = governance_sdlc_agent.run(project)
    project.sdlc.revision = previous_sdlc_revision + 1
    project.sdlc_revision = project.sdlc.revision
    record_agent_run(
        project, governance_sdlc_agent.name, governance_sdlc_agent.responsibility, "Waiting for human review",
        f"Factor extraction: {'LLM with source-quote validation' if governance_sdlc_agent.factor_extraction_llm_assisted else 'evidence-matched rule fallback'}{f' ({governance_sdlc_agent.factor_extraction_fallback_reason})' if governance_sdlc_agent.factor_extraction_fallback_reason else ''}; ranking: equal-weight model-fit rubric; explanation: {'LLM-assisted' if governance_sdlc_agent.llm_assisted else 'rule-based'}; selected {project.sdlc.recommended_sdlc}; human approval remains required.",
        model_used=governance_sdlc_agent.factor_extraction_llm_assisted or governance_sdlc_agent.llm_assisted,
    )
    store.save(project)
    return JSONResponse(project.sdlc.model_dump(mode="json"))


@app.post("/api/projects/{project_id}/sdlc/approval")
def update_sdlc_approval(project_id: str, request: Request, status: str = Form(...), rationale: str = Form("")) -> JSONResponse:
    """Record the mandatory human decision on an advisory SDLC recommendation."""
    if status not in {"Approved", "Rejected", "Needs review"}:
        raise HTTPException(422, "Invalid SDLC approval status.")
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    if not project.sdlc:
        raise HTTPException(422, "Run SDLC analysis before recording its approval.")
    identity = request.state.identity
    required_roles = {"project_manager", "architect", "security_officer", "compliance_officer"}
    _require_role(identity, required_roles)
    if status == "Approved" and project.sdlc.approval_status == "Rejected":
        raise HTTPException(409, "Return the rejected SDLC decision to review before approving it again.")
    decision = ApprovalDecision(
        id=f"APR-{uuid4().hex[:8].upper()}", subject_type="SDLC", subject_id=project.sdlc.recommended_sdlc, subject_revision=project.sdlc.revision,
        decision=status, reviewer=identity["username"], reviewer_role=identity["role"],
        rationale=rationale.strip() or "SDLC decision recorded by authenticated reviewer.", at=datetime.now(timezone.utc),
    )
    project.approvals.append(decision)
    if status == "Approved":
        approved_roles = {item.reviewer_role for item in project.approvals if item.subject_type == "SDLC"
                          and item.subject_id == project.sdlc.recommended_sdlc and item.subject_revision == project.sdlc.revision and item.decision == "Approved"}
        if identity["role"] == "admin" and not AUTH_USERS:
            approved_roles.update(required_roles)
        project.sdlc.approval_status = "Approved" if required_roles.issubset(approved_roles) else "Needs review"
    else:
        project.sdlc.approval_status = status
    documentation_agent.run(project)
    audit(project, "sdlc_approval_updated", f"{project.sdlc.recommended_sdlc} marked {project.sdlc.approval_status} by {identity['username']} ({identity['role']}).")
    store.save(project)
    approved_roles = {item.reviewer_role for item in project.approvals if item.subject_type == "SDLC"
                      and item.subject_id == project.sdlc.recommended_sdlc and item.subject_revision == project.sdlc.revision and item.decision == "Approved"}
    if identity["role"] == "admin" and not AUTH_USERS and project.sdlc.approval_status == "Approved":
        approved_roles.update(required_roles)
    return JSONResponse({"decision": decision.model_dump(mode="json"),
                         "approval_status": project.sdlc.approval_status,
                         "approved_roles": sorted(approved_roles),
                         "pending_roles": sorted(required_roles - approved_roles)})


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> JSONResponse:
    try:
        return JSONResponse(store.get(project_id).model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc


@app.get("/api/projects/{project_id}/artefacts")
def get_artefacts(project_id: str) -> JSONResponse:
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    if not project.artefacts:
        raise HTTPException(422, "Generate requirements before requesting derived artefacts.")
    return JSONResponse(
        project.artefacts,
        headers={"Content-Disposition": f'attachment; filename="finreq-artefacts-{project_id}.json"'},
    )


@app.get("/api/projects/{project_id}/srs.docx")
def get_project_srs(project_id: str) -> Response:
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    if not project.artefacts:
        raise HTTPException(422, "Generate requirements before downloading the SRS document.")
    try:
        content = build_srs(project)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="finreq-srs-{project_id}.docx"'},
    )


@app.get("/api/projects/{project_id}/evaluation")
def get_evaluation(project_id: str) -> JSONResponse:
    """Return transparent, prototype-level effectiveness metrics for demonstration."""
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    if not project.evaluation:
        raise HTTPException(422, "Generate requirements before requesting evaluation metrics.")
    return JSONResponse(project.evaluation.model_dump(mode="json"))


@app.get("/api/projects/{project_id}/export")
def export_project(project_id: str) -> JSONResponse:
    try:
        return JSONResponse(store.export(store.get(project_id)), headers={"Content-Disposition": f'attachment; filename="finreq-{project_id}.json"'})
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: str) -> Response:
    """Permanently remove a project and its associated source-vector collection."""
    try:
        project = store.get(project_id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    try:
        vector_store.delete_project(project.id)
    except RagConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    try:
        store.delete(project.id)
    except KeyError as exc:
        raise HTTPException(404, "Project not found.") from exc
    except OSError as exc:
        # A retry is safe: delete_project treats an already-removed collection
        # as success, allowing the still-present project file to be removed.
        raise HTTPException(503, "Vector data was removed, but the project file could not be deleted. Retry the deletion.") from exc
    return Response(status_code=204)
