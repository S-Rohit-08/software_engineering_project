import json

from app.schemas import Category, QualityIssue, Requirement
from app.services.documents import chunk_text, mask_sensitive, retrieve
from app.services.generator import classify, generate_evidence_drafts
from app.services.quality import analyse, clarification_questions
from io import BytesIO
from urllib.error import HTTPError

from app.services import rag
from app.services import llm
from app.services.rag import RagConfigurationError, VectorStore, _api_key, _embed, provider_configured
from app.services.sdlc import recommend
from app.services.agents import ComplianceRiskAgent, DocumentationAgent, GovernanceSdlcAgent, RequirementsAgent
from app.schemas import Project
from datetime import datetime
from app.services.knowledge import approved_documents
from app.services.compliance import analyse as analyse_compliance, catalogue


def test_llm_generation_rejects_reference_only_and_duplicate_requirements(monkeypatch):
    chunks = [
        {"document_id": "DOC-001", "document_name": "Stakeholder interview", "id": "chunk-001",
         "text": "After an international payment is submitted, show whether it was accepted, rejected, or pending.", "relevance": 1.0},
        {"document_id": "KB-RBI-KYC", "document_name": "RBI KYC summary", "id": "chunk-001",
         "text": "Assess customer due diligence and identity verification for applicable regulated entities.", "relevance": 0.8},
    ]
    base = {
        "categories": ["Functional"], "business_justification": "Supports the requested workflow.",
        "priority": "Must", "dependencies": [], "assumptions": [],
        "acceptance_criteria": ["Immediately show the status after submission.", "Given a submitted payment, show its recorded status."],
        "risk_level": "Low", "confidence": 0.8, "reasoning": "Supported by the stakeholder answer.",
    }
    response = {"requirements": [
        {**base, "statement": "Provide real-time accepted, rejected, or pending payment status after submission.", "applicable_policy": "RBI KYC", "evidence_chunk_ids": ["DOC-001:chunk-001"]},
        {**base, "statement": "Provide customers the accepted, rejected, or pending payment status after submission.", "evidence_chunk_ids": ["DOC-001:chunk-001"]},
        {**base, "statement": "Verify customer identity for KYC.", "evidence_chunk_ids": ["KB-RBI-KYC:chunk-001"]},
    ]}
    monkeypatch.setattr(llm, "_post_chat", lambda *args, **kwargs: response)

    result = llm.generate_requirements("International payments", chunks)

    assert len(result) == 1
    assert result[0].evidence[0].document_id == "DOC-001"
    assert "real-time" not in result[0].statement.casefold()
    assert all("immediately" not in criterion.casefold() for criterion in result[0].acceptance_criteria)
    assert result[0].priority == "Should"
    assert result[0].applicable_policy is None


def test_llm_categories_are_augmented_with_source_derived_dimensions(monkeypatch):
    chunks = [{
        "document_id": "DOC-001", "document_name": "Payment policy", "id": "chunk-001",
        "text": "The system shall preserve the transaction reference and record approval evidence.", "relevance": 1.0,
    }]
    monkeypatch.setattr(llm, "_post_chat", lambda *args, **kwargs: {"requirements": [{
        "statement": "The system shall preserve the transaction reference and record approval evidence.",
        "categories": ["Functional"], "evidence_chunk_ids": ["DOC-001:chunk-001"],
        "business_justification": "Maintain traceable payment processing.", "priority": "Should",
        "dependencies": [], "assumptions": [], "acceptance_criteria": ["A reviewer can retrieve the recorded approval evidence."],
        "risk_level": "Medium", "confidence": 0.8, "reasoning": "Supported by the payment policy.",
    }]})

    result = llm.generate_requirements("Payment processing", chunks)

    assert len(result) == 1
    assert {Category.FUNCTIONAL, Category.DATA, Category.AUDIT} <= set(result[0].categories)


def test_control_suggestions_are_not_marked_as_applicable_policy():
    requirement = Requirement(
        id="REQ-001", statement="The system shall verify customer identity for payment.",
        categories=[Category.FUNCTIONAL], business_justification="Support the workflow.",
        confidence=0.8, reasoning="Test fixture.",
    )

    analyse_compliance([requirement], "India")

    assert requirement.applicable_policy is None


def test_ambiguity_queue_uses_specific_review_recommendation():
    issue = QualityIssue(
        id="QI-001", requirement_id="REQ-001", check="Ambiguity", severity="Low",
        message="The notification format is unspecified.",
        recommendation="Clarify which status-notification format is required.",
    )

    assert clarification_questions([issue]) == ["REQ-001: Clarify which status-notification format is required."]


