#!/usr/bin/env python3
"""Score human-annotated candidate and conventional-baseline outputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean


def _prf(tp: int, fp: int, fn: int) -> dict[str, float | int]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0,
            "tp": tp, "fp": fp, "fn": fn}


def score_run(benchmark: dict, run: dict) -> dict:
    case_specs = {case["id"]: case for case in benchmark["cases"]}
    run_cases = {case["case_id"]: case for case in run.get("cases", [])}
    req_tp = req_fp = req_fn = 0
    category_tp = category_fp = category_fn = 0
    citation_total = citation_correct = 0
    completeness_total = completeness_met = 0
    ambiguity_tp = ambiguity_fp = ambiguity_fn = 0
    conflict_tp = conflict_fp = conflict_fn = 0
    control_tp = control_fp = control_fn = 0
    control_cases = 0
    sdlc_total = sdlc_correct = 0
    timings: list[float] = []
    satisfaction: list[float] = []
    human_corrections = requirements_reviewed = 0
    review_cases = 0
    cases_scored = 0

    for case_id, spec in case_specs.items():
        result = run_cases.get(case_id)
        if result is None:
            req_fn += len(spec["gold_requirements"])
            for requirement in spec["gold_requirements"]:
                category_fn += len(requirement.get("categories", []))
            ambiguity_fn += sum(item["type"] == "ambiguity" for item in spec.get("expected_quality_findings", []))
            conflict_fn += len(spec.get("expected_conflicts", []))
            if "expected_control_ids" in spec:
                control_fn += len(spec["expected_control_ids"])
                control_cases += 1
            continue
        cases_scored += 1
        gold = {item["id"]: item for item in spec["gold_requirements"]}
        seen: set[str] = set()
        mapped_predictions = []
        predictions = result.get("requirements", [])
        for prediction in predictions:
            gold_id = prediction.get("gold_id")
            if gold_id in gold and gold_id not in seen:
                req_tp += 1
                seen.add(gold_id)
                predicted_categories = set(prediction.get("categories", []))
                expected_categories = set(gold[gold_id].get("categories", []))
                category_tp += len(predicted_categories & expected_categories)
                category_fp += len(predicted_categories - expected_categories)
                category_fn += len(expected_categories - predicted_categories)
                source_ids = set(gold[gold_id].get("source_chunk_ids", []))
                citations = set(prediction.get("evidence_chunk_ids", []))
                citation_total += 1
                citation_correct += int(bool(citations) and citations.issubset(source_ids))
                confidence = prediction.get("confidence")
                required_fields = [
                    bool(str(prediction.get("statement", "")).strip()), bool(prediction.get("categories")), bool(citations),
                    bool(str(prediction.get("business_justification", "")).strip()),
                    prediction.get("priority") in {"Must", "Should", "Could"},
                    isinstance(confidence, (int, float)) and 0 <= confidence <= 1,
                ]
                if gold[gold_id].get("acceptance_criteria_required", True):
                    required_fields.append(bool(prediction.get("acceptance_criteria")))
                completeness_total += len(required_fields)
                completeness_met += sum(required_fields)
            else:
                req_fp += 1
                category_fp += len(set(prediction.get("categories", [])))
        req_fn += len(set(gold) - seen)
        for missing_id in set(gold) - seen:
            category_fn += len(gold[missing_id].get("categories", []))

        expected_ambiguous = {item["requirement_id"] for item in spec.get("expected_quality_findings", []) if item["type"] == "ambiguity"}
        predicted_ambiguous = {item.get("requirement_id") for item in result.get("quality_findings", []) if item.get("type") == "ambiguity"}
        ambiguity_tp += len(expected_ambiguous & predicted_ambiguous)
        ambiguity_fp += len(predicted_ambiguous - expected_ambiguous)
        ambiguity_fn += len(expected_ambiguous - predicted_ambiguous)

        normalize_pair = lambda pair: tuple(sorted(pair))
        expected_conflicts = {normalize_pair(pair) for pair in spec.get("expected_conflicts", [])}
        predicted_conflicts = {normalize_pair(pair) for pair in result.get("conflicts", []) if isinstance(pair, list) and len(pair) == 2}
        conflict_tp += len(expected_conflicts & predicted_conflicts)
        conflict_fp += len(predicted_conflicts - expected_conflicts)
        conflict_fn += len(expected_conflicts - predicted_conflicts)

        if "expected_control_ids" in spec:
            expected_controls = set(spec.get("expected_control_ids", []))
            predicted_controls = set(result.get("mapped_control_ids", []))
            control_tp += len(expected_controls & predicted_controls)
            control_fp += len(predicted_controls - expected_controls)
            control_fn += len(expected_controls - predicted_controls)
            control_cases += 1
        if isinstance(result.get("human_corrections"), int) and isinstance(result.get("requirements_reviewed"), int):
            if result["requirements_reviewed"] >= 0 and 0 <= result["human_corrections"] <= result["requirements_reviewed"]:
                human_corrections += result["human_corrections"]
                requirements_reviewed += result["requirements_reviewed"]
                review_cases += 1

        expert_model = result.get("expert_sdlc_model")
        selected_model = result.get("sdlc_model")
        if expert_model:
            sdlc_total += 1
            sdlc_correct += int(selected_model == expert_model)
        if isinstance(result.get("processing_seconds"), (int, float)) and result["processing_seconds"] >= 0:
            timings.append(float(result["processing_seconds"]))
        if isinstance(result.get("stakeholder_satisfaction"), (int, float)) and 1 <= result["stakeholder_satisfaction"] <= 5:
            satisfaction.append(float(result["stakeholder_satisfaction"]))

    predicted_count = req_tp + req_fp
    return {
        "cases_scored": cases_scored,
        "requirement_extraction": _prf(req_tp, req_fp, req_fn),
        "category_classification": _prf(category_tp, category_fp, category_fn),
        "hallucination_proxy_rate": round(req_fp / predicted_count, 4) if predicted_count else 0.0,
        "citation_correctness": round(citation_correct / citation_total, 4) if citation_total else None,
        "requirement_completeness": round(completeness_met / completeness_total, 4) if completeness_total else None,
        "ambiguity_detection": _prf(ambiguity_tp, ambiguity_fp, ambiguity_fn),
        "conflict_detection": _prf(conflict_tp, conflict_fp, conflict_fn),
        "applicable_control_coverage": round(control_tp / (control_tp + control_fn), 4) if control_tp + control_fn else None,
        "applicable_control_classification": _prf(control_tp, control_fp, control_fn) if control_cases else None,
        "control_annotated_cases": control_cases,
        "human_correction_rate": round(human_corrections / requirements_reviewed, 4) if requirements_reviewed else None,
        "human_reviewed_requirements": requirements_reviewed,
        "human_review_cases": review_cases,
        "traceability_coverage": round(citation_correct / req_tp, 4) if req_tp else None,
        "sdlc_expert_agreement": round(sdlc_correct / sdlc_total, 4) if sdlc_total else None,
        "sdlc_expert_cases": sdlc_total,
        "mean_processing_seconds": round(mean(timings), 3) if timings else None,
        "mean_stakeholder_satisfaction_1_to_5": round(mean(satisfaction), 3) if satisfaction else None,
        "timed_cases": len(timings),
        "satisfaction_responses": len(satisfaction),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path, help="JSON containing candidate and optional conventional_baseline runs")
    parser.add_argument("--benchmark", type=Path, default=Path(__file__).with_name("benchmark.json"))
    parser.add_argument("--output", type=Path, help="Optional path for a JSON metrics report")
    args = parser.parse_args()
    benchmark = json.loads(args.benchmark.read_text(encoding="utf-8"))
    annotations = json.loads(args.annotations.read_text(encoding="utf-8"))
    if not isinstance(annotations.get("candidate"), dict):
        parser.error("annotations JSON must contain a candidate run")
    report = {"benchmark": benchmark["title"], "benchmark_version": benchmark["version"],
              "notice": benchmark["notice"], "candidate": score_run(benchmark, annotations["candidate"])}
    baseline = annotations.get("conventional_baseline")
    if isinstance(baseline, dict):
        report["conventional_baseline"] = score_run(benchmark, baseline)
        report["candidate_minus_baseline"] = {}
        for key, candidate_value in report["candidate"].items():
            baseline_value = report["conventional_baseline"].get(key)
            if isinstance(candidate_value, (int, float)) and isinstance(baseline_value, (int, float)):
                report["candidate_minus_baseline"][key] = round(candidate_value - baseline_value, 4)
        baseline_time = report["conventional_baseline"]["mean_processing_seconds"]
        candidate_time = report["candidate"]["mean_processing_seconds"]
        if baseline_time and candidate_time is not None:
            report["time_saved_percent_vs_baseline"] = round((baseline_time - candidate_time) / baseline_time * 100, 2)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
