# FinReq evaluation benchmark

`benchmark.json` contains six synthetic financial workflows: digital onboarding, loan origination, payment processing, fraud detection, insurance claims, and regulatory reporting. It provides source chunks and seed requirement, source, ambiguity, and conflict annotations for review. These labels have not been validated by a panel of financial-domain experts; treat them as a starter set, not authoritative ground truth. It contains no real institution data and establishes no measured system performance or legal applicability.

## Run an evaluation

Create an annotation JSON with this structure:

```json
{
  "candidate": {
    "cases": [
      {
        "case_id": "payment_processing",
        "requirements": [
          {
            "gold_id": "PAY-1",
            "statement": "...",
            "categories": ["Functional"],
            "evidence_chunk_ids": ["DOC-001:chunk-001"],
            "acceptance_criteria": ["..."]
          }
        ],
        "quality_findings": [{"type": "ambiguity", "requirement_id": "PAY-1"}],
        "conflicts": [],
        "mapped_control_ids": [],
        "sdlc_model": "",
        "expert_sdlc_model": "",
        "processing_seconds": 0.0,
        "stakeholder_satisfaction": null,
        "human_corrections": 0,
        "requirements_reviewed": 0
      }
    ]
  },
  "conventional_baseline": {"cases": []}
}
```

Annotators assign a `gold_id` only when an output matches an expected requirement; unsupported or duplicate outputs must use `null`. Use the gold source chunk IDs as the citation ground truth. Include the same cases for candidate and conventional baseline, record actual elapsed processing time, and collect satisfaction scores from real participants. Omit expert SDLC labels until qualified reviewers have independently selected a model. The evaluator never fabricates missing measurements.

```powershell
.venv\Scripts\python.exe evaluation\evaluate.py path\to\annotations.json --output path\to\report.json
```

The report calculates extraction and category-classification precision/recall/F1, citation correctness, completeness, ambiguity and conflict precision/recall/F1, traceability coverage, hallucination proxy rate (unmatched/duplicate outputs), mean processing time and time saved versus baseline, participant satisfaction, and expert SDLC agreement where annotations exist. To calculate control coverage, add `expected_control_ids` to each benchmark case and `mapped_control_ids` to each run case; the report gives recall-based applicable-control coverage and precision/recall/F1. The evaluator intentionally does not claim regulatory coverage until qualified reviewers annotate the applicable controls for the chosen entity and jurisdiction. Record actual `human_corrections` and `requirements_reviewed` counts to calculate a human correction rate; omit them if not measured. This is an annotation-driven evaluator, not proof of accuracy by itself. For defensible research results, use multiple domain reviewers, resolve annotation disagreements, keep baseline/candidate case sets and conditions consistent, and report sample counts and limitations with every result. The seed benchmark's expected labels are starter annotations and must be reviewed before being treated as ground truth.