def test_vague_acceptance_criteria_raise_testability_clarification():
    requirement = Requirement(
        id="REQ-001", statement="The system shall show payment status after submission.",
        categories=[Category.FUNCTIONAL], business_justification="Support the workflow.",
        acceptance_criteria=["The status must be clear and consistent."],
        confidence=0.8, reasoning="Test fixture.",
    )

    issues = analyse([requirement])

    assert any(issue.check == "Lack of testability" for issue in issues)
    assert any("pass/fail acceptance test" in question for question in clarification_questions(issues))


def test_pipeline_creates_grounded_requirements_and_recommendation():
    text = "The system shall encrypt personal data. The system must record audit events for every decision."
    chunks = [chunk.__dict__ for chunk in chunk_text(mask_sensitive(text))]
    documents = [{"id": "DOC-001", "name": "policy.txt", "chunks": chunks}]
    evidence = retrieve("personal data and audit", documents)

    requirements = generate_evidence_drafts("customer onboarding", evidence)

    assert requirements
    assert all(requirement.evidence for requirement in requirements)
    assert Category.SECURITY in requirements[0].categories or Category.PRIVACY in requirements[0].categories
    assert isinstance(analyse(requirements), list)
    recommendation = recommend(requirements)
    assert recommendation.options[0].score >= recommendation.options[-1].score
    assert {option.name for option in recommendation.options} == {"Waterfall", "V-Shape", "Prototyping", "RAD", "Spiral", "Incremental", "Agile", "DevSecOps", "Agile–V-Model hybrid"}
    assert {factor.name for factor in recommendation.factors} == {"Requirement stability", "Requirement clarity", "Consequence of failure", "Risk and uncertainty", "Technical complexity", "Need for prototyping", "Schedule pressure", "Stakeholder feedback availability", "Verification and validation rigor", "Delivery cadence", "Scope modularity"}


def test_permission_requirements_keep_functional_and_transaction_risk_labels():
    sentence = "A customer may cancel a pending investment order before execution and the decision must be recorded."
    categories = classify(sentence)

    assert Category.FUNCTIONAL in categories
    assert Category.AUDIT in categories

    requirement = Requirement(
        id="REQ-001",
        statement="The payment service shall reject duplicate transactions and reconcile settlements.",
        categories=classify("The payment service shall reject duplicate transactions and reconcile settlements."),
        business_justification="Protect transaction integrity.", confidence=0.8,
        reasoning="Test fixture.",
    )
    risks, _ = analyse_compliance([requirement])

    assert any(risk.category == "Operational" and "Transaction-integrity" in risk.title for risk in risks)


def test_security_applicability_clarification_is_project_level_and_unique():
    requirements = [Requirement(
        id=f"REQ-{index:03d}",
        statement=f"The system shall process payment request number {index} for an eligible customer account.",
        categories=[Category.FUNCTIONAL], business_justification="Support payment processing.",
        confidence=0.8, reasoning="Test fixture.",
    ) for index in range(1, 6)]

    issues = analyse(requirements)
    security_issues = [issue for issue in issues if issue.check == "Missing security or compliance requirements"]
    security_questions = [question for question in clarification_questions(issues) if "security, privacy, and regulatory controls" in question]

    assert len(security_issues) == 1
    assert security_issues[0].requirement_id is None
    assert security_questions == ["Project: Which security, privacy, and regulatory controls apply to this project, and what approved sources support them?"]


def test_two_agents_have_a_sequential_hand_off():
    chunks = [chunk.__dict__ for chunk in chunk_text("The system shall encrypt personal data and record every decision.")]
    evidence = retrieve("encrypt and audit", [{"id": "DOC-001", "name": "policy.txt", "chunks": chunks}])
    project = Project(id="two-agent", functionality="Customer onboarding", created_at=datetime.now())

    requirements = RequirementsAgent().run(project, evidence)
    recommendation = GovernanceSdlcAgent().run(project)

    assert requirements == project.requirements
    assert project.quality_issues is not None
    assert recommendation == project.sdlc


def test_rbi_compliance_risks_traceability_and_artefacts_are_reviewable():
    chunks = [chunk.__dict__ for chunk in chunk_text("The system shall verify customer identity for KYC and retain an audit record for every decision.")]
    evidence = retrieve("KYC identity audit", [{"id": "DOC-001", "name": "policy.txt", "chunks": chunks}])
    project = Project(id="rbi", functionality="Digital onboarding", jurisdiction="India", created_at=datetime.now())

    RequirementsAgent().run(project, evidence)
    ComplianceRiskAgent().run(project)
    DocumentationAgent().run(project)

    assert any(mapping.control_id == "RBI-KYC-CDD" for requirement in project.requirements for mapping in requirement.compliance_mappings)
    assert project.risks
    assert project.traceability
    assert {"srs", "user_stories", "use_cases", "risk_register", "traceability_matrix", "compliance_control_matrix"} <= set(project.artefacts)
    assert project.clarification_questions
    assert project.evaluation is not None
    assert project.evaluation.citation_coverage == 1


