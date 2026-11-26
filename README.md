# Financial Requirements Assistant

Financial Requirements Assistant is a financial-sector requirements engineering application built around a retrieval-grounded generation workflow. It turns a single project-context prompt and optional supporting documents into traceable draft requirements, reviewable engineering-control suggestions, project documents, and a development lifecycle recommendation for human review. The project includes cross-jurisdictional control themes and a small India/RBI source pack; it does not claim complete regulatory coverage.

## Agent workflow

1. **Requirements Agent** — retrieves approved evidence, creates and classifies draft requirements, attaches citations, and runs deterministic quality checks.
2. **Quality Analysis Agent** — adds LLM-assisted checks for ambiguity, completeness, conflicts, and testability when an LLM provider is available; deterministic checks remain available without one.
3. **Compliance & Risk Agent** — maps requirements to cross-jurisdictional financial engineering-control themes and, when India is identified in the project context, a small RBI source catalogue; it builds a risk register and source-to-requirement-to-control traceability records.
4. **Documentation Agent** — derives an exportable SRS, user stories, use cases, risk register, compliance-control matrix, traceability matrix, assumptions/dependencies, and open issues.
5. **Governance & SDLC Agent** — consumes the requirement set, uses its security, privacy, regulatory, audit, integration, and risk signals to rank SDLC options and generate workflow approval gates.

The hand-off is explicit: requirement generation is followed by quality analysis, compliance and risk analysis, and documentation; SDLC analysis is a separate step available after requirements have been generated. These are five specialised software components, not five autonomous LLMs: only selected checks use an LLM when configured, while other work uses application code and rules. Outputs are advisory, are recorded in the project audit trail, and remain pending human review. Control mappings are review prompts, not legal determinations.

## Highlights

- Single project-context prompt for the goal, users, workflow, rules, exceptions, controls, scale, and delivery constraints. Quality checks can create clarification questions for stakeholder follow-up; generation does not require answers to an interview.
- Upload and process optional `.txt`, `.md`, `.csv`, `.pdf`, and `.docx` source documents. Prototype limits are 10 files, 5 MB per file, 20 MB total, 350,000 extracted source characters, 500 indexed chunks, and 20,000 project-context characters per project.
- Mask common account/card, tax-ID, national-ID-like, email, phone, and IBAN patterns before indexing or LLM processing; model calls use separate system guardrails that treat retrieved and uploaded content as untrusted data.
- Store embeddings in a persistent, per-project ChromaDB collection.
- Automatically index versioned cross-jurisdictional financial control summaries; add the small RBI reference-summary pack when India is stated in the project context. Project uploads remain separate sources.
- Inspect retrieved evidence before generating requirements.
- Generate requirements with citations to the retrieved source chunks.
- Quality analysis flags incomplete or ambiguous drafts for human review.
- Produce a transparent SDLC recommendation. When configured, the LLM extracts eleven decision factors only with exact source quotes; unsupported or missing factors are excluded from ranking. A deterministic, equal-weight fit comparison ranks nine documented model profiles. Scores are relative fit points out of 100, not probabilities or measured accuracy. Profiles and factor scales are an explicit baseline pending independent expert elicitation and benchmark labels; close rankings are flagged for human judgment. The run record includes the factor-extraction fallback reason when LLM evidence is rejected or the provider request fails. Record multi-role approvals and export the complete project audit trail as JSON.
- Record agent provider/model labels and prompt-set version in each run audit entry; increment the prompt version when changing prompt files. Calculate project-level coverage proxies and use the annotation-driven benchmark in [evaluation/README.md](evaluation/README.md) to compare extraction, classification, citation correctness, ambiguity/conflict detection, processing time, expert SDLC agreement, and stakeholder satisfaction. The bundled financial cases are synthetic seed annotations requiring domain-expert validation; no research performance claims are included.
- Use a reviewable financial control register, with India/RBI source suggestions available when India is stated in the project context.
- Export SRS, user stories, structured use-case templates, stakeholder-described workflow steps, category-filtered data/interface requirements, risk, compliance-control, traceability, and open-issue artefacts through project JSON or `/api/projects/{project_id}/artefacts`. Missing actors, triggers, preconditions, or exception paths are marked for stakeholder confirmation rather than invented.
- Download a structured Software Requirements Specification (SRS) in Word format, with explicit draft status, traceable requirements, interface/data/quality sections, acceptance criteria, assumptions, open issues, and approval fields. Unknown details are marked for stakeholder confirmation.

