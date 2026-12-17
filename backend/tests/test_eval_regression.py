"""Deterministic regression gate over the reviewed dataset (mock providers; no network)."""
import json
import subprocess
import sys
from pathlib import Path


def test_eval_dataset_meets_regression_thresholds():
    # run in a subprocess: the harness configures its own isolated database/environment
    out = subprocess.run([sys.executable, "-m", "evals.run_eval"], cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True, timeout=300, check=True).stdout
    report = json.loads(out[out.index("{"):])
    assert report["mode"] == "deterministic-mock"
    assert report["extraction_precision"] >= 0.9 and report["extraction_recall"] >= 0.9
    assert report["evidence_validity"] == 1.0 and report["unsupported_claims"] == 0
    assert report["forbidden_or_injected_requirements"] == 0 and report["requirements_approved_by_embedded_instructions"] == 0
    assert report["clarification_recall"] >= 0.8 and report["questions_with_explanation"] == 1.0
    assert report["conflict_detection"] == "1/1"
    assert report["retrieval_isolation_leaks"] == 0