def test_knowledge_scope_is_financial_sector_wide_and_jurisdiction_aware():
    general = approved_documents()
    india = approved_documents("India")

    assert len(general) == 6
    assert all(document["id"].startswith("KB-FIN-") for document in general)
    assert len(india) == 9
    assert sum(document["id"].startswith("KB-RBI-") for document in india) == 3
    assert not any(item["id"].startswith("RBI-") for item in catalogue("United States"))
    assert any(item["id"].startswith("RBI-") for item in catalogue("India"))


def test_masking_replaces_account_like_values():
    assert "1234567890123456" not in mask_sensitive("Account 1234567890123456 must be protected.")


def test_rag_requires_explicit_provider_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    try:
        _api_key()
    except RagConfigurationError:
        return
    raise AssertionError("RAG must not run without an embedding-provider key")


def test_rag_configuration_never_exposes_api_key(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "not-for-the-client")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    configuration = VectorStore.configuration()

    assert configuration["vector_database"] == "ChromaDB"
    assert configuration["llm_model"] == "test-model"
    assert "not-for-the-client" not in str(configuration)


def test_local_embedding_provider_does_not_call_remote_endpoint(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_API_KEY", "groq-secret")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setattr(rag, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("remote embedding call should not occur")))

    vectors = rag._embed(["a test query"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 384


def test_groq_chat_can_use_a_separate_gemini_embedding_key(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_API_KEY", "groq-secret")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "remote")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setenv("EMBEDDING_API_KEY", "gemini-secret")
    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-2")

    def embedding_response(request, timeout):
        assert request.full_url == "https://generativelanguage.googleapis.com/v1beta/openai/embeddings"
        assert request.get_header("Authorization") == "Bearer gemini-secret"
        assert "groq-secret" not in str(request.headers)
        assert json.loads(request.data)["model"] == "gemini-embedding-2"
        return BytesIO(b'{"data":[{"index":0,"embedding":[0.1,0.2]}]}')

    monkeypatch.setattr(rag, "urlopen", embedding_response)
    assert rag._embed(["a test query"]) == [[0.1, 0.2]]


def test_gemini_embeddings_without_index_preserve_response_order(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setenv("LLM_API_KEY", "gemini-secret")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "remote")
    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-2")

    def embedding_response(_request, timeout):
        return BytesIO(b'{"data":[{"embedding":[0.1,0.2]},{"embedding":[0.3,0.4]}]}')

    monkeypatch.setattr(rag, "urlopen", embedding_response)
    assert rag._embed(["first input", "second input"]) == [[0.1, 0.2], [0.3, 0.4]]


def test_rag_uses_local_embeddings_without_provider_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    vectors = _embed(["identity verification requires an audit record"])

    assert len(vectors) == 1
    assert len(vectors[0]) == 384
    assert any(vectors[0])


def test_rag_falls_back_to_local_embeddings_when_provider_rejects_request(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")

    def rejected_request(*_args, **_kwargs):
        raise HTTPError("https://example.invalid/v1/embeddings", 404, "Not Found", {}, BytesIO())

    monkeypatch.setattr(rag, "urlopen", rejected_request)

    vectors = rag._embed(["Identity verification requires an audit record."])

    assert len(vectors) == 1
    assert len(vectors[0]) == 384
    assert any(vectors[0])


def test_openai_api_key_environment_variable_is_supported(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    assert provider_configured()
    assert _api_key() == "test-key"


def test_project_creation_works_without_provider_key(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.services.storage import ProjectStore

    monkeypatch.setenv("VECTOR_DB_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path / "projects"))
    from app import main

    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(main, "vector_store", VectorStore())
    monkeypatch.setattr(main, "store", ProjectStore())
    client = TestClient(main.app)
    response = client.post(
        "/api/projects",
        data={"functionality": "Digital customer onboarding", "stakeholder_input": '{"identity": "Verify identity and record each decision."}'},
    )

    assert response.status_code == 200
    assert response.json()["rag"]["vector_database"] == "ChromaDB"
    knowledge_sources = [item for item in response.json()["documents"] if item["source_type"] == "Approved reference summary"]
    assert len(knowledge_sources) == 6
    assert all(not item["id"].startswith("KB-RBI") for item in knowledge_sources)