## RAG Flow

```text
Single project-context prompt + optional uploaded documents
     + financial control summaries and optional jurisdiction sources
              |
       Mask sensitive patterns
              |
          Chunk sources
              |
     Create embeddings and index
              |
     ChromaDB semantic retrieval
              |
  LLM or evidence-only requirement drafts
              |
 Quality review + SDLC recommendation + export
```

Every requirement is linked to retrieved evidence. Requirements are drafts, begin in `Needs review`, and require human approval.

## Quick Start

Requires Python 3.10 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open http://127.0.0.1:8000.

To use a different port, replace `8000` in the start command, for example `--port 8080`, then open `http://127.0.0.1:8080`.

## Access control and approvals

Local development runs in open mode when `FINREQ_AUTH_USERS` is unset. Do not expose that mode to a network. Set `APP_ENV=production` to make startup fail unless users are configured. Production deployment must also terminate HTTPS at a trusted reverse proxy.

Configure `FINREQ_AUTH_USERS` in `.env` as a JSON array. Store only SHA-256 hashes of high-entropy tokens, never the tokens themselves. Production also requires a Fernet encryption key for project JSON and source text stored by ChromaDB:

```text
APP_ENV=production
APP_DATA_ENCRYPTION_KEY=generated-fernet-key
FINREQ_AUTH_USERS=[{"username":"analyst1","role":"business_analyst","token_sha256":"64-lowercase-hex-characters"}]
```

Create a token and its hash in PowerShell, then put the hash in the configuration and give the token to that reviewer through a secure channel:

```powershell
$token = python -c "import secrets; print(secrets.token_urlsafe(32))"
$hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($token))).ToLower()
$token
$hash
$encryptionKey = python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$encryptionKey
```

Keep the encryption key in a managed secret store and back it up securely. Losing the key makes encrypted project data unreadable. ChromaDB document text and string metadata are encrypted at the application layer; embeddings and database indexes are not. Use encrypted volumes for the entire data directory, and reindex existing collections after enabling encryption.

Supported roles are `admin`, `business_analyst`, `product_owner`, `security_officer`, `compliance_officer`, `risk_manager`, `project_manager`, `architect`, `auditor`, and `operations`. The browser keeps the token in session storage and sends it in the `X-API-Key` header. Projects are visible to their creator and administrators; auditors have read-only access. Requirement approvals collect business analyst and product owner decisions, with security, compliance, and risk roles added when the requirement calls for them. SDLC approval collects project manager, architect, security, and compliance decisions. An administrator can access every project but cannot substitute for the separate reviewer roles when authentication is configured.

This is a configurable prototype access layer, not a replacement for enterprise identity management, MFA, token rotation and revocation workflows, rate limiting, or managed secrets. Do not use it for real financial data until those controls and deployment security have been independently reviewed.

## LLM Configuration

The project works without an API key. In this local mode, it uses deterministic local embeddings for ChromaDB retrieval and creates evidence-only requirement drafts. Model guardrails reduce prompt-injection risk but do not guarantee detection of every malicious or misleading source; human review remains mandatory.

To enable LLM-generated requirements, create a `.env` file in the project root. Chat uses `LLM_BASE_URL` and `LLM_API_KEY`. Embeddings can use a separate `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, and `EMBEDDING_API_KEY`; never send one provider's key to another provider. Set `EMBEDDING_PROVIDER=local` for local hashed vectors, or `remote` for the configured embedding endpoint. Confirm provider, data residency, retention, and institutional approval before sending sensitive work to a hosted provider; use local Ollama for local model and embedding processing.

```text
LLM_API_KEY=your_new_api_key
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
EMBEDDING_PROVIDER=remote
EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
EMBEDDING_API_KEY=your_gemini_api_key
EMBEDDING_MODEL=gemini-embedding-2

APP_DATA_DIR=data
VECTOR_DB_PATH=data/chroma
```

`OPENAI_API_KEY` is also supported as an alternative to `LLM_API_KEY`. Restart the server after changing `.env`.

Keep API keys only in `.env`, which is ignored by Git. Never add a key to source code, JSON exports, screenshots, or documentation. If a key is exposed, revoke it and create a replacement immediately.

## Using the App

1. Describe the project in the single context prompt and optionally attach policy or requirement documents.
2. Create the project. The app masks, chunks, and indexes the sources.
3. Review the retrieved evidence or use the evidence search field to query the vector index.
4. Generate evidence-grounded requirements and review their citations, confidence, risk, and acceptance criteria.
5. Record requirement approval decisions, run the SDLC analysis, and export the project JSON when ready.

Try the included [digital onboarding policy](sample_data/digital_onboarding_policy.txt) with the functionality `Digital customer onboarding and KYC`.

## API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/rag/status` | Safe RAG configuration and provider status; never returns secrets. |
| `POST` | `/api/projects` | Create a project and index its source chunks. |
| `DELETE` | `/api/projects/{project_id}` | Permanently delete an owned project and its indexed source collection. |
| `GET` | `/api/projects/{project_id}/retrieval?query=...` | Retrieve the highest-ranked ChromaDB evidence chunks. |
| `POST` | `/api/projects/{project_id}/requirements` | Generate evidence-grounded draft requirements. |
| `POST` | `/api/projects/{project_id}/sdlc` | Generate the SDLC recommendation. |
| `POST` | `/api/projects/{project_id}/sdlc/approval` | Record the human approval, rejection, or return-for-review decision. |
| `GET` | `/api/knowledge-base/controls?jurisdiction=India` | Inspect general control prompts and supported jurisdiction sources. |
| `GET` | `/api/projects/{project_id}/artefacts` | Retrieve derived SRS, traceability, risk, and compliance artefacts. |
| `GET` | `/api/projects/{project_id}/evaluation` | Retrieve transparent prototype evaluation metrics. |
| `GET` | `/api/projects/{project_id}/export` | Download the project audit trail as JSON. |

Interactive API documentation is available at http://127.0.0.1:8000/docs while the server is running.

## Project Structure

```text
app/
  main.py                 FastAPI routes and application lifecycle
  services/documents.py   Extraction, masking, and chunking
  services/rag.py         Embeddings, ChromaDB indexing, and retrieval
  services/llm.py         OpenAI-compatible structured generation
  services/quality.py     Requirement quality checks
  services/sdlc.py        SDLC scoring and workflow recommendation
  services/storage.py     Local project JSON storage
  prompts/                Requirement-generation prompt templates
sample_data/              Example supporting document
tests/                    Automated checks
data/                     Local JSON projects and ChromaDB data
```

## Tests

Run the automated test suite from the project root:

```bash
.venv/bin/python -m pytest -q
```

## Troubleshooting

| Problem | Resolution |
| --- | --- |
| `Address already in use` | A server is already using the chosen port. Stop it with `Ctrl+C`, or start this app on another port. |
| `embedding_provider_configured: false` | Add a valid replacement key to `.env`, then restart the server. Local fallback mode still works without it. |
| The configured embedding provider rejects a request | The app automatically indexes with local embeddings so project creation remains available. Verify `LLM_BASE_URL`, `EMBEDDING_MODEL`, and the provider key before relying on remote embeddings. |
| `500` while creating a project | Stop the server, ensure the `data/` directory is writable, then restart. A fresh ChromaDB collection is created for each project. |
| Browser appears frozen | In DevTools, select Resume script execution if the page is paused in the debugger, then refresh. |

## Limitations

This is a local prototype, not a compliance or legal decision system. Cross-jurisdictional entries are engineering themes, not regulations. The RBI catalogue is deliberately small and its applicability must be confirmed by authorised compliance/legal reviewers. Its KYC item is an entity-specific applicability check based on RBI's November 2025 update, not a universal control mapping. Other jurisdictions require institution-approved, versioned reference sources. Before production use, replace the prototype access layer with enterprise identity and MFA, add token rotation and revocation, managed encrypted durable storage, formal retention scheduling and deletion verification, monitoring, and an independent security review. The prototype exposes owner-scoped permanent project deletion, including the associated vector collection, but does not implement automated retention schedules or backups. The application key encrypts saved project JSON and source text/metadata; embeddings remain sensitive derived data and require encrypted disk protection. Saved project records are local runtime data and are excluded from version control.
